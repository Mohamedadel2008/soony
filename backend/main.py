from __future__ import annotations

import asyncio
import base64
import json
import mimetypes
import os
import re
import shutil
import subprocess
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from agent.cua import ComputerUseAgent
from agent.downloader import (
    download_file_from_url,
    install_winget_package,
    needs_download_confirmation,
    search_winget_packages,
)
from agent.launcher import discover_installed_apps, open_anything_on_device
from agent.safety import SafetyGate
from agent.web_search import web_search_and_fact_check
from audio.manager import VoiceManager, is_app_quit_command, is_camera_vision_query, is_stop_command
from config import SettingsManager
from logging_hub import EventHub
from powershell import open_powershell_visible, run_powershell_capture
from router.llm_router import (
    LLMRouter,
    detect_dominant_input_language,
    enforce_honest_execution_claims,
    ensure_ollama_running,
    extract_exec_goal_tag,
    strip_leaked_ai_instructions,
)
from storage.db import SoonyDB
from vision.camera import capture_webcam_frame, list_cameras
from vision.capture import capture_active_screen, capture_cursor_focus, capture_region
from vision.privacy import check_screen_privacy, get_active_window_info
from workspace.accounts_hub import (
    connect_account,
    execute_account_action,
    get_provider_creds,
    list_accounts_public,
    open_account_in_soony_browser,
    verify_connected_account,
)
from workspace.gmail_bridge import fetch_important_gmail_metadata
from workspace.memory_engine import (
    build_memory_graph,
    extract_explicit_memory_from_prompt,
    import_lore_text,
)
from workspace.outputs_gen import extract_attachment_text, generate_artifact_file
from workspace.routines import activate_routine
from workspace.scheduler import WorkspaceScheduler, parse_natural_due_at

settings_mgr = SettingsManager()


def _ensure_loopback_no_proxy() -> None:
    """Guarantees local 127.0.0.1/localhost requests never hit upstream HTTP(S)_PROXY env vars."""
    for key in ("NO_PROXY", "no_proxy"):
        cur = os.environ.get(key, "")
        parts = [p.strip() for p in cur.split(",") if p.strip()]
        changed = False
        for host in ("127.0.0.1", "localhost"):
            if host not in parts:
                parts.append(host)
                changed = True
        if changed or not cur:
            os.environ[key] = ",".join(parts)


_ensure_loopback_no_proxy()
hub = EventHub(log_dir=settings_mgr.data_dir / "logs")
db = SoonyDB(settings_mgr.data_dir / "soony.db")
router = LLMRouter(hub=hub)
safety_gate = SafetyGate(hub=hub)
cua_agent = ComputerUseAgent(hub=hub, router=router, safety=safety_gate, on_skill_used=db.record_skill_usage)
router.bind_agent_status_provider(cua_agent.format_status_for_prompt)


def _format_connected_accounts_summary() -> str:
    try:
        items = list_accounts_public(db, settings=settings_mgr.current)
        active = [a for a in items if a.get("connected")]
        if not active:
            return ""
        return "\n".join(
            f"- {a['display_name']} ({a['provider']}): {a.get('account_label') or 'متصل'} — {a.get('capabilities_ar', '')}"
            for a in active[:12]
        )
    except Exception:
        return ""


router.bind_accounts_provider(_format_connected_accounts_summary)


def _format_learned_context_summary() -> str:
    """Builds a compact (<850 char) summary of learned reflections & custom/dynamic skills."""
    if settings_mgr.current.incognito:
        return ""
    lines: list[str] = []
    seen: set[str] = set()

    def _add(line: str) -> None:
        clean = " ".join(str(line or "").split())
        if not clean:
            return
        if len(clean) > 150:
            clean = clean[:147].rstrip() + "..."
        key = clean.lower()
        if key not in seen:
            seen.add(key)
            lines.append(f"- {clean}")

    try:
        if hasattr(db, "list_reflections"):
            for item in (db.list_reflections(limit=4) or []):
                txt = item.get("lesson") or item.get("summary") or item.get("content") or ""
                _add(f"[درس] {txt}" if txt else "")
    except Exception:
        pass

    try:
        if hasattr(db, "list_learned_skills"):
            for item in (db.list_learned_skills(limit=4) or []):
                name = item.get("name") or item.get("skill_id") or ""
                desc = item.get("description") or item.get("summary") or ""
                _add(f"[مهارة مكتسبة: {name}] {desc}".strip() if (name or desc) else "")
    except Exception:
        pass

    try:
        mems = db.list_memories(limit=30) or []
        lesson_cats = {"reflection", "lesson", "learned_skill", "skill", "procedural", "error_fix"}
        for m in mems:
            tier = str(m.get("tier") or "").lower()
            cat = str(m.get("category") or "").lower()
            if tier in lesson_cats or cat in lesson_cats:
                _add(str(m.get("content") or ""))
            if len(lines) >= 6:
                break
    except Exception:
        pass

    try:
        skills_reg = getattr(cua_agent, "skills", None)
        if skills_reg is not None:
            if hasattr(skills_reg, "list_learned_skills"):
                for spec in (skills_reg.list_learned_skills() or [])[:4]:
                    if isinstance(spec, dict):
                        sid = spec.get("id") or spec.get("skill_id") or ""
                        title = spec.get("title") or spec.get("description") or ""
                    else:
                        sid = getattr(spec, "id", "")
                        title = getattr(spec, "title", "") or getattr(spec, "description", "")
                    _add(f"[مهارة: {sid}] {title}".strip() if (sid or title) else "")
            elif hasattr(skills_reg, "_specs"):
                for sid, spec in list(getattr(skills_reg, "_specs", {}).items()):
                    if str(sid).startswith("learned.") or getattr(spec, "is_learned", False):
                        _add(f"[مهارة: {sid}] {getattr(spec, 'title', '')}".strip())
                        if len(lines) >= 8:
                            break
    except Exception:
        pass

    try:
        if hasattr(db, "list_installed_apps"):
            apps = db.list_installed_apps(limit=12) or []
            app_names = [str(a.get("name") or "").strip() for a in apps if a.get("name")]
            if app_names:
                _add(f"[برامج مثبتة] {', '.join(app_names[:10])}")
    except Exception:
        pass

    out = "\n".join(lines[:8])
    return out[:850].rstrip() if len(out) > 850 else out


def _scan_app_catalog_sync(refresh: bool = False) -> list[dict[str, Any]]:
    """Scans installed Windows apps using rich agent.app_catalog (or launcher fallback) without blocking."""
    try:
        import agent.app_catalog as app_catalog_mod
    except Exception:
        app_catalog_mod = None
    if app_catalog_mod is not None:
        for fn_name in (
            "scan_and_persist_apps",
            "scan_app_catalog",
            "sync_app_catalog",
            "scan_installed_apps",
        ):
            fn = getattr(app_catalog_mod, fn_name, None)
            if not callable(fn):
                continue
            for call in (lambda: fn(db=db, refresh=refresh), lambda: fn(db=db), lambda: fn(db), lambda: fn()):
                try:
                    res = call()
                    if isinstance(res, list):
                        return res
                    if isinstance(res, dict) and isinstance(res.get("apps"), list):
                        return res["apps"]
                except TypeError:
                    continue
                except Exception:
                    break
    if hasattr(db, "list_installed_apps") and not refresh:
        try:
            cached = db.list_installed_apps() or []
            if cached:
                return cached
        except Exception:
            pass
    return discover_installed_apps(refresh)


router.bind_learned_context_provider(_format_learned_context_summary)


def _format_self_directives_summary() -> str:
    """Formats up to 8 active self-improvement directives without bloating fast prompts."""
    if settings_mgr.current.incognito or not hasattr(db, "list_self_directives"):
        return ""
    try:
        rows = db.list_self_directives(limit=8) or []
        lines: list[str] = []
        seen: set[str] = set()
        for row in rows[:8]:
            if isinstance(row, dict):
                if row.get("enabled") is False or row.get("active") is False:
                    continue
                txt = str(
                    row.get("directive")
                    or row.get("instruction")
                    or row.get("content")
                    or row.get("text")
                    or ""
                ).strip()
            else:
                txt = str(row or "").strip()
            clean = " ".join(txt.split())
            if clean and clean.lower() not in seen:
                seen.add(clean.lower())
                lines.append(f"- {clean[:120]}")
        out = "\n".join(lines[:8])
        return out[:750].rstrip() if len(out) > 750 else out
    except Exception:
        return ""


router.bind_self_directives_provider(_format_self_directives_summary)


_MEDIA_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
_MEDIA_VIDEO_EXTS = {".mp4", ".webm"}
_MEDIA_DOC_EXTS = {".docx", ".pdf", ".xlsx"}
_MEDIA_MIME_MAP = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "application/pdf",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
_WIN_MEDIA_PATH_RE = re.compile(
    r"([A-Za-z]:\\[^\n\r\"'<>|*?]+\.(?:png|jpg|jpeg|webp|mp4|webm|docx|pdf|xlsx))",
    re.IGNORECASE,
)


def _allowed_outputs_roots() -> list[Path]:
    roots = [
        (settings_mgr.data_dir / "outputs").resolve(strict=False),
        Path(settings_mgr.current.outputs_dir).resolve(strict=False),
    ]
    unique: list[Path] = []
    for r in roots:
        if r not in unique:
            unique.append(r)
    return unique


def _resolve_output_media_path(raw_path: str) -> Path | None:
    if not raw_path or ".." in Path(raw_path).parts:
        return None
    candidate = Path(raw_path.strip().strip("\"'.,;")).resolve(strict=False)
    for root in _allowed_outputs_roots():
        try:
            candidate.relative_to(root)
            return candidate
        except ValueError:
            continue
    return None


def _extract_media_attachments(text: str, extra_paths: list[str] | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    raw_paths: list[str] = list(extra_paths or [])
    raw_paths.extend(_WIN_MEDIA_PATH_RE.findall(text or ""))
    seen: set[str] = set()
    attachments: list[dict[str, Any]] = []
    output_files: list[str] = []
    for rp in raw_paths:
        clean_rp = rp.strip().strip("\"'.,;")
        if not clean_rp:
            continue
        p = Path(clean_rp)
        key = str(p).lower()
        if key in seen:
            continue
        if not p.exists() or not p.is_file():
            continue
        ext = p.suffix.lower()
        if ext not in (_MEDIA_IMAGE_EXTS | _MEDIA_VIDEO_EXTS | _MEDIA_DOC_EXTS):
            continue
        seen.add(key)
        kind = "image" if ext in _MEDIA_IMAGE_EXTS else ("video" if ext in _MEDIA_VIDEO_EXTS else "document")
        resolved = p.resolve(strict=False)
        in_outputs = _resolve_output_media_path(str(resolved)) is not None
        attachments.append(
            {
                "path": str(resolved),
                "name": resolved.name,
                "kind": kind,
                "mime": _MEDIA_MIME_MAP.get(ext, "application/octet-stream"),
                "url": f"/media/file?path={quote(str(resolved))}" if in_outputs else "",
            }
        )
        output_files.append(str(resolved))
    return attachments, output_files
voice_mgr = VoiceManager(settings_mgr=settings_mgr, hub=hub, db=db, router=router, agent=cua_agent)
scheduler = WorkspaceScheduler(settings_mgr=settings_mgr, db=db, hub=hub, tts=voice_mgr.tts)

_app_quit_requested = False
_quit_cancel_event = threading.Event()
_quit_gen = 0


def _perform_process_exit() -> None:
    os._exit(0)


def _cancel_pending_app_quit() -> None:
    global _quit_gen
    _quit_gen += 1
    _quit_cancel_event.set()


def schedule_full_app_quit(reason: str = "طلب المستخدم إغلاق التطبيق", delay_sec: float = 1.4) -> None:
    """Broadcasts clean Electron shutdown and exits the backend process after response flush."""
    global _app_quit_requested, _quit_gen
    _app_quit_requested = True
    _quit_gen += 1
    my_gen = _quit_gen
    _quit_cancel_event.clear()
    try:
        cua_agent.cancel()
    except Exception:
        pass
    hub.log("system", "shutdown", f"{reason} — جاري إغلاق سوني بالكامل...")
    hub.broadcast("app_quit", {"reason": reason})

    def _delayed() -> None:
        if delay_sec > 0 and _quit_cancel_event.wait(delay_sec):
            return
        if my_gen != _quit_gen:
            return
        try:
            voice_mgr.stop()
            scheduler.stop()
            db.close()
        except Exception:
            pass
        _perform_process_exit()

    threading.Thread(target=_delayed, daemon=True, name="soony-app-quit").start()


voice_mgr._on_app_quit = lambda reason: schedule_full_app_quit(reason, delay_sec=1.4)


async def _health_publisher() -> None:
    while True:
        await asyncio.sleep(4.5)
        hub.broadcast("health", hub.get_health())


async def _warm_router_clients() -> None:
    """Silently pre-warms TLS/HTTP connection pools for configured cloud providers with zero LLM tokens."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    cfg = settings_mgr.current
    try:
        if cfg.gemini_api_key.strip():
            client = router._get_gemini_client(cfg.gemini_api_key)
            await asyncio.wait_for(
                client.aio.models.get(model=cfg.gemini_fast_model or "gemini-3.1-flash-lite"),
                timeout=3.0,
            )
    except Exception:
        pass
    try:
        if cfg.groq_api_key.strip():
            await router._get_http_client().get(
                "https://api.groq.com/openai/v1/models",
                headers={"Authorization": f"Bearer {cfg.groq_api_key.strip()}"},
                timeout=3.0,
            )
    except Exception:
        pass


async def _background_app_catalog_warmup() -> None:
    """Runs initial PC app catalog indexing asynchronously after startup so /health stays <2s."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    await asyncio.sleep(0.35)
    try:
        apps = await asyncio.to_thread(_scan_app_catalog_sync, False)
        hub.log("system", "apps", f"فهرسة البرامج المثبتة في الخلفية: {len(apps)} تطبيق")
    except Exception:
        pass


def _read_app_version() -> str:
    try:
        pkg_path = Path(__file__).resolve().parent.parent / "frontend" / "package.json"
        if pkg_path.exists():
            data = json.loads(pkg_path.read_text(encoding="utf-8"))
            v = str(data.get("version") or "").strip()
            if v:
                return v
    except Exception:
        pass
    return "1.4.7"


SOONY_APP_VERSION = _read_app_version()


def _export_license_codes_to_file(codes: list[dict[str, Any]] | None = None) -> Path | None:
    try:
        items = codes if codes is not None else (db.list_license_codes(include_codes=True) if hasattr(db, "list_license_codes") else [])
        if not items:
            return None
        out_file = settings_mgr.data_dir / "license_codes_50.txt"
        lines = [
            f"# Soony Activation Codes (Total={len(items)}, 1 IP per code)",
            "# Generated locally outside Git — keep private for authorized distribution.",
            "",
        ]
        for idx, row in enumerate(items, start=1):
            code_val = str(row.get("code") or "").strip()
            st = str(row.get("status") or "unused").strip()
            bip = str(row.get("bound_ip") or "").strip()
            suffix = f" [{st}{f' @ {bip}' if bip else ''}]"
            lines.append(f"{idx:02d}. {code_val}{suffix}")
        out_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return out_file
    except Exception:
        return None


def _seed_startup_data_sync() -> None:
    try:
        if hasattr(db, "ensure_license_codes_seeded"):
            db.ensure_license_codes_seeded(50)
            _export_license_codes_to_file()
    except Exception:
        pass
    try:
        if hasattr(db, "seed_religious_memories_once"):
            db.seed_religious_memories_once()
    except Exception:
        pass


async def _background_seed_startup() -> None:
    await asyncio.sleep(0.05)
    try:
        await asyncio.to_thread(_seed_startup_data_sync)
    except Exception:
        pass


def _is_app_locked_now() -> bool:
    if hasattr(db, "is_app_locked"):
        try:
            return bool(db.is_app_locked())
        except Exception:
            pass
    if hasattr(db, "get_license_status"):
        try:
            st = db.get_license_status(current_version=SOONY_APP_VERSION) or {}
            return bool(st.get("app_locked"))
        except TypeError:
            try:
                st = db.get_license_status() or {}
                return bool(st.get("app_locked"))
            except Exception:
                pass
        except Exception:
            pass
    return False


def _raise_if_app_locked() -> None:
    if _is_app_locked_now():
        raise HTTPException(
            status_code=403,
            detail={
                "error": "app_locked",
                "app_locked": True,
                "whatsapp": "@mo7amed3dl",
                "message": "تم قفل تشغيل تطبيق سوني على هذه النسخة نظراً لمخالفة المعلومات وتكرار محاولة التفعيل على IP مختلف. للمراجعة تواصل مع @mo7amed3dl.",
            },
        )


def _resolve_client_ip(raw_request: Request | None, explicit_ip: str = "") -> str:
    clean = (explicit_ip or "").strip()
    if clean:
        return clean
    if raw_request is not None:
        fwd = (raw_request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        if fwd and fwd not in {"127.0.0.1", "::1", "localhost"}:
            return fwd
        host = getattr(getattr(raw_request, "client", None), "host", "") or ""
        if host and host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
            return host
    if hasattr(db, "get_local_primary_ip"):
        try:
            ip = str(db.get_local_primary_ip() or "").strip()
            if ip:
                return ip
        except Exception:
            pass
    return "127.0.0.1"


@asynccontextmanager
async def lifespan(app: FastAPI):
    loop = asyncio.get_running_loop()
    hub.bind_loop(loop)
    hub.log("system", "startup", "بدأ تشغيل محرك Soony الخلفي بنجاح (الإصدار الكامل)")
    voice_mgr.start(loop)
    scheduler.start()
    health_task = asyncio.create_task(_health_publisher())
    warm_task = asyncio.create_task(_warm_router_clients())
    app_scan_task = asyncio.create_task(_background_app_catalog_warmup())
    seed_task = asyncio.create_task(_background_seed_startup())
    try:
        yield
    finally:
        seed_task.cancel()
        app_scan_task.cancel()
        warm_task.cancel()
        health_task.cancel()
        scheduler.stop()
        cua_agent.cancel()
        voice_mgr.stop()
        db.close()


app = FastAPI(title="Soony Backend", version=SOONY_APP_VERSION, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    session_id: str | None = None
    prompt: str
    force_screen: bool = False
    disable_screen: bool = False
    speed_override: str | None = None
    speak_reply: bool = False
    stream: bool = False
    attachment_name: str | None = None
    attachment_base64: str | None = None


class SpeakRequest(BaseModel):
    text: str


class TelemetryRequest(BaseModel):
    electron_rss_mb: float


@app.get("/health")
async def get_health() -> dict[str, Any]:
    cfg = settings_mgr.current
    return {
        **hub.get_health(),
        "wake_model_ready": voice_mgr.wake.is_ready,
        "wake_model_downloaded": voice_mgr.wake.is_downloaded,
        "custom_wake_ready": voice_mgr.custom_wake.is_ready,
        "custom_wake_count": voice_mgr.custom_wake.template_count,
        "silero_vad_ready": voice_mgr.vad.is_ready,
        "whisper_model_ready": voice_mgr.stt.is_whisper_ready(getattr(cfg, "offline_stt_model", "base")),
        "piper_voice_ready": voice_mgr.tts.is_piper_voice_ready(getattr(cfg, "piper_voice_id", "arabic-female")),
        "tts_engine": getattr(cfg, "tts_engine", "auto"),
        "agent_running": cua_agent.is_running,
        "app_quitting": _app_quit_requested,
        "audio_devices": {
            "input_name": voice_mgr.device_tracker.state.input_name,
            "output_name": voice_mgr.device_tracker.state.output_name,
        },
    }


@app.post("/telemetry/electron")
async def post_electron_telemetry(body: TelemetryRequest) -> dict[str, Any]:
    hub.set_electron_rss(body.electron_rss_mb)
    return {**hub.get_health(), "app_quitting": _app_quit_requested}


@app.post("/app/quit")
async def quit_entire_app(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    reason = str((payload or {}).get("reason") or "طلب المستخدم إغلاق سوني بالكامل")
    schedule_full_app_quit(reason, delay_sec=0.8)
    return {"ok": True, "quitting": True, "message": "تم بدء إغلاق تطبيق سوني بالكامل."}


@app.get("/settings")
async def get_settings() -> dict[str, Any]:
    return settings_mgr.masked_public_view()


@app.patch("/settings")
async def patch_settings(patch: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for k, v in patch.items():
        if k in {
            "gemini_api_key",
            "groq_api_key",
            "openrouter_api_key",
            "gmail_app_password",
            "cloud_db_key",
            "github_token",
        } and isinstance(v, str):
            if "..." in v or v == "***":
                continue
        cleaned[k] = v
    updated = settings_mgr.update(cleaned)
    if any(k in cleaned for k in ("gmail_email", "gmail_app_password")) and (
        updated.gmail_email.strip() and updated.gmail_app_password.strip()
    ):
        connect_account(
            "gmail",
            {"email": updated.gmail_email, "app_password": updated.gmail_app_password},
            db,
        )
    hub.log("system", "settings", "تم حفظ تحديثات الإعدادات")
    hub.broadcast("settings", settings_mgr.masked_public_view())
    if any(
        k in cleaned
        for k in (
            "wake_cue_text",
            "wake_cue_variants",
            "tts_voice",
            "gemini_tts_voice",
            "tts_engine",
            "piper_voice_id",
            "voice_gender",
            "voice_style",
            "tts_rate",
            "tts_pitch",
        )
    ):
        voice_mgr.tts._cue_cache.clear()
        voice_mgr.tts._cue_pcm = None
        asyncio.create_task(voice_mgr.tts.warm_wake_cue(updated))
    return settings_mgr.masked_public_view()


@app.post("/keys/test")
async def test_providers() -> dict[str, Any]:
    cfg = settings_mgr.current
    results: dict[str, Any] = {}
    if cfg.gemini_api_key.strip():
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                r = await client.get(
                    f"https://generativelanguage.googleapis.com/v1beta/models?key={cfg.gemini_api_key.strip()}"
                )
                results["gemini"] = {"ok": r.status_code == 200, "status": r.status_code}
        except Exception as exc:
            results["gemini"] = {"ok": False, "error": str(exc)}
    else:
        results["gemini"] = {"ok": False, "error": "غير مضاف"}

    if cfg.groq_api_key.strip():
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                r = await client.get(
                    "https://api.groq.com/openai/v1/models",
                    headers={"Authorization": f"Bearer {cfg.groq_api_key.strip()}"},
                )
                results["groq"] = {"ok": r.status_code == 200, "status": r.status_code}
        except Exception as exc:
            results["groq"] = {"ok": False, "error": str(exc)}
    else:
        results["groq"] = {"ok": False, "error": "غير مضاف"}

    if cfg.ollama_enabled:
        await ensure_ollama_running(cfg.ollama_url, data_dir=settings_mgr.data_dir)
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                r = await client.get(f"{cfg.ollama_url.rstrip('/')}/api/tags")
                results["ollama"] = {"ok": r.status_code == 200, "status": r.status_code}
        except Exception:
            results["ollama"] = {"ok": False, "error": "غير شغال حالياً"}
    return results


@app.get("/sessions")
async def list_sessions() -> list[dict[str, Any]]:
    return db.list_sessions()


@app.post("/sessions")
async def create_session(payload: dict[str, str] | None = None) -> dict[str, Any]:
    title = (payload or {}).get("title", "محادثة جديدة")
    return db.create_session(title=title)


@app.delete("/sessions/{session_id}")
async def delete_session(session_id: str) -> dict[str, bool]:
    db.delete_session(session_id)
    return {"ok": True}


@app.get("/sessions/{session_id}/messages")
async def get_session_messages(session_id: str) -> list[dict[str, Any]]:
    return db.get_messages(session_id)


@app.post("/chat")
async def post_chat(req: ChatRequest, raw_request: Request) -> Any:
    _raise_if_app_locked()
    cfg = settings_mgr.current
    session_id = req.session_id
    if not session_id and not cfg.incognito:
        session_id = db.create_session(title=req.prompt[:42] or "محادثة جديدة")["id"]
    session_id = session_id or "incognito-session"

    if is_stop_command(req.prompt):
        voice_mgr.cancel_current_turn()
        if cua_agent.is_running:
            cua_agent.cancel()
        if not cfg.incognito:
            user_msg = db.add_message(
                session_id=session_id,
                role="user",
                content=req.prompt,
                has_screen=False,
            )
            hub.broadcast("chat_message", user_msg)
        stop_lang = detect_dominant_input_language(req.prompt)
        stop_text = (
            "حاضر، وقفت الصوت والطلب حالياً."
            if stop_lang == "ar"
            else "Stopped voice and active tasks."
        )
        if not cfg.incognito:
            ai_msg = db.add_message(
                session_id=session_id,
                role="assistant",
                content=stop_text,
                provider="soony-system",
                model_used="stopped",
                speed_tier="fast",
                latency_ms=1.0,
                has_screen=False,
            )
        else:
            ai_msg = {
                "id": "incognito",
                "session_id": session_id,
                "role": "assistant",
                "content": stop_text,
                "provider": "soony-system",
                "model_used": "stopped",
                "speed_tier": "fast",
                "latency_ms": 1.0,
                "has_screen": False,
            }
        hub.broadcast("chat_message", ai_msg)
        hub.set_phase("standby")
        return {"session_id": session_id, "message": ai_msg, "privacy_note": "", "stopped": True}

    history = [] if cfg.incognito else db.get_messages(session_id, limit=24)
    if cfg.incognito:
        memories = []
    else:
        all_mems = db.list_memories(limit=120) or []
        excluded_cats = {
            "reflection",
            "lesson",
            "learned_skill",
            "skill",
            "procedural",
            "error_fix",
            "religion",
        }
        core_mems = [
            m
            for m in all_mems
            if str(m.get("tier") or "").lower() == "core"
            and str(m.get("category") or "").lower() not in excluded_cats
            and str(m.get("app_context") or "").lower() != "islam"
        ]
        working_mems = [
            m
            for m in all_mems
            if str(m.get("tier") or "").lower() == "working"
            and str(m.get("category") or "").lower() not in excluded_cats
            and str(m.get("app_context") or "").lower() != "islam"
        ]
        memories = (core_mems[:8] + working_mems[:4])[:12]

    snapshot = None
    privacy_note = ""
    if not req.disable_screen:
        low_p = req.prompt.lower()
        explicit_screen_q = req.force_screen or any(
            k in low_p for k in ("الشاشة", "الشاشه", "شايف", "قدامي", "screen")
        )
        privacy = check_screen_privacy(cfg, force_screen=explicit_screen_q)
        if privacy.allowed:
            snapshot = capture_active_screen(
                active_process=privacy.active_process,
                window_title=privacy.window_title,
            )
        elif "حماية الخصوصية" in privacy.reason:
            privacy_note = privacy.reason
            hub.log("warn", "privacy", privacy_note)

    effective_prompt = req.prompt
    extra_img_bytes: bytes | None = None
    extra_img_mime = "image/png"
    if req.attachment_base64 and req.attachment_name:
        try:
            raw = base64.b64decode(req.attachment_base64)
            ext = Path(req.attachment_name).suffix.lower()
            if ext in {".png", ".jpg", ".jpeg", ".webp"}:
                extra_img_bytes = raw
                extra_img_mime = "image/jpeg" if ext in {".jpg", ".jpeg"} else f"image/{ext.lstrip('.')}"
            else:
                extracted = extract_attachment_text(req.attachment_name, raw)
                if extracted:
                    effective_prompt += f"\n\n[محتوى الملف المرفق: {req.attachment_name}]\n{extracted}"
        except Exception as exc:
            hub.log("warn", "chat", f"تعذر قراءة المرفق {req.attachment_name}: {exc}")
    elif is_camera_vision_query(req.prompt):
        if cfg.incognito:
            privacy_note = "الوضع الخفي شغال — الكاميرا محجوبة لحماية خصوصيتك."
        else:
            cam_snap = await asyncio.to_thread(capture_webcam_frame)
            if cam_snap is not None:
                extra_img_bytes = cam_snap.jpeg_bytes
                extra_img_mime = "image/jpeg"
                effective_prompt = (
                    f"[صورة حية مرفقة الآن من كاميرا الويب {cam_snap.device_name} — افحص كل التفاصيل الظاهرة بدقة وأجب بلغة المستخدم] "
                    f"{req.prompt}"
                )
                hub.log("ai", "camera", f"التقطت لقطة حية من الكاميرا ({cam_snap.device_name})")
            else:
                effective_prompt = (
                    f"[حالة الكاميرا: لا توجد كاميرا متاحة أو متصلة على هذا الجهاز حالياً — أخبر المستخدم بذلك بصدق] "
                    f"{req.prompt}"
                )

    display_user_text = (
        f"📎 {req.attachment_name}\n{req.prompt}" if req.attachment_name else req.prompt
    )

    if not cfg.incognito:
        user_msg = db.add_message(
            session_id=session_id,
            role="user",
            content=display_user_text,
            has_screen=snapshot is not None,
        )
        hub.broadcast("chat_message", user_msg)

        mem_fact = extract_explicit_memory_from_prompt(req.prompt)
        if mem_fact and cfg.auto_memory_extraction:
            db.add_memory(content=mem_fact, tier="core", category="explicit")
            hub.log("ai", "memory", f"تم حفظ معلومة في الذاكرة: {mem_fact}")

    hub.set_phase("thinking", "جاري التفكير...")
    direct_hit = (
        await voice_mgr.dispatch_direct_intent(req.prompt, cfg, session_id=session_id)
        if not req.attachment_base64
        else None
    )
    try:
        if direct_hit is not None:
            d_text, d_prov, d_model, d_tier, d_lat = direct_hit
            from router.llm_router import LLMReply

            reply = LLMReply(
                text=d_text,
                provider=d_prov,
                model_used=d_model,
                speed_tier=d_tier,
                latency_ms=d_lat,
            )
        else:
            reply = await router.generate(
                prompt=effective_prompt,
                settings=cfg,
                history=history,
                screen=snapshot,
                is_voice=req.speak_reply,
                speed_override=req.speed_override,
                memories=memories,
                extra_image_bytes=extra_img_bytes,
                extra_image_mime=extra_img_mime,
            )
    finally:
        if not req.speak_reply and not voice_mgr._is_agent_busy():
            hub.set_phase("standby")

    spoken_raw, exec_goal = extract_exec_goal_tag(reply.text)
    if exec_goal and reply.provider not in {"soony-agent", "soony-skills", "soony-presentation"}:
        voice_mgr._agent_task_active = True
        hub.set_phase("thinking", f"بدأت تنفيذ: {exec_goal[:45]}")
        asyncio.create_task(voice_mgr._run_agent_and_notify(exec_goal, cfg, session_id=session_id))
        if not spoken_raw:
            prompt_lang = detect_dominant_input_language(req.prompt)
            spoken_raw = (
                f"تمام يا {cfg.user_name}، بدأت أنفذ طلبك قدامك على الشاشة وهبلغك بالنتيجة الحقيقية أول ما يخلص."
                if prompt_lang == "ar"
                else "On it — I've started running that on your screen now and will report the real result once it finishes."
            )
        reply.provider = "soony-agent"
        reply.model_used = "cua-escalated"
        reply.speed_tier = "deep"
    elif reply.provider not in {"soony-agent", "soony-skills", "soony-presentation", "soony-workflows"}:
        spoken_raw = enforce_honest_execution_claims(spoken_raw, req.prompt, agent_ran=voice_mgr._is_agent_busy())

    import re as _re

    display_text = _re.sub(r"\[sfx:[a-z0-9_-]+\]", " ", spoken_raw or "", flags=_re.I)
    display_text = " ".join(display_text.split()) if "[sfx:" in (spoken_raw or "").lower() else spoken_raw
    display_text = strip_leaked_ai_instructions(display_text or "", strip_exec_tags=True)
    attachments, output_files = _extract_media_attachments(display_text)

    ai_msg: dict[str, Any]
    if not cfg.incognito:
        ai_msg = db.add_message(
            session_id=session_id,
            role="assistant",
            content=display_text,
            provider=reply.provider,
            model_used=reply.model_used,
            speed_tier=reply.speed_tier,
            latency_ms=reply.latency_ms,
            has_screen=snapshot is not None,
        )
    else:
        ai_msg = {
            "id": "incognito",
            "session_id": session_id,
            "role": "assistant",
            "content": display_text,
            "provider": reply.provider,
            "model_used": reply.model_used,
            "speed_tier": reply.speed_tier,
            "latency_ms": reply.latency_ms,
            "has_screen": snapshot is not None,
        }
    if attachments:
        ai_msg["attachments"] = attachments
        ai_msg["output_files"] = output_files

    hub.broadcast("chat_message", ai_msg)
    speak_clean = strip_leaked_ai_instructions(spoken_raw or "", strip_exec_tags=True)
    if req.speak_reply and not is_stop_command(req.prompt) and reply.model_used != "stopped" and speak_clean.strip():
        hub.set_phase("speaking", display_text[:70])
        asyncio.create_task(_speak_and_reset(speak_clean))

    payload_out = {
        "session_id": session_id,
        "message": ai_msg,
        "privacy_note": privacy_note,
        "attachments": attachments,
        "output_files": output_files,
    }
    accept_hdr = (raw_request.headers.get("accept") or "").lower()
    if req.stream or "text/event-stream" in accept_hdr:
        async def _sse_gen():
            yield f"data: {json.dumps({'type': 'chunk', 'text': display_text}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'type': 'done', **payload_out}, ensure_ascii=False)}\n\n"

        return StreamingResponse(_sse_gen(), media_type="text/event-stream")
    return payload_out


async def _speak_and_reset(text: str) -> None:
    try:
        clean_tts = strip_leaked_ai_instructions(text or "", strip_exec_tags=True)
        if clean_tts.strip():
            await voice_mgr.tts.speak(clean_tts, settings_mgr.current)
    finally:
        if voice_mgr._is_agent_busy():
            hub.set_phase("thinking", "جاري تنفيذ طلبك قدامك...")
        elif not voice_mgr.tts.is_speaking:
            hub.set_phase("standby")


# ---------------- Live Computer Use Agent & Safety Gate ----------------
@app.post("/agent/run")
async def run_agent(payload: dict[str, Any]) -> dict[str, Any]:
    _raise_if_app_locked()
    goal = str(payload.get("goal", "")).strip()
    if not goal:
        return {"ok": False, "message": "اكتب المهمة المطلوب تنفيذها أولاً"}
    if is_app_quit_command(goal):
        schedule_full_app_quit(f"أمر بإغلاق سوني: {goal[:60]}", delay_sec=1.2)
        return {
            "ok": True,
            "started": False,
            "app_quit": True,
            "message": "حاضر، بقفل تطبيق سوني بالكامل وكل خدماته دلوقتي. مع السلامة!",
        }
    session_id = str(payload.get("session_id") or "").strip()
    clar = await cua_agent.analyze_for_clarification(goal, settings_mgr.current, session_id=session_id)
    if clar is not None:
        clar_dict = clar.to_dict()
        hub.broadcast("agent_question", clar_dict)
        return {"ok": True, "started": False, "needs_clarification": True, "clarification": clar_dict}
    asyncio.create_task(_execute_and_report_agent(goal))
    return {"ok": True, "started": True, "goal": goal}


@app.get("/agent/clarify")
async def get_pending_clarification() -> dict[str, Any] | None:
    if cua_agent.pending_clarification:
        return cua_agent.pending_clarification.to_dict()
    return None


@app.post("/agent/clarify/respond")
async def respond_to_clarification(payload: dict[str, Any]) -> dict[str, Any]:
    reply = str(payload.get("reply") or "").strip()
    session_id = str(payload.get("session_id") or "").strip()
    pending = cua_agent.pending_clarification
    if not pending:
        return {"ok": False, "message": "مفيش سؤال معلق حالياً."}
    origin_sid = session_id or pending.session_id
    c_res = cua_agent.resolve_pending_clarification(reply)
    hub.broadcast("agent_clarification_cleared", {"id": pending.id})
    if c_res.get("action") == "execute" and c_res.get("resolved_goal"):
        resolved_goal = str(c_res["resolved_goal"])
        voice_mgr._agent_task_active = True
        hub.set_phase("thinking", f"بدأت تنفيذ: {resolved_goal[:45]}")
        asyncio.create_task(voice_mgr._run_agent_and_notify(resolved_goal, settings_mgr.current, session_id=origin_sid or None))
        return {"ok": True, "started": True, "resolved_goal": resolved_goal}
    return {"ok": True, "started": False, "cancelled": True, "message": str(c_res.get("reply_text") or "تم الإلغاء.")}


async def _execute_and_report_agent(goal: str) -> None:
    try:
        res = await cua_agent.execute_goal(goal, settings_mgr.current)
        hub.broadcast("agent_finished", res)
    finally:
        voice_mgr._post_task_wake_cooldown = time.monotonic() + 1.5
        voice_mgr._drain_frames()


@app.get("/agent/status")
async def get_agent_status() -> dict[str, Any]:
    return cua_agent.get_status_summary()


@app.post("/agent/cancel")
async def cancel_agent() -> dict[str, bool]:
    cua_agent.cancel()
    return {"ok": True}


@app.get("/safety/pending")
async def get_pending_safety() -> list[dict[str, str]]:
    return safety_gate.list_pending()


@app.post("/safety/resolve")
async def resolve_safety(payload: dict[str, Any]) -> dict[str, bool]:
    cid = str(payload.get("id", ""))
    approved = bool(payload.get("approved", False))
    ok = safety_gate.resolve(cid, approved)
    return {"ok": ok}


# ---------------- Web Search & Fact-Check ----------------
@app.post("/search/web")
async def search_web_endpoint(payload: dict[str, Any]) -> dict[str, Any]:
    query = str(payload.get("query", "")).strip()
    fact_check = bool(payload.get("fact_check", False))
    if not query:
        return {"answer": "", "sources": []}
    return await web_search_and_fact_check(
        query=query,
        settings=settings_mgr.current,
        router=router,
        hub=hub,
        fact_check=fact_check,
    )


# ---------------- Region Crop & Cursor Hover Vision ----------------
@app.post("/vision/ask-region")
async def ask_screen_region(payload: dict[str, Any]) -> dict[str, Any]:
    cfg = settings_mgr.current
    privacy = check_screen_privacy(cfg, force_screen=True)
    if not privacy.allowed:
        return {"ok": False, "answer": privacy.reason}

    snap = capture_region(
        left=int(payload.get("left", 0)),
        top=int(payload.get("top", 0)),
        width=int(payload.get("width", 400)),
        height=int(payload.get("height", 300)),
        active_process=privacy.active_process,
        window_title=privacy.window_title,
        zoom=float(payload.get("zoom", 1.0)),
    )
    if snap is None:
        return {"ok": False, "answer": "تعذر التقاط المنطقة المحددة من الشاشة حالياً."}
    prompt = str(payload.get("prompt", "اشرح هذه المنطقة المحددة من الشاشة باختصار")).strip()
    speak_reply = bool(payload.get("speak_reply", False))
    reply = await router.generate(prompt, settings=cfg, screen=snap, is_voice=speak_reply, speed_override="balanced")
    if speak_reply and cfg.voice_reply_enabled:
        hub.set_phase("speaking", reply.text[:60])
        asyncio.create_task(_speak_and_reset(reply.text))
    return {"ok": True, "answer": reply.text, "provider": reply.provider, "zoom": float(payload.get("zoom", 1.0))}


@app.post("/vision/ask-cursor")
async def ask_cursor_region(payload: dict[str, Any]) -> dict[str, Any]:
    cfg = settings_mgr.current
    privacy = check_screen_privacy(cfg, force_screen=True)
    if not privacy.allowed:
        return {"ok": False, "answer": privacy.reason}

    snap = capture_cursor_focus(
        active_process=privacy.active_process,
        window_title=privacy.window_title,
    )
    if snap is None:
        return {"ok": False, "answer": "تعذر التقاط منطقة المؤشر من الشاشة حالياً."}
    prompt = str(payload.get("prompt", "اشرح أو ترجم الشيء الموجود عند مؤشر الماوس في هذه اللقطة")).strip()
    speak_reply = bool(payload.get("speak_reply", False))
    reply = await router.generate(prompt, settings=cfg, screen=snap, is_voice=speak_reply, speed_override="fast")
    if speak_reply and cfg.voice_reply_enabled:
        hub.set_phase("speaking", reply.text[:60])
        asyncio.create_task(_speak_and_reset(reply.text))
    return {"ok": True, "answer": reply.text, "provider": reply.provider}


# ---------------- Gmail Inbox & Connected Accounts Hub ----------------
@app.get("/gmail/inbox")
async def get_gmail_inbox() -> dict[str, Any]:
    cfg = settings_mgr.current
    creds = get_provider_creds("gmail", db, settings=cfg)
    return await asyncio.to_thread(
        fetch_important_gmail_metadata,
        cfg,
        email_override=creds.get("email", ""),
        password_override=creds.get("app_password", ""),
    )


@app.get("/accounts")
async def get_connected_accounts() -> dict[str, Any]:
    items = list_accounts_public(db, settings=settings_mgr.current)
    connected_count = sum(1 for a in items if a.get("connected"))
    return {"total": len(items), "connected_count": connected_count, "accounts": items}


@app.post("/accounts/connect")
async def connect_account_endpoint(payload: dict[str, Any]) -> dict[str, Any]:
    provider = str(payload.get("provider") or "").strip().lower()
    if not provider:
        return {"ok": False, "error": "حدد اسم المنصة (provider) المطلوب ربطها."}
    creds = payload.get("creds") if isinstance(payload.get("creds"), dict) else {}
    label = str(payload.get("account_label") or "").strip()
    res = connect_account(provider, creds, db, account_label=label, settings_mgr=settings_mgr)
    if res.get("ok"):
        hub.log("system", "accounts", f"تم ربط حساب {provider} بنجاح")
        hub.broadcast("accounts_updated", {"provider": provider})
    return res


@app.post("/accounts/{provider}/test")
async def verify_account_endpoint(provider: str) -> dict[str, Any]:
    res = await verify_connected_account(provider, db, settings=settings_mgr.current)
    hub.log("ai" if res.get("ok") else "warn", "accounts", f"فحص اتصال {provider}: {res.get('detail', '')}")
    return res


@app.post("/accounts/{provider}/open-login")
async def open_account_browser_login(provider: str) -> dict[str, Any]:
    res = await asyncio.to_thread(
        open_account_in_soony_browser,
        provider,
        db,
        data_dir=settings_mgr.data_dir,
    )
    if res.get("ok"):
        hub.log("system", "accounts", f"فتح تسجيل دخول {provider} في متصفح سوني الدائم")
        hub.broadcast("accounts_updated", {"provider": provider})
    return res


@app.post("/accounts/{provider}/action")
async def run_account_action_endpoint(provider: str, payload: dict[str, Any]) -> dict[str, Any]:
    action = str(payload.get("action") or "").strip()
    params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
    if not action:
        return {"ok": False, "text": "حدد العملية المطلوب تنفيذها على الحساب."}
    res = await execute_account_action(provider, action, params, db, settings=settings_mgr.current)
    hub.log("ai" if res.get("ok") else "warn", "accounts", f"{provider}.{action}: {str(res.get('text', ''))[:90]}")
    return res


@app.delete("/accounts/{provider}")
async def disconnect_account_endpoint(provider: str) -> dict[str, Any]:
    db.delete_connected_account(provider.strip().lower())
    hub.log("system", "accounts", f"تم فصل حساب {provider}")
    hub.broadcast("accounts_updated", {"provider": provider})
    return {"ok": True, "provider": provider.strip().lower()}


# ---------------- Overview, Briefing & Search ----------------
@app.get("/overview")
async def get_overview() -> dict[str, Any]:
    tasks = db.list_tasks()
    done_today = sum(1 for t in tasks if t["status"] == "done")
    reminders = db.list_reminders()
    pending_reminders = [r for r in reminders if r["status"] == "pending"]
    outputs = db.list_outputs()
    routines = db.list_routines()
    activity = db.get_activity_summary(days=1)
    return {
        "tasks_total": len(tasks),
        "tasks_done": done_today,
        "pending_tasks": [t for t in tasks if t["status"] != "done"][:5],
        "upcoming_reminders": pending_reminders[:5],
        "outputs_count": len(outputs),
        "recent_outputs": outputs[:4],
        "routines": routines[:4],
        "activity_today": activity,
    }


@app.get("/search")
async def search_workspace(q: str = "") -> dict[str, Any]:
    if not q.strip():
        return {"sessions": [], "memories": [], "tasks": [], "outputs": [], "workflows": []}
    return db.search_all(q)


@app.get("/db/stats")
async def get_database_stats() -> dict[str, Any]:
    if hasattr(db, "get_db_stats"):
        try:
            return db.get_db_stats()
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
    return {
        "ok": True,
        "sessions": len(db.list_sessions()),
        "memories": len(db.list_memories(limit=500)),
        "tasks": len(db.list_tasks()),
        "outputs": len(db.list_outputs()),
        "fts5_enabled": False,
    }


@app.get("/db/search")
async def search_database_fts(q: str = "", limit: int = 20) -> dict[str, Any]:
    clean_q = q.strip()
    if not clean_q:
        return {"query": "", "sessions": [], "memories": [], "tasks": [], "outputs": [], "workflows": [], "apps": []}
    if hasattr(db, "search_all_fts"):
        try:
            return db.search_all_fts(clean_q, limit=limit)
        except TypeError:
            return db.search_all_fts(clean_q)
        except Exception:
            pass
    return db.search_all(clean_q)


# ---------------- Smart Clipboard History ----------------
@app.get("/clipboard/history")
async def list_clipboard_history(q: str = "", kind: str = "all", limit: int = 50) -> list[dict[str, Any]]:
    return db.list_clipboard_history(query=q, kind=kind, limit=limit)


@app.post("/clipboard/history")
async def add_clipboard_entry(payload: dict[str, Any]) -> dict[str, Any]:
    content = str(payload.get("content") or "").strip()
    source_app = str(payload.get("source_app") or "manual")
    if not content:
        return {"ok": False, "error": "المحتوى فارغ"}
    item = db.record_clipboard_entry(content, source_app=source_app)
    if not item:
        return {"ok": False, "blocked": True, "error": "تم تجاهل النص حفاظاً على الخصوصية والأمان."}
    hub.broadcast("workspace_updated", {"kind": "clipboard"})
    return item


@app.post("/clipboard/history/{item_id}/pin")
async def toggle_clipboard_pin(item_id: str) -> dict[str, Any]:
    updated = db.toggle_clipboard_pin(item_id)
    hub.broadcast("workspace_updated", {"kind": "clipboard"})
    return updated or {"ok": False}


@app.post("/clipboard/history/{item_id}/copy")
async def copy_clipboard_entry(item_id: str) -> dict[str, Any]:
    item = db.get_clipboard_entry(item_id)
    if not item:
        return {"ok": False, "error": "العنصر غير موجود"}
    try:
        import pyperclip

        pyperclip.copy(item["content"])
        return {"ok": True, "item": item}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.delete("/clipboard/history/{item_id}")
async def delete_clipboard_entry(item_id: str) -> dict[str, bool]:
    db.delete_clipboard_entry(item_id)
    hub.broadcast("workspace_updated", {"kind": "clipboard"})
    return {"ok": True}


@app.delete("/clipboard/history")
async def clear_clipboard_history(keep_pinned: bool = True) -> dict[str, bool]:
    db.clear_clipboard_history(keep_pinned=keep_pinned)
    hub.broadcast("workspace_updated", {"kind": "clipboard"})
    return {"ok": True}


@app.get("/skills")
async def list_skills(family: str = "all", q: str = "") -> dict[str, Any]:
    usage = db.get_skill_usage()
    items = cua_agent.skills.list_catalog(usage)
    if family and family != "all":
        items = [s for s in items if s["family"] == family]
    if q.strip():
        ql = q.strip().lower()
        items = [
            s
            for s in items
            if ql in s["id"].lower()
            or ql in s["title_ar"].lower()
            or ql in s["description_ar"].lower()
        ]
    return {"total": cua_agent.skills.count, "skills": items}


@app.post("/skills/run")
async def run_skill_endpoint(payload: dict[str, Any]) -> dict[str, Any]:
    skill_id = str(payload.get("skill_id") or "").strip()
    args = payload.get("args")
    if isinstance(args, str):
        args = {"input": args}
    return await cua_agent.execute_skill(skill_id, args if isinstance(args, dict) else None, settings_mgr.current)


@app.get("/skills/analytics")
async def get_skills_analytics() -> dict[str, Any]:
    usage = db.get_skill_usage()
    catalog = cua_agent.skills.list_catalog(usage)
    used = [s for s in catalog if s["runs"] > 0]
    used.sort(key=lambda x: x["runs"], reverse=True)
    by_family: dict[str, int] = {}
    for s in catalog:
        by_family[s["family"]] = by_family.get(s["family"], 0) + s["runs"]
    return {
        "total_skills": cua_agent.skills.count,
        "total_runs": sum(usage.values()),
        "top_skills": [{"id": s["id"], "title_ar": s["title_ar"], "family": s["family"], "runs": s["runs"]} for s in used[:8]],
        "by_family": by_family,
    }


async def _execute_workflow_steps(steps: list[dict[str, Any]], name: str = "سلسلة مهارات") -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    cfg = settings_mgr.current
    for idx, step in enumerate(steps[:12], start=1):
        sid = str(step.get("skill_id") or "").strip()
        if not sid:
            continue
        spec = cua_agent.skills.get_spec(sid)
        hub.broadcast(
            "agent_step",
            {"step": idx, "total": len(steps[:12]), "action": "run_skill", "description": spec.title_ar if spec else sid},
        )
        args = step.get("args")
        res = await cua_agent.execute_skill(sid, args if isinstance(args, dict) else None, cfg)
        results.append({"skill_id": sid, "title_ar": spec.title_ar if spec else sid, **res})
    hub.broadcast("agent_finished", {"message": f"انتهى تشغيل {name} ({len(results)} خطوات)"})
    return {
        "ok": all(r.get("ok") for r in results) if results else False,
        "name": name,
        "count": len(results),
        "results": results,
    }


@app.post("/skills/workflow")
async def run_adhoc_workflow(payload: dict[str, Any]) -> dict[str, Any]:
    steps = payload.get("steps") or []
    name = str(payload.get("name") or "سلسلة مهارات سريعة")
    if not isinstance(steps, list) or not steps:
        return {"ok": False, "error": "أضف خطوة واحدة على الأقل."}
    return await _execute_workflow_steps(steps, name=name)


@app.get("/workflows")
async def list_workflows() -> list[dict[str, Any]]:
    return db.list_workflows()


@app.post("/workflows")
async def create_workflow(payload: dict[str, Any]) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip() or "سلسلة مخصصة"
    desc = str(payload.get("description") or "").strip()
    steps = payload.get("steps") or []
    return db.create_workflow(name=name, description=desc, steps=steps if isinstance(steps, list) else [])


@app.post("/workflows/{workflow_id}/run")
async def run_saved_workflow(workflow_id: str) -> dict[str, Any]:
    wf = db.get_workflow(workflow_id)
    if not wf:
        return {"ok": False, "error": "السلسلة غير موجودة"}
    res = await _execute_workflow_steps(wf.get("steps", []), name=wf["name"])
    db.mark_workflow_run(workflow_id)
    return {**res, "workflow": db.get_workflow(workflow_id)}


@app.delete("/workflows/{workflow_id}")
async def delete_workflow(workflow_id: str) -> dict[str, bool]:
    db.delete_workflow(workflow_id)
    return {"ok": True}


@app.post("/briefing")
async def trigger_briefing(speak: bool = False) -> dict[str, Any]:
    cfg = settings_mgr.current
    tasks = [t for t in db.list_tasks() if t["status"] != "done"]
    rems = [r for r in db.list_reminders() if r["status"] == "pending"]
    weather_txt = ""
    if cfg.city.strip():
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                r = await client.get(f"https://wttr.in/{cfg.city.strip()}?format=%t+%C")
                if r.status_code == 200 and r.text.strip():
                    weather_txt = f" الجو في {cfg.city.strip()} دلوقتي {r.text.strip()}."
        except Exception:
            pass
    gmail_items: list[dict[str, str]] = []
    gmail_note = ""
    if cfg.gmail_enabled:
        gmail_res = await asyncio.to_thread(fetch_important_gmail_metadata, cfg, 5)
        gmail_items = gmail_res.get("items") or []
        gmail_note = str(gmail_res.get("note") or "")
    summary = (
        f"أهلاً يا {cfg.user_name}!{weather_txt} "
        f"عندك {len(tasks)} مهام مفتوحة، و{len(rems)} تذكيرات قادمة."
    )
    if tasks:
        summary += f" أهم مهمة: {tasks[0]['title']}."
    if gmail_items:
        summary += f" وعندك {len(gmail_items)} إيميلات مهمة في Gmail أهمها: {gmail_items[0]['subject'][:45]}."
    if speak and cfg.voice_reply_enabled:
        hub.set_phase("speaking", summary[:60])
        asyncio.create_task(_speak_and_reset(summary))
    return {
        "summary": summary,
        "weather": weather_txt.strip(),
        "open_tasks": len(tasks),
        "pending_reminders": len(rems),
        "gmail_count": len(gmail_items),
        "gmail_items": gmail_items,
        "gmail_note": gmail_note,
    }


# ---------------- Tasks ----------------
@app.get("/tasks")
async def list_tasks(status: str = "all") -> list[dict[str, Any]]:
    return db.list_tasks(status=status)


@app.post("/tasks")
async def create_task(payload: dict[str, Any]) -> dict[str, Any]:
    t = db.create_task(
        title=payload.get("title", "مهمة جديدة"),
        priority=payload.get("priority", "medium"),
        deadline=payload.get("deadline", ""),
        subtasks=payload.get("subtasks", []),
        source=payload.get("source", "manual"),
    )
    hub.broadcast("workspace_updated", {"kind": "tasks"})
    return t


@app.patch("/tasks/{task_id}")
async def update_task(task_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    updated = db.update_task(task_id, patch)
    hub.broadcast("workspace_updated", {"kind": "tasks"})
    return updated or {"ok": False}


@app.delete("/tasks/{task_id}")
async def delete_task(task_id: str) -> dict[str, bool]:
    db.delete_task(task_id)
    hub.broadcast("workspace_updated", {"kind": "tasks"})
    return {"ok": True}


# ---------------- Reminders ----------------
@app.get("/reminders")
async def list_reminders() -> list[dict[str, Any]]:
    return db.list_reminders()


@app.post("/reminders")
async def create_reminder(payload: dict[str, Any]) -> dict[str, Any]:
    due_raw = payload.get("due_at") or payload.get("due_text") or ""
    due_iso = parse_natural_due_at(due_raw) if due_raw else parse_natural_due_at("بعد 15 دقيقة")
    rem = db.create_reminder(
        title=payload.get("title", "تذكير"),
        due_at=due_iso,
        repeat_rule=payload.get("repeat_rule", ""),
    )
    hub.log("system", "reminder", f"تم جدولة تذكير: {rem['title']}")
    hub.broadcast("workspace_updated", {"kind": "reminders"})
    return rem


@app.patch("/reminders/{reminder_id}")
async def update_reminder(reminder_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    if "snooze_minutes" in patch:
        mins = int(patch["snooze_minutes"])
        patch = {"due_at": parse_natural_due_at(f"بعد {mins} دقيقة"), "status": "pending"}
    updated = db.update_reminder(reminder_id, patch)
    hub.broadcast("workspace_updated", {"kind": "reminders"})
    return updated or {"ok": False}


@app.delete("/reminders/{reminder_id}")
async def delete_reminder(reminder_id: str) -> dict[str, bool]:
    db.delete_reminder(reminder_id)
    hub.broadcast("workspace_updated", {"kind": "reminders"})
    return {"ok": True}


# ---------------- Outputs & Artifacts ----------------
@app.get("/outputs")
async def list_outputs(kind: str = "all", q: str = "") -> list[dict[str, Any]]:
    return db.list_outputs(kind=kind, query=q)


@app.post("/outputs")
async def create_output(payload: dict[str, Any]) -> dict[str, Any]:
    title = payload.get("title", "مستند سوني")
    kind = payload.get("kind", "note")
    content = payload.get("content", "")
    outputs_dir = Path(settings_mgr.current.outputs_dir)
    file_path, folder_path = generate_artifact_file(title, kind, content, outputs_dir)
    out = db.create_output(
        title=title,
        kind=kind,
        content=content,
        file_path=file_path,
        folder_path=folder_path,
    )
    hub.log("system", "outputs", f"تم حفظ مخرج ({kind}): {title}")
    hub.broadcast("workspace_updated", {"kind": "outputs"})
    return out


@app.post("/outputs/open")
async def open_output_path(payload: dict[str, Any]) -> dict[str, Any]:
    target = payload.get("path", "")
    reveal = bool(payload.get("reveal", False))
    if not target or not os.path.exists(target):
        return {"ok": False, "error": "المسار غير موجود"}
    try:
        if reveal:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(target)])
        else:
            os.startfile(os.path.normpath(target))  # type: ignore[attr-defined]
        return {"ok": True}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.delete("/outputs/{output_id}")
async def delete_output(output_id: str) -> dict[str, bool]:
    db.delete_output(output_id)
    hub.broadcast("workspace_updated", {"kind": "outputs"})
    return {"ok": True}


# ---------------- Routines / Modes (عاداتك) ----------------
@app.get("/routines")
async def list_routines() -> list[dict[str, Any]]:
    return db.list_routines()


@app.post("/routines")
async def create_routine(payload: dict[str, Any]) -> dict[str, Any]:
    r = db.create_routine(
        name=payload.get("name", "وضع جديد"),
        icon=payload.get("icon", "sparkles"),
        apps=payload.get("apps", []),
        urls=payload.get("urls", []),
        gaming_mode=bool(payload.get("gaming_mode", False)),
        theme=payload.get("theme", ""),
        system_hint=payload.get("system_hint", ""),
    )
    hub.broadcast("workspace_updated", {"kind": "routines"})
    return r


@app.post("/routines/{routine_id}/activate")
async def run_routine(routine_id: str) -> dict[str, Any]:
    return activate_routine(routine_id, db, settings_mgr, hub)


@app.delete("/routines/{routine_id}")
async def delete_routine(routine_id: str) -> dict[str, bool]:
    db.delete_routine(routine_id)
    hub.broadcast("workspace_updated", {"kind": "routines"})
    return {"ok": True}


# ---------------- Memories & 2D Memory Map ----------------
@app.get("/memories")
async def get_memories(tier: str = "all", q: str = "") -> list[dict[str, Any]]:
    return db.list_memories(tier=tier, query=q)


@app.get("/memories/graph")
async def get_memories_graph(tier: str = "all", q: str = "") -> dict[str, Any]:
    mems = db.list_memories(tier=tier, query=q)
    return build_memory_graph(mems)


@app.post("/memories")
async def add_memory(payload: dict[str, str]) -> dict[str, Any]:
    m = db.add_memory(
        content=payload.get("content", ""),
        tier=payload.get("tier", "core"),
        category=payload.get("category", "general"),
        app_context=payload.get("app_context", ""),
    )
    hub.broadcast("workspace_updated", {"kind": "memories"})
    return m


@app.patch("/memories/{memory_id}")
async def update_memory(memory_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    m = db.update_memory(memory_id, patch)
    hub.broadcast("workspace_updated", {"kind": "memories"})
    return m or {"ok": False}


@app.delete("/memories/{memory_id}")
async def delete_memory(memory_id: str) -> dict[str, bool]:
    db.delete_memory(memory_id)
    hub.broadcast("workspace_updated", {"kind": "memories"})
    return {"ok": True}


@app.delete("/memories")
async def wipe_all_memories() -> dict[str, bool]:
    db.wipe_memories()
    hub.log("warn", "memory", "تم مسح جميع الذكريات بطلب المستخدم")
    hub.broadcast("workspace_updated", {"kind": "memories"})
    return {"ok": True}


@app.post("/memories/import")
async def import_lore(payload: dict[str, str]) -> dict[str, Any]:
    items = import_lore_text(payload.get("text", ""), db)
    hub.log("ai", "memory", f"تم استيراد {len(items)} ذكريات من نص خارجي")
    hub.broadcast("workspace_updated", {"kind": "memories"})
    return {"imported": len(items), "items": items}


# ---------------- Local Activity Tracking ----------------
@app.get("/activity")
async def get_activity(days: int = 1) -> dict[str, Any]:
    return db.get_activity_summary(days=days)


@app.delete("/activity")
async def clear_activity() -> dict[str, bool]:
    db.clear_activity()
    hub.log("system", "activity", "تم مسح سجل النشاط المحلي")
    return {"ok": True}


# ---------------- Voice & Logs ----------------
@app.post("/voice/wake")
async def trigger_wake() -> dict[str, bool]:
    voice_mgr.trigger_manual_wake()
    return {"ok": True}


@app.post("/voice/cancel")
async def trigger_cancel() -> dict[str, bool]:
    voice_mgr.cancel_current_turn()
    return {"ok": True}


@app.post("/voice/mute")
async def toggle_mute(payload: dict[str, bool] | None = None) -> dict[str, Any]:
    cur = settings_mgr.current.mic_muted
    new_val = payload["muted"] if payload and "muted" in payload else (not cur)
    settings_mgr.update({"mic_muted": new_val})
    hub.log("system", "audio", "تم كتم المايك" if new_val else "تم تشغيل المايك")
    hub.broadcast("settings", settings_mgr.masked_public_view())
    return {"mic_muted": new_val}


@app.post("/voice/speak")
async def speak_text(req: SpeakRequest) -> dict[str, bool]:
    if voice_mgr.tts.is_speaking:
        voice_mgr.tts.stop_speaking()
        hub.set_phase("standby")
        return {"ok": True, "stopped": True}
    hub.set_phase("speaking", req.text[:60])
    asyncio.create_task(_speak_and_reset(req.text))
    return {"ok": True, "stopped": False}


@app.post("/voice/download-wake-model")
async def download_wake_model() -> dict[str, Any]:
    return await voice_mgr.wake.download_and_load()


@app.post("/voice/enroll-wake")
async def enroll_custom_wake() -> dict[str, Any]:
    res = await asyncio.to_thread(voice_mgr.enroll_wake_from_mic_sync, 1.7)
    return res


@app.delete("/voice/enroll-wake")
async def clear_custom_wake() -> dict[str, Any]:
    voice_mgr.custom_wake.clear_templates()
    return {"ok": True, "count": 0}


# ---------------- Webcam, PowerShell, Universal App Open & Downloads ----------------
@app.get("/camera/devices")
async def get_camera_devices() -> dict[str, Any]:
    cams = await asyncio.to_thread(list_cameras)
    return {"has_camera": bool(cams), "devices": cams, "count": len(cams)}


@app.post("/camera/capture")
async def capture_camera_endpoint(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = settings_mgr.current
    if cfg.incognito:
        return {"ok": False, "error": "الوضع الخفي شغال — الكاميرا محجوبة لحماية خصوصيتك."}
    body = payload or {}
    dev = str(body.get("device_name") or "").strip() or None
    save_file = bool(body.get("save", False))
    dest = None
    if save_file:
        out_dir = Path(cfg.outputs_dir or str(Path.home() / "Pictures" / "Soony"))
        dest = out_dir / f"soony_cam_{int(asyncio.get_running_loop().time())}.jpg"
    snap = await asyncio.to_thread(capture_webcam_frame, device_name=dev, save_path=dest)
    if snap is None:
        return {"ok": False, "error": "تعذر التقاط صورة من الكاميرا الآن."}
    hub.log("ai", "camera", f"تم التقاط صورة بالكاميرا ({snap.device_name})")
    return {
        "ok": True,
        "device": snap.device_name,
        "width": snap.width,
        "height": snap.height,
        "image_base64": snap.base64_jpeg,
        "path": str(dest) if dest else "",
    }


@app.post("/camera/ask")
async def ask_camera_endpoint(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = settings_mgr.current
    if cfg.incognito:
        return {"ok": False, "answer": "الوضع الخفي شغال — الكاميرا محجوبة لحماية خصوصيتك."}
    body = payload or {}
    dev = str(body.get("device_name") or "").strip() or None
    prompt = str(body.get("prompt") or "إيه اللي شايفاه قدامي في الكاميرا دلوقتي؟").strip()
    speak_reply = bool(body.get("speak_reply", False))
    snap = await asyncio.to_thread(capture_webcam_frame, device_name=dev)
    if snap is None:
        return {"ok": False, "answer": "ملقيتش كاميرا متاحة أو الكاميرا مشغولة دلوقتي."}
    reply = await router.generate(
        prompt=f"[صورة حية مرفقة من كاميرا الويب {snap.device_name} — حلّل وصف كل ما يظهر فيها من أشخاص وأشياء وتفاصيل وألوان بدقة] {prompt}",
        settings=cfg,
        is_voice=speak_reply,
        extra_image_bytes=snap.jpeg_bytes,
        extra_image_mime="image/jpeg",
        speed_override="fast",
    )
    if speak_reply and cfg.voice_reply_enabled:
        hub.set_phase("speaking", reply.text[:60])
        asyncio.create_task(_speak_and_reset(reply.text))
    return {
        "ok": True,
        "device": snap.device_name,
        "image_base64": snap.base64_jpeg,
        "answer": reply.text,
        "provider": reply.provider,
    }


@app.post("/powershell/execute")
async def execute_powershell_endpoint(payload: dict[str, Any]) -> dict[str, Any]:
    cmd = str(payload.get("command") or "").strip()
    visible = bool(payload.get("visible", False))
    cwd = str(payload.get("cwd") or "").strip() or None
    if not cmd and not visible:
        return {"ok": False, "output": "اكتب أمر PowerShell أولاً."}

    approved = await safety_gate.request_confirmation(
        action_type="run_powershell",
        summary=f"تشغيل أمر PowerShell: {cmd[:60] or 'فتح نافذة PowerShell'}",
        detail=f"سيتم تنفيذ:\n{cmd or 'فتح نافذة PowerShell تفاعلية أمامك'}",
    )
    if not approved:
        return {"ok": False, "output": "تم إلغاء التنفيذ بناءً على رفضك."}

    if visible:
        res = await asyncio.to_thread(open_powershell_visible, cmd, cwd=cwd)
        hub.log("ai", "powershell", res.get("text", "تم فتح PowerShell"))
        return {"ok": bool(res.get("ok")), "output": res.get("text", ""), "stdout": "", "stderr": ""}

    ps_res = await asyncio.to_thread(run_powershell_capture, cmd, cwd=cwd)
    hub.log("ai", "powershell", f"PowerShell exit={ps_res.get('returncode')}: {cmd[:50]}")
    return ps_res


@app.get("/system/apps")
async def list_installed_windows_apps(q: str = "", refresh: bool = False) -> dict[str, Any]:
    apps = await asyncio.to_thread(discover_installed_apps, refresh)
    if q.strip():
        ql = q.strip().lower()
        apps = [a for a in apps if ql in a["name"].lower()]
    return {"total": len(apps), "apps": apps[:80]}


@app.get("/apps")
async def list_catalog_apps(
    q: str = "",
    category: str = "",
    refresh: bool = False,
    limit: int = 80,
) -> dict[str, Any]:
    safe_limit = max(1, min(limit, 300))
    apps: list[dict[str, Any]] = []
    used_db = False
    if not refresh and hasattr(db, "list_installed_apps"):
        try:
            try:
                apps = db.list_installed_apps(query=q, category=category, limit=safe_limit) or []
            except TypeError:
                apps = db.list_installed_apps() or []
            if apps:
                used_db = True
        except Exception:
            apps = []
    if not apps:
        apps = await asyncio.to_thread(_scan_app_catalog_sync, refresh)
    if q.strip() and not used_db:
        ql = q.strip().lower()
        apps = [
            a
            for a in apps
            if ql in str(a.get("name", "")).lower() or ql in str(a.get("aliases", "")).lower()
        ]
    if category.strip() and not used_db:
        cl = category.strip().lower()
        apps = [a for a in apps if str(a.get("category", "")).lower() == cl]
    return {"total": len(apps), "apps": apps[:safe_limit], "source": "db_catalog" if used_db else "live_scan"}


@app.post("/apps/scan")
async def scan_catalog_apps(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    apps = await asyncio.to_thread(_scan_app_catalog_sync, True)
    hub.log("system", "apps", f"تم إعادة فحص البرامج المثبتة ({len(apps)} برنامج)")
    hub.broadcast("workspace_updated", {"kind": "apps", "total": len(apps)})
    return {"ok": True, "total": len(apps), "apps": apps[:60]}


@app.post("/media/generate-video")
async def generate_video_endpoint(payload: dict[str, Any]) -> dict[str, Any]:
    prompt = str(payload.get("prompt") or "").strip()
    if not prompt:
        return {"ok": False, "text": "حددي وصف الفيديو المطلوب إنشاؤه."}
    try:
        duration_sec = max(3, min(30, int(payload.get("duration_sec") or 8)))
    except Exception:
        duration_sec = 8
    open_visible = bool(payload.get("open_visible", False))

    try:
        import agent.creative as creative_mod
    except Exception as exc:
        return {"ok": False, "text": f"تعذر تحميل محرك الوسائط: {exc}"}

    gen_fn = getattr(creative_mod, "generate_video_file", None)
    if not callable(gen_fn):
        return {"ok": False, "text": "ميزة توليد الفيديو قيد التجهيز في وحدة الإبداع."}

    res = await gen_fn(
        prompt=prompt,
        settings=settings_mgr.current,
        hub=hub,
        router=router,
        duration_sec=duration_sec,
        open_visible=open_visible,
    )
    if res.get("ok") and res.get("path"):
        vpath = str(res["path"])
        try:
            if hasattr(db, "record_media_artifact"):
                db.record_media_artifact(kind="video", path=vpath, prompt=prompt, metadata=res)
            elif hasattr(db, "add_media_artifact"):
                db.add_media_artifact(kind="video", path=vpath, prompt=prompt, metadata=res)
        except Exception:
            pass
        hub.log("ai", "media", f"تم توليد فيديو: {Path(vpath).name}")
        hub.broadcast("workspace_updated", {"kind": "media", "path": vpath})
    return res


@app.get("/media/file")
async def serve_media_file(path: str = "") -> FileResponse:
    resolved = _resolve_output_media_path(path)
    if resolved is None:
        raise HTTPException(status_code=403, detail="Path outside allowed outputs directory")
    if not resolved.exists() or not resolved.is_file():
        raise HTTPException(status_code=404, detail="Media file not found")
    ext = resolved.suffix.lower()
    mime = _MEDIA_MIME_MAP.get(ext) or mimetypes.guess_type(str(resolved))[0] or "application/octet-stream"
    return FileResponse(resolved, media_type=mime, filename=resolved.name)


def _get_cloud_sync_instance():
    try:
        import storage.cloud_sync as cs_mod
    except Exception:
        return None
    factory = getattr(cs_mod, "get_cloud_sync", None)
    if callable(factory):
        for call in (
            lambda: factory(db=db, settings=settings_mgr.current),
            lambda: factory(db=db),
            lambda: factory(),
        ):
            try:
                return call()
            except TypeError:
                continue
            except Exception:
                break
    cls = getattr(cs_mod, "CloudSyncManager", None)
    if cls:
        for call in (lambda: cls(db=db, settings=settings_mgr.current), lambda: cls(db)):
            try:
                return call()
            except TypeError:
                continue
    return None


@app.get("/cloud-db/status")
async def get_cloud_db_status() -> dict[str, Any]:
    mgr = _get_cloud_sync_instance()
    if mgr is not None and hasattr(mgr, "status"):
        try:
            st = mgr.status()
            if asyncio.iscoroutine(st):
                st = await st
            if isinstance(st, dict):
                return st
        except Exception as exc:
            return {"configured": False, "status": "error", "error": str(exc)}
    pending = 0
    if hasattr(db, "get_sync_stats"):
        try:
            stats = db.get_sync_stats() or {}
            pending = int(stats.get("pending", 0))
        except Exception:
            pending = 0
    device_id = db.get_device_id() if hasattr(db, "get_device_id") else "local"
    return {
        "configured": bool(settings_mgr.current.cloud_db_url.strip()),
        "provider": settings_mgr.current.cloud_db_provider,
        "status": "queued_locally_needs_online_config",
        "device_id": device_id,
        "pending_count": pending,
    }


@app.post("/cloud-db/config")
async def update_cloud_db_config(payload: dict[str, Any]) -> dict[str, Any]:
    patch: dict[str, Any] = {}
    key_map = {
        "provider": "cloud_db_provider",
        "cloud_db_provider": "cloud_db_provider",
        "url": "cloud_db_url",
        "cloud_db_url": "cloud_db_url",
        "key": "cloud_db_key",
        "cloud_db_key": "cloud_db_key",
        "repo": "cloud_sync_repo",
        "cloud_sync_repo": "cloud_sync_repo",
        "github_token": "github_token",
    }
    for src, dst in key_map.items():
        if src in payload and payload[src] is not None:
            val = str(payload[src]).strip()
            if dst in {"cloud_db_key", "github_token"} and ("..." in val or val == "***"):
                continue
            patch[dst] = val
    if "github_auto_push" in payload:
        patch["github_auto_push"] = bool(payload["github_auto_push"])
    if patch:
        settings_mgr.update(patch)
        hub.broadcast("settings", settings_mgr.masked_public_view())
        hub.log("system", "cloud_db", "تم تحديث إعدادات قاعدة البيانات السحابية والمزامنة")
    status = await get_cloud_db_status()
    return {"ok": True, "settings": settings_mgr.masked_public_view(), "status": status}


@app.post("/cloud-db/sync")
async def trigger_cloud_db_sync(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    mgr = _get_cloud_sync_instance()
    if mgr is None:
        return {"ok": False, "configured": False, "status": "queued_locally_needs_online_config"}
    for method_name in ("sync_pending", "sync_now", "flush"):
        fn = getattr(mgr, method_name, None)
        if callable(fn):
            try:
                res = fn()
                if asyncio.iscoroutine(res):
                    res = await res
                if isinstance(res, dict):
                    return res
                return {"ok": True, "result": res}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
    return {"ok": False, "status": "queued_locally_needs_online_config"}


def _get_self_trainer_instance():
    try:
        import agent.self_trainer as st_mod
    except Exception:
        return None
    factory = getattr(st_mod, "get_self_trainer", None)
    if callable(factory):
        for call in (
            lambda: factory(db=db, settings_mgr=settings_mgr, hub=hub),
            lambda: factory(db=db, settings=settings_mgr.current, hub=hub),
            lambda: factory(db=db),
            lambda: factory(),
        ):
            try:
                return call()
            except TypeError:
                continue
            except Exception:
                break
    return None


@app.get("/learning/status")
async def get_learning_status() -> dict[str, Any]:
    trainer = _get_self_trainer_instance()
    target_min = max(60, int(getattr(settings_mgr.current, "daily_study_min_minutes", 60) or 60))
    if trainer is not None and hasattr(trainer, "status"):
        try:
            st = trainer.status()
            if asyncio.iscoroutine(st):
                st = await st
            if isinstance(st, dict):
                st.setdefault("target_minutes", target_min)
                st.setdefault("auto_daily_study_enabled", settings_mgr.current.auto_daily_study_enabled)
                return st
        except Exception as exc:
            return {"ok": False, "error": str(exc), "target_minutes": target_min}
    active_sec = 0.0
    if hasattr(db, "list_study_sessions"):
        try:
            sessions = db.list_study_sessions(limit=1) or []
            if sessions:
                active_sec = float(sessions[0].get("active_seconds") or 0.0)
        except Exception:
            pass
    return {
        "running": False,
        "active_seconds": active_sec,
        "active_minutes": round(active_sec / 60.0, 1),
        "target_minutes": target_min,
        "auto_daily_study_enabled": settings_mgr.current.auto_daily_study_enabled,
    }


@app.post("/learning/start")
async def start_learning_session(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    trainer = _get_self_trainer_instance()
    if trainer is None:
        return {"ok": False, "message": "محرك التعلم الذاتي غير محمل حالياً."}
    body = payload or {}
    topic = str(body.get("topic") or "").strip() or None
    force = bool(body.get("force", True))
    fn = getattr(trainer, "start_daily_session", None)
    if callable(fn):
        try:
            res = fn(topic=topic, force=force)
            if asyncio.iscoroutine(res):
                res = await res
            return res if isinstance(res, dict) else {"ok": True, "result": res}
        except TypeError:
            res = fn()
            if asyncio.iscoroutine(res):
                res = await res
            return res if isinstance(res, dict) else {"ok": True}
    return {"ok": False, "message": "start_daily_session unavailable"}


@app.post("/learning/stop")
async def stop_learning_session() -> dict[str, Any]:
    trainer = _get_self_trainer_instance()
    if trainer is None:
        return {"ok": False, "running": False}
    fn = getattr(trainer, "stop_session", None)
    if callable(fn):
        res = fn()
        if asyncio.iscoroutine(res):
            res = await res
        return res if isinstance(res, dict) else {"ok": True, "running": False}
    return {"ok": False, "running": False}


@app.get("/learning/directives")
async def list_learning_directives(limit: int = 50) -> dict[str, Any]:
    if not hasattr(db, "list_self_directives"):
        return {"directives": [], "total": 0}
    try:
        items = db.list_self_directives(limit=max(1, min(limit, 200))) or []
        return {"directives": items, "total": len(items)}
    except Exception as exc:
        return {"directives": [], "total": 0, "error": str(exc)}


@app.get("/learning/repos")
async def list_learned_repos_endpoint(limit: int = 50) -> dict[str, Any]:
    if not hasattr(db, "list_learned_repos"):
        return {"repos": [], "total": 0}
    try:
        items = db.list_learned_repos(limit=max(1, min(limit, 200))) or []
        return {"repos": items, "total": len(items)}
    except Exception as exc:
        return {"repos": [], "total": 0, "error": str(exc)}


def _run_cmd_capture_sync(cmd: list[str], cwd: Path, timeout: float = 8.0) -> tuple[int, str, str]:
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=creationflags,
        )
        return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()
    except FileNotFoundError:
        return 127, "", f"{cmd[0]} not installed"
    except Exception as exc:
        return 1, "", str(exc)


def _inspect_git_repo_sync(repo_dir: Path) -> dict[str, Any]:
    git_exists = shutil.which("git") is not None
    gh_exists = shutil.which("gh") is not None
    initialized = (repo_dir / ".git").exists()
    branch = ""
    dirty_files: list[str] = []
    remote_url = ""
    if git_exists and initialized:
        rc, out, _ = _run_cmd_capture_sync(["git", "branch", "--show-current"], repo_dir)
        if rc == 0:
            branch = out
        rc, st_out, _ = _run_cmd_capture_sync(["git", "status", "--porcelain"], repo_dir)
        if rc == 0 and st_out:
            dirty_files = [ln for ln in st_out.splitlines() if ln.strip()]
        rc, r_out, _ = _run_cmd_capture_sync(["git", "remote", "get-url", "origin"], repo_dir)
        if rc == 0:
            remote_url = r_out
    gh_authenticated = False
    if gh_exists:
        rc, _, _ = _run_cmd_capture_sync(["gh", "auth", "status"], repo_dir, timeout=5.0)
        gh_authenticated = rc == 0
    has_token = bool(settings_mgr.current.github_token.strip())
    auth_ok = gh_authenticated or has_token
    return {
        "repo_dir": str(repo_dir),
        "git_installed": git_exists,
        "gh_installed": gh_exists,
        "initialized": initialized,
        "branch": branch,
        "dirty_count": len(dirty_files),
        "remote_url": remote_url,
        "gh_authenticated": gh_authenticated,
        "auth_required": not (initialized and remote_url and auth_ok),
    }


@app.get("/git/status")
async def get_git_status() -> dict[str, Any]:
    repo_dir = Path(r"D:\Soony") if Path(r"D:\Soony").exists() else Path.cwd()
    return await asyncio.to_thread(_inspect_git_repo_sync, repo_dir)


@app.post("/git/sync")
async def run_git_sync(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = payload or {}
    repo_dir = Path(r"D:\Soony") if Path(r"D:\Soony").exists() else Path.cwd()
    status = await asyncio.to_thread(_inspect_git_repo_sync, repo_dir)
    if not status["git_installed"]:
        return {"ok": False, "auth_required": True, "message": "أداة git غير مثبتة على الجهاز.", **status}
    if not status["initialized"]:
        return {
            "ok": False,
            "auth_required": True,
            "needs_init": True,
            "message": "المجلد ليس مستودع Git مهيأ بـ remote بعد.",
            **status,
        }
    if not status["remote_url"] or (not status["gh_authenticated"] and not settings_mgr.current.github_token.strip()):
        return {
            "ok": False,
            "auth_required": True,
            "message": "المزامنة مع GitHub تحتاج تسجيل دخول `gh auth login` أو إضافة GitHub Token ورابط remote.",
            **status,
        }

    msg = str(body.get("message") or "chore(soony): sync local updates").strip()
    tag = str(body.get("tag") or "").strip()

    def _sync_exec() -> dict[str, Any]:
        # Refuse commit/push if data/settings.json is tracked or unignored so local API keys never leak
        gitignore = repo_dir / ".gitignore"
        if not gitignore.exists():
            return {"ok": False, "auth_required": True, "message": "أضف .gitignore لاستبعاد data/settings.json قبل الدفع لـ GitHub."}
        rc, out, err = _run_cmd_capture_sync(["git", "add", "-A"], repo_dir)
        if rc != 0:
            return {"ok": False, "message": f"git add failed: {err or out}"}
        rc, cached_files, _ = _run_cmd_capture_sync(["git", "diff", "--cached", "--name-only"], repo_dir)
        if "data/settings.json" in cached_files.splitlines():
            _run_cmd_capture_sync(["git", "reset", "HEAD", "data/settings.json"], repo_dir)
        if cached_files.strip():
            rc, c_out, c_err = _run_cmd_capture_sync(["git", "commit", "-m", msg], repo_dir)
            if rc != 0 and "nothing to commit" not in (c_out + c_err).lower():
                return {"ok": False, "message": f"git commit failed: {c_err or c_out}"}
        if tag:
            _run_cmd_capture_sync(["git", "tag", "-f", tag], repo_dir)
        rc, p_out, p_err = _run_cmd_capture_sync(["git", "push"], repo_dir, timeout=20.0)
        if rc != 0:
            needs_auth = any(k in (p_err or "").lower() for k in ("auth", "permission", "credential", "denied", "403"))
            return {"ok": False, "auth_required": needs_auth, "message": f"git push failed: {p_err or p_out}"}
        if tag:
            _run_cmd_capture_sync(["git", "push", "origin", tag], repo_dir, timeout=15.0)
        return {"ok": True, "auth_required": False, "message": "تمت المزامنة والرفع على GitHub بنجاح.", "output": p_out}

    result = await asyncio.to_thread(_sync_exec)
    return {**status, **result}


@app.get("/license/status")
async def get_license_status_endpoint(raw_request: Request, client_ip: str = "") -> dict[str, Any]:
    if hasattr(db, "ensure_license_codes_seeded"):
        try:
            db.ensure_license_codes_seeded(50)
        except Exception:
            pass
    ip = _resolve_client_ip(raw_request, client_ip)
    if hasattr(db, "get_license_status"):
        try:
            return db.get_license_status(current_version=SOONY_APP_VERSION, client_ip=ip)
        except TypeError:
            return db.get_license_status()
    return {
        "total_codes": 0,
        "activated": True,
        "activated_code": "",
        "bound_ip": ip,
        "current_ip": ip,
        "needs_activation": False,
        "app_locked": False,
        "mismatch_attempts": 0,
        "version": SOONY_APP_VERSION,
    }


@app.post("/license/activate")
async def activate_license_endpoint(payload: dict[str, Any], raw_request: Request) -> dict[str, Any]:
    code = str(payload.get("code") or "").strip().upper()
    ip = _resolve_client_ip(raw_request, str(payload.get("client_ip") or ""))
    if hasattr(db, "ensure_license_codes_seeded"):
        try:
            db.ensure_license_codes_seeded(50)
        except Exception:
            pass
    # Pull remote central license bindings first when online sync is configured
    mgr = _get_cloud_sync_instance()
    if mgr is not None and hasattr(mgr, "sync_pending"):
        try:
            st = mgr.sync_pending()
            if asyncio.iscoroutine(st):
                await st
        except Exception:
            pass
    if not hasattr(db, "activate_license_code"):
        return {"ok": False, "activated": False, "message": "نظام الأكواد غير مفعّل في قاعدة البيانات."}
    res = db.activate_license_code(code, client_ip=ip, current_version=SOONY_APP_VERSION)
    _export_license_codes_to_file()
    if mgr is not None and hasattr(mgr, "sync_pending"):
        try:
            async def _bg_push():
                try:
                    out = mgr.sync_pending()
                    if asyncio.iscoroutine(out):
                        await out
                except Exception:
                    pass

            asyncio.create_task(_bg_push())
        except Exception:
            pass
    hub.broadcast("license_updated", res)
    return res


@app.get("/license/codes")
async def list_license_codes_endpoint(export: bool = True) -> dict[str, Any]:
    if hasattr(db, "ensure_license_codes_seeded"):
        try:
            db.ensure_license_codes_seeded(50)
        except Exception:
            pass
    codes = db.list_license_codes(include_codes=True) if hasattr(db, "list_license_codes") else []
    export_path = _export_license_codes_to_file(codes) if export else None
    return {
        "total": len(codes),
        "export_path": str(export_path) if export_path else "",
        "codes": codes,
    }


def _lookup_religion(query: str, max_items: int = 5) -> dict[str, Any]:
    try:
        from agent.religious_knowledge import lookup_religious_knowledge

        return lookup_religious_knowledge(query, max_items=max_items)
    except Exception as exc:
        return {"matched": False, "items": [], "formatted_context": "", "error": str(exc)}


@app.get("/religion/search")
async def search_religious_knowledge_endpoint(q: str = "", limit: int = 5) -> dict[str, Any]:
    return _lookup_religion(q, max_items=max(1, min(limit, 15)))


@app.post("/religion/ask")
async def ask_religious_knowledge_endpoint(payload: dict[str, Any]) -> dict[str, Any]:
    query = str(
        payload.get("q") or payload.get("query") or payload.get("question") or payload.get("prompt") or ""
    ).strip()
    if not query:
        return {"ok": False, "matched": False, "items": [], "answer": "اكتبي سؤالك الديني أو موضوع الذكر المطلوب."}
    ref = _lookup_religion(query, max_items=5)
    answer = str(ref.get("formatted_context") or "").strip()
    use_llm = bool(payload.get("use_llm", False))
    cfg = settings_mgr.current
    if use_llm and (cfg.gemini_api_key.strip() or cfg.groq_api_key.strip()):
        try:
            rep = await router.generate(
                prompt=query,
                settings=cfg,
                is_voice=False,
                speed_override="fast",
            )
            if rep.text and rep.provider != "none":
                answer = rep.text
        except Exception:
            pass
    return {
        "ok": True,
        "matched": bool(ref.get("matched")),
        "items": ref.get("items", []),
        "formatted_context": ref.get("formatted_context", ""),
        "answer": answer or "لم يتم العثور على مرجع مباشر، جربي صياغة أوضح للسؤال.",
    }


def _parse_semver(ver: str) -> tuple[int, ...]:
    nums: list[int] = []
    for part in str(ver or "").lstrip("vV").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        if digits:
            nums.append(int(digits))
        else:
            break
    return tuple(nums) or (0,)


@app.get("/app/check-updates")
async def check_app_updates() -> dict[str, Any]:
    cfg = settings_mgr.current
    repo = str(cfg.cloud_sync_repo or "").strip()
    if "/" not in repo or repo.startswith(("http://", "https://")):
        repo = "Mohamedadel2008/soony"
    current_v = SOONY_APP_VERSION
    fallback_url = f"https://github.com/{repo}/releases"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"Soony/{current_v}",
    }
    if cfg.github_token.strip():
        headers["Authorization"] = f"Bearer {cfg.github_token.strip()}"
    try:
        async with httpx.AsyncClient(timeout=4.5) as client:
            r = await client.get(f"https://api.github.com/repos/{repo}/releases/latest", headers=headers)
        if r.status_code == 200:
            data = r.json() or {}
            tag = str(data.get("tag_name") or "").strip()
            latest_v = tag.lstrip("vV") or current_v
            rel_url = str(data.get("html_url") or fallback_url)
            update_avail = _parse_semver(latest_v) > _parse_semver(current_v)
            return {
                "current_version": current_v,
                "latest_version": latest_v,
                "update_available": update_avail,
                "release_url": rel_url,
                "repo": repo,
                "message": (
                    f"يتوفر تحديث جديد: الإصدار {latest_v}"
                    if update_avail
                    else f"أنت على أحدث إصدار حالياً ({current_v})"
                ),
            }
        return {
            "current_version": current_v,
            "latest_version": current_v,
            "update_available": False,
            "release_url": fallback_url,
            "repo": repo,
            "message": f"الإصدار الحالي {current_v} جاهز ومحدّث (حالة المستودع HTTP {r.status_code}).",
        }
    except Exception as exc:
        return {
            "current_version": current_v,
            "latest_version": current_v,
            "update_available": False,
            "release_url": fallback_url,
            "repo": repo,
            "message": f"الإصدار الحالي {current_v} (تعذر فحص GitHub الآن: {type(exc).__name__}).",
        }


@app.post("/system/open")
async def open_system_target(payload: dict[str, Any]) -> dict[str, Any]:
    target = str(payload.get("target") or payload.get("query") or "").strip()
    if not target:
        return {"ok": False, "text": "حددي اسم البرنامج أو المجلد أو الملف المطلوب فتحه."}
    res = await asyncio.to_thread(
        open_anything_on_device,
        target,
        extra_roots=list(getattr(settings_mgr.current, "allowed_directories", []) or []),
    )
    hub.log("ai" if res.get("ok") else "warn", "launcher", str(res.get("text") or target))
    return res


@app.get("/downloads/search")
async def search_winget_endpoint(q: str = "") -> dict[str, Any]:
    items = await asyncio.to_thread(search_winget_packages, q) if q.strip() else []
    return {"items": items, "count": len(items)}


@app.post("/downloads/fetch")
async def fetch_download_or_install(payload: dict[str, Any]) -> dict[str, Any]:
    url = str(payload.get("url") or "").strip()
    package = str(payload.get("package") or payload.get("query") or "").strip()
    filename = str(payload.get("filename") or "").strip() or None
    visible = bool(payload.get("visible", False))

    if url:
        risky = needs_download_confirmation(url, filename)
        approved = await safety_gate.request_confirmation(
            action_type="download_file",
            summary=f"تنزيل ملف {'تنفيذي ' if risky else ''}من الإنترنت إلى Downloads",
            detail=f"الرابط: {url}",
        )
        if not approved:
            return {"ok": False, "text": "تم إلغاء التنزيل بناءً على رفضك."}
        return await download_file_from_url(url=url, filename=filename, hub=hub)

    if package:
        approved = await safety_gate.request_confirmation(
            action_type="install_app",
            summary=f"تنزيل وتثبيت برنامج عبر winget: {package}",
            detail=f"سيتم البحث وتثبيت الحزمة «{package}» على جهازك.",
        )
        if not approved:
            return {"ok": False, "text": "تم إلغاء التثبيت بناءً على رفضك."}
        return await install_winget_package(package, hub=hub, visible=visible)

    return {"ok": False, "text": "أرسلي رابط `url` أو اسم البرنامج `package` للتنزيل."}


@app.post("/voice/test-cue")
async def test_wake_cue() -> dict[str, Any]:
    cfg = settings_mgr.current
    cue = voice_mgr.tts.pick_wake_cue(getattr(cfg, "wake_cue_variants", None), cfg.wake_cue_text)
    await asyncio.to_thread(voice_mgr.tts.play_wake_cue_sync, cfg.tts_volume, cue)
    return {"ok": True, "cue": cue}


@app.post("/audio/test-voice")
async def test_soony_voice(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = settings_mgr.current
    sample = str(
        (payload or {}).get("text")
        or f"أهلاً يا {cfg.user_name}! أنا سوني، صوتي دلوقتي رقيق وناعم ومليان طاقة وحيوية، قولّي تحب نعمل إيه النهاردة!"
    ).strip()
    hub.set_phase("speaking", sample[:60])
    try:
        ok = await voice_mgr.tts.speak(sample, cfg)
    finally:
        hub.set_phase("idle", "")
    return {
        "ok": bool(ok),
        "voice": cfg.gemini_tts_voice,
        "style": getattr(cfg, "voice_style", "soft-lively"),
        "text": sample,
    }


@app.post("/audio/download-piper-voice")
async def download_piper_voice(payload: dict[str, str] | None = None) -> dict[str, Any]:
    voice_id = (payload or {}).get("voice_id") or getattr(settings_mgr.current, "piper_voice_id", "arabic-female")
    return await voice_mgr.tts.download_piper_voice(voice_id)


@app.post("/audio/download-whisper-model")
async def download_whisper_model(payload: dict[str, str] | None = None) -> dict[str, Any]:
    model_id = (payload or {}).get("model_id") or getattr(settings_mgr.current, "offline_stt_model", "base")
    return await voice_mgr.stt.download_whisper_model(model_id)


@app.get("/audio/devices")
async def get_audio_devices() -> dict[str, str]:
    st = voice_mgr.device_tracker.refresh_now(force_reinit=False)
    return {"input_name": st.input_name, "output_name": st.output_name}


@app.post("/audio/refresh-devices")
async def refresh_audio_devices() -> dict[str, str]:
    st = voice_mgr.device_tracker.refresh_now(force_reinit=True)
    return {"input_name": st.input_name, "output_name": st.output_name}


@app.get("/logs")
async def get_logs(level: str = "all", q: str = "") -> list[dict[str, Any]]:
    return hub.get_logs(level=level, query=q)


@app.delete("/logs")
async def clear_logs() -> dict[str, bool]:
    hub.clear_logs()
    return {"ok": True}


# ── Text Transform (AYO contextTransformText equivalent) ─────────────────────
_TRANSFORM_PROMPTS: dict[str, str] = {
    "translate": "ترجم النص التالي للإنجليزية بشكل احترافي وطبيعي:\n\n",
    "translate_ar": "ترجم النص التالي للعربية المصرية الواضحة والطبيعية:\n\n",
    "summarize": "لخص النص التالي في نقط قصيرة وواضحة:\n\n",
    "improve_arabic": "حسن أسلوب ولغة النص التالي بالعربي وخليه أكثر احترافية مع الحفاظ على المعنى:\n\n",
    "fix_grammar": "صحح الأخطاء الإملائية والنحوية في النص التالي فقط بدون تعليق:\n\n",
    "explain": "اشرح الفكرة أو المصطلح ده ببساطة كأنك بتشرح لشخص مش متخصص:\n\n",
}


@app.post("/text/transform")
async def transform_text(body: dict[str, Any]) -> dict[str, Any]:
    text = str(body.get("text", "")).strip()
    action = str(body.get("action", "translate"))
    if not text:
        from fastapi import HTTPException

        raise HTTPException(status_code=422, detail="text is required")
    prefix = _TRANSFORM_PROMPTS.get(action, "حوّل النص التالي:\n\n")
    prompt = prefix + text
    cfg = settings_mgr.current
    reply = await router.generate(prompt=prompt, settings=cfg, speed_override="fast")
    return {"result": reply.text.strip()}


# ── Workspace Affordances (AYO workspaceAffordanceReasoner) ──────────────────
_APP_AFFORDANCES: dict[str, list[str]] = {
    "winword": ["لخص هذا المستند", "صحح الإملاء في المستند", "حول المستند لنقط رئيسية", "اقترح عنواناً احترافياً"],
    "excel": ["اشرح هذا الجدول", "اقترح صيغة Excel مناسبة", "رتب البيانات وحللها", "فحص القيم المتكررة"],
    "code": ["اشرح الكود اللي قدامي", "راجع الكود لأي أخطاء", "اقترح تحسينات للأداء", "اكتب اختبارات Unit Tests"],
    "cursor": ["اشرح الكود اللي قدامي", "راجع التعديلات لأي أخطاء", "اقترح refactoring نظيف"],
    "pycharm": ["اشرح هذا الكود", "اقترح refactor", "اكتب unit tests"],
    "powershell": ["اشرح الأمر أو الخطأ اللي ظاهر", "اكتب سكربت أتمتة نظيف", "فحص سبب الفشل في الطرفية"],
    "windowsterminal": ["اشرح الرسالة اللي في التيرمينال", "اقترح أمر الحل المناسب"],
    "powerpnt": ["لخص هذا العرض التقديمي", "اقترح عناوين للشرائح", "اختصر محتوى الشريحة"],
    "teams": ["لخص آخر رسائل الاجتماع", "اكتب رد احترافي سريع", "استخرج مهام المتابعة"],
    "slack": ["لخص المحادثة الأخيرة", "اكتب رد سريع", "حوّل النقاش لقائمة مهام"],
    "notion": ["لخص هذه الصفحة", "استخرج مهام من الصفحة", "نظّم الملاحظات في جدول"],
    "obsidian": ["اربط الفكرة دي بذاكرة سوني", "لخص الملاحظات في 3 نقط"],
    "acrobat": ["لخص ملف الـ PDF ده", "ترجم الجزء المعروض من الـ PDF", "استخرج أهم الأرقام والتواريخ"],
}


def _compute_affordances(process_name: str, window_title: str = "") -> list[str]:
    low_proc = process_name.lower()
    low_title = window_title.lower()
    if any(b in low_proc for b in ("chrome", "msedge", "firefox", "brave", "opera")):
        if "youtube" in low_title:
            return ["لخص الفيديو أو المحاضرة اللي قدامي", "استخرج أهم النقط من الشاشة"]
        if "github" in low_title or "gitlab" in low_title:
            return ["اشرح المشروع أو الـ PR ده", "لخص التغييرات والملفات"]
        if "mail" in low_title or "gmail" in low_title or "outlook" in low_title:
            return ["لخص الرسالة واكتب رد احترافي", "ترجم الإيميل للعربي"]
        if "docs.google" in low_title or "sheets.google" in low_title:
            return ["لخص المستند أو الجدول ده", "راجع المحتوى واقترح تحسينات"]
        return ["لخص الصفحة المفتوحة دلوقتي", "ترجم المحتوى المعروض", "تحقق من صحة الخبر ده"]

    for key, items in _APP_AFFORDANCES.items():
        if key in low_proc:
            return items
    return ["إيه اللي قدامي على الشاشة؟", "لخصيلي اللي شايفاه في نقطتين", "استخرجي مهام من اللي قدامي"]


@app.post("/affordances")
async def get_affordances(body: dict[str, Any]) -> dict[str, Any]:
    process_name = str(body.get("process_name", ""))
    window_title = str(body.get("window_title", ""))
    return {
        "process_name": process_name,
        "window_title": window_title,
        "suggestions": _compute_affordances(process_name, window_title),
    }


@app.get("/window/active")
async def get_active_window() -> dict[str, Any]:
    cfg = settings_mgr.current
    if cfg.incognito:
        return {"title": "", "process_name": "", "is_browser": False, "incognito": True}
    proc, title = get_active_window_info()
    privacy = check_screen_privacy(cfg, process_name=proc, window_title=title)
    if not privacy.allowed:
        return {"title": "", "process_name": proc, "is_browser": False, "masked": True}
    is_browser = any(b in proc.lower() for b in ("chrome", "firefox", "msedge", "edge", "opera", "brave"))
    return {"title": title, "process_name": proc, "is_browser": is_browser, "masked": False}


@app.get("/affordances/current")
async def get_current_affordances() -> dict[str, Any]:
    win = await get_active_window()
    if win.get("incognito") or win.get("masked"):
        return {
            **win,
            "suggestions": ["الوضع الخفي أو حماية الخصوصية شغال — اسألني أي سؤال نصي مباشر"],
        }
    return {
        **win,
        "suggestions": _compute_affordances(win.get("process_name", ""), win.get("title", "")),
    }


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    q = hub.subscribe()
    try:
        await ws.send_json({"type": "health", "payload": hub.get_health()})
        await ws.send_json({"type": "phase", "payload": {"phase": hub.phase, "detail": ""}})
        while True:
            msg = await q.get()
            await ws.send_json(msg)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        hub.unsubscribe(q)
