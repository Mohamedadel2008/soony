from __future__ import annotations

import asyncio
import base64
from datetime import datetime
import email.parser
import io
import json
import logging
import math
import mimetypes
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel
from starlette.datastructures import Headers, QueryParams

from agent.cua import ComputerUseAgent
from agent.downloader import (
    download_file_from_url,
    install_winget_package,
    needs_download_confirmation,
    search_winget_packages,
)
from agent.launcher import discover_installed_apps, open_anything_on_device
from agent.safety import SafetyGate, requires_confirmation
from agent.web_search import web_search_and_fact_check
from audio.manager import VoiceManager, is_app_quit_command, is_camera_vision_query, is_stop_command
from audio.tts import split_tts_sentences
from audio.voice_pack import get_voice_pack_status
from config import SettingsManager, get_app_version, get_data_dir, get_outputs_dir, get_repo_root
from logging_hub import EventHub
from powershell import open_powershell_visible, run_powershell_capture
from resource_governor import ResourceGovernor, configure_single_thread_env
from router.llm_router import (
    LLMReply,
    LLMRouter,
    build_system_prompt,
    detect_dominant_input_language,
    enforce_honest_execution_claims,
    enforce_soony_identity,
    extract_exec_goal_tag,
    strip_leaked_ai_instructions,
)

_log = logging.getLogger("soony.main")

MAX_HTTP_BODY_BYTES = 24 * 1024 * 1024
MAX_ATTACHMENT_B64_BYTES = 15 * 1024 * 1024
_ALLOWED_ORIGIN_RE = re.compile(
    r"^(?:https?://(?:127\.0\.0\.1|localhost)(?::\d+)?|file:///?|app://[a-z0-9._-]+)$",
    re.IGNORECASE,
)
from router.llm_router import ensure_ollama_running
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
from workspace.outputs_gen import (
    count_docx_estimated_pages,
    count_pdf_pages,
    estimate_document_pages,
    extract_attachment_text,
    generate_artifact_file,
)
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
configure_single_thread_env()
hub = EventHub(log_dir=settings_mgr.data_dir / "logs")
resource_governor = ResourceGovernor(max_cpu_percent=1.0, max_ram_mb=900.0)
hub.bind_governor(resource_governor)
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
    except Exception as exc:
        _log.debug("Connected accounts summary skipped: %s", exc)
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
    except Exception as exc:
        _log.debug("Learned context reflections load skipped: %s", exc)

    try:
        if hasattr(db, "list_learned_skills"):
            for item in (db.list_learned_skills(limit=4) or []):
                name = item.get("name") or item.get("skill_id") or ""
                desc = item.get("description") or item.get("summary") or ""
                _add(f"[مهارة مكتسبة: {name}] {desc}".strip() if (name or desc) else "")
    except Exception as exc:
        _log.debug("Learned skills load skipped: %s", exc)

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
    except Exception as exc:
        _log.debug("Learned memories load skipped: %s", exc)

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
    except Exception as exc:
        _log.debug("Dynamic skill summary skipped: %s", exc)

    try:
        if hasattr(db, "list_installed_apps"):
            apps = db.list_installed_apps(limit=12) or []
            app_names = [str(a.get("name") or "").strip() for a in apps if a.get("name")]
            if app_names:
                _add(f"[برامج مثبتة] {', '.join(app_names[:10])}")
    except Exception as exc:
        _log.debug("Installed apps summary skipped: %s", exc)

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
    except Exception as exc:
        _log.debug("Self directives summary skipped: %s", exc)
        return ""


router.bind_self_directives_provider(_format_self_directives_summary)


_MEDIA_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
_MEDIA_VIDEO_EXTS = {".mp4", ".webm"}
_MEDIA_DOC_EXTS = {".docx", ".pdf", ".xlsx"}
_DOCUMENT_SCAN_EXTS = {".docx", ".pdf", ".md", ".txt"}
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
voice_mgr._on_user_activity = lambda: resource_governor.enter_active_burst(15.0)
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
    except Exception as exc:
        _log.debug("cua_agent.cancel during quit skipped: %s", exc)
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
            hub.close()
        except Exception as exc:
            _log.warning("Shutdown cleanup warning: %s", exc)
        _cleanup_runtime_file_if_owned()
        _perform_process_exit()

    threading.Thread(target=_delayed, daemon=True, name="soony-app-quit").start()


voice_mgr._on_app_quit = lambda reason: schedule_full_app_quit(reason, delay_sec=1.4)


async def _health_publisher() -> None:
    while True:
        await asyncio.sleep(10.0)
        if not hub._clients:
            continue
        hub.broadcast("health", hub.get_health())


async def _resource_guard_loop() -> None:
    """Periodically re-engages 1% idle CPU cap after burst TTL and enforces strict RAM budget every 20s."""
    tick = 0
    while True:
        try:
            await asyncio.sleep(10.0)
            tick += 1
            resource_governor.engage_idle_cpu_cap(force=False)
            if tick % 2 == 0:
                stt = getattr(voice_mgr, "stt", None)
                tts = getattr(voice_mgr, "tts", None)
                resource_governor.enforce_ram_budget(
                    electron_rss_mb=hub._electron_rss_mb,
                    db=db,
                    stt=stt,
                    tts=tts,
                )
                unload_fn = getattr(stt, "unload_idle_models", None)
                if callable(unload_fn):
                    try:
                        unload_fn(idle_sec=60.0)
                    except TypeError:
                        unload_fn(60.0)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            _log.debug("Resource guard loop tick skipped: %s", exc)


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
    except Exception as exc:
        _log.debug("Gemini TLS warmup skipped: %s", exc)
    try:
        if cfg.groq_api_key.strip():
            await router._get_http_client().get(
                "https://api.groq.com/openai/v1/models",
                headers={"Authorization": f"Bearer {cfg.groq_api_key.strip()}"},
                timeout=3.0,
            )
    except Exception as exc:
        _log.debug("Groq TLS warmup skipped: %s", exc)


async def _background_app_catalog_warmup() -> None:
    """Runs initial PC app catalog indexing asynchronously after startup so /health stays <2s."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    await asyncio.sleep(0.35)
    try:
        existing_count = 0
        conn = getattr(db, "_conn", None)
        lock = getattr(db, "_lock", None)
        if conn is not None:
            def _count_indexed_apps() -> int:
                if lock is not None:
                    with lock:
                        row = conn.execute("SELECT COUNT(*) FROM installed_apps").fetchone()
                else:
                    row = conn.execute("SELECT COUNT(*) FROM installed_apps").fetchone()
                return int(row[0] if row else 0)

            existing_count = await asyncio.to_thread(_count_indexed_apps)
        if existing_count >= 30:
            hub.log("system", "apps", f"تخطي إعادة فهرسة البرامج عند الإقلاع ({existing_count} تطبيق مفهرس مسبقاً)")
            return
        apps = await asyncio.to_thread(_scan_app_catalog_sync, False)
        hub.log("system", "apps", f"فهرسة البرامج المثبتة في الخلفية: {len(apps)} تطبيق")
    except Exception as exc:
        hub.log("warn", "apps", f"تعذر فهرسة البرامج في الخلفية: {exc}")


SOONY_APP_VERSION = get_app_version()


def _load_or_create_api_token(data_dir: Path) -> str:
    """Loads SOONY_API_TOKEN from env or persists a secure >=32-char token in data_dir/.api_token."""
    env_tok = (os.environ.get("SOONY_API_TOKEN") or "").strip()
    if env_tok:
        return env_tok
    token_path = Path(data_dir) / ".api_token"
    try:
        if token_path.is_file():
            existing = token_path.read_text(encoding="utf-8").strip()
            if len(existing) >= 32:
                return existing
    except Exception as exc:
        _log.warning("Could not read existing .api_token at %s: %s", token_path, exc)
    generated = secrets.token_hex(24)
    try:
        token_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = token_path.with_suffix(".tmp")
        tmp_path.write_text(generated, encoding="utf-8")
        try:
            os.chmod(tmp_path, 0o600)
        except Exception as exc:
            _log.debug("chmod .api_token.tmp skipped: %s", exc)
        os.replace(tmp_path, token_path)
        try:
            os.chmod(token_path, 0o600)
        except Exception as exc:
            _log.debug("chmod .api_token skipped: %s", exc)
    except Exception as exc:
        _log.warning("Failed persisting .api_token to %s: %s", token_path, exc)
    return generated


def _cleanup_runtime_file_if_owned() -> None:
    rt_path = settings_mgr.data_dir / ".runtime.json"
    try:
        if not rt_path.is_file():
            return
        data = json.loads(rt_path.read_text(encoding="utf-8"))
        if int((data or {}).get("pid") or -1) == os.getpid():
            rt_path.unlink(missing_ok=True)
    except Exception as exc:
        _log.debug("Runtime metadata cleanup skipped: %s", exc)


def _is_allowed_origin(origin: str) -> bool:
    return bool(_ALLOWED_ORIGIN_RE.match((origin or "").strip()))


def _extract_auth_token(headers: Headers, query_params: QueryParams) -> str:
    tok = (headers.get("x-soony-token") or "").strip()
    if tok:
        return tok
    auth = (headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (query_params.get("token") or "").strip()


def _export_license_codes_to_file(codes: list[dict[str, Any]] | None = None) -> Path | None:
    try:
        for stale_name in ("license_codes_50.txt", "license_codes_150.txt"):
            try:
                (settings_mgr.data_dir / stale_name).unlink(missing_ok=True)
            except Exception as exc:
                _log.debug("Could not remove stale %s: %s", stale_name, exc)

        raw_items = codes if codes is not None else (db.list_license_codes(include_codes=True) if hasattr(db, "list_license_codes") else [])
        items: list[dict[str, Any]] = []
        for row in raw_items or []:
            if not isinstance(row, dict):
                continue
            code_val = str(row.get("code") or "").strip()
            tier_val = str(row.get("tier") or "").strip().lower()
            if not code_val or tier_val == "admin" or code_val.upper() == "ADMIN":
                continue
            if hasattr(db, "is_admin_license_code"):
                try:
                    if db.is_admin_license_code(code_val):
                        continue
                except Exception:
                    pass
            items.append(row)
        if not items:
            return None

        settings_mgr.data_dir.mkdir(parents=True, exist_ok=True)
        out_file = settings_mgr.data_dir / "license_codes_100.txt"
        lines = [
            f"# Soony Activation Codes (Total={len(items)}, 1 IP per code)",
            "# Generated locally outside Git — keep private for authorized distribution.",
            "",
        ]
        for idx, row in enumerate(items, start=1):
            code_val = str(row.get("code") or "").strip()
            st = str(row.get("status") or "unused").strip()
            bip = str(row.get("bound_ip") or "").strip()
            tier = str(row.get("tier") or "").strip()
            tier_tag = f" ({tier})" if tier else ""
            suffix = f" [{st}{f' @ {bip}' if bip else ''}]"
            lines.append(f"{idx:03d}. {code_val}{tier_tag}{suffix}")
        out_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return out_file
    except Exception as exc:
        _log.warning("Failed exporting license codes file: %s", exc)
        return None


def _seed_startup_data_sync() -> None:
    try:
        if hasattr(db, "ensure_license_codes_seeded"):
            db.ensure_license_codes_seeded(100)
            _export_license_codes_to_file()
    except Exception as exc:
        _log.warning("License seeding startup warning: %s", exc)
    try:
        if hasattr(db, "seed_religious_memories_once"):
            db.seed_religious_memories_once()
    except Exception as exc:
        _log.warning("Religious memory seed warning: %s", exc)


async def _background_seed_startup() -> None:
    await asyncio.sleep(0.05)
    try:
        await asyncio.to_thread(_seed_startup_data_sync)
    except Exception as exc:
        _log.warning("Background seed startup failed: %s", exc)


def _is_app_locked_now() -> bool:
    if hasattr(db, "is_app_locked"):
        try:
            return bool(db.is_app_locked())
        except Exception as exc:
            _log.debug("db.is_app_locked check failed: %s", exc)
    if hasattr(db, "get_license_status"):
        try:
            st = db.get_license_status(current_version=SOONY_APP_VERSION) or {}
            return bool(st.get("app_locked"))
        except TypeError:
            try:
                st = db.get_license_status() or {}
                return bool(st.get("app_locked"))
            except Exception as exc:
                _log.debug("db.get_license_status fallback check failed: %s", exc)
        except Exception as exc:
            _log.debug("db.get_license_status check failed: %s", exc)
    return False


def _raise_if_app_locked() -> None:
    if _is_app_locked_now():
        attempts = 3
        if hasattr(db, "get_license_status"):
            try:
                st = db.get_license_status(current_version=SOONY_APP_VERSION) or {}
                attempts = max(3, int(st.get("mismatch_attempts") or 3))
            except Exception:
                attempts = 3
        raise HTTPException(
            status_code=403,
            detail={
                "error": "app_locked",
                "app_locked": True,
                "locked": True,
                "attempt": attempts,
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
        except Exception as exc:
            _log.debug("get_local_primary_ip failed: %s", exc)
    return "127.0.0.1"


_INLINE_ADMIN_CLEAR_COMMANDS = frozenset(
    {
        "/clear-admin",
        "clear-admin",
        "امسح كود الادمن",
        "امسح كودي",
        "مسح كود الادمن",
        "clear admin code",
    }
)


def _normalize_inline_admin_clear_text(raw: str) -> str:
    txt = (raw or "").strip().lower()
    txt = txt.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    return " ".join(txt.split())


def _record_user_order_activity() -> bool:
    if hasattr(db, "touch_admin_order_activity"):
        try:
            return bool(db.touch_admin_order_activity())
        except Exception as exc:
            _log.debug("touch_admin_order_activity skipped: %s", exc)
    return False


def _clear_admin_session_and_broadcast(
    raw_request: Request | None = None,
    *,
    client_ip: str = "",
    reason: str = "manual",
) -> dict[str, Any]:
    if hasattr(db, "clear_admin_session"):
        try:
            db.clear_admin_session(reason=reason)
        except TypeError:
            db.clear_admin_session(reason)
    ip = (client_ip or "").strip() or _resolve_client_ip(raw_request)
    if hasattr(db, "get_license_status"):
        try:
            st = db.get_license_status(current_version=SOONY_APP_VERSION, client_ip=ip)
        except TypeError:
            st = db.get_license_status()
    else:
        st = {"activated": False, "needs_activation": True, "admin_active": False}
    out = dict(st or {})
    out.setdefault("ok", True)
    hub.broadcast("license_updated", out)
    if reason == "manual":
        hub.log("system", "license", "تم مسح كود الأدمن من هذا الجهاز يدوياً ✓")
    return out


def _maybe_handle_inline_admin_command(text: str, client_ip: str = "") -> dict[str, Any] | None:
    raw = (text or "").strip()
    if not raw:
        return None

    candidates: list[str] = [raw]
    m_slash = re.match(r"^/admin\s+(.+)$", raw, flags=re.IGNORECASE)
    if m_slash:
        cand_s = m_slash.group(1).strip()
        if cand_s:
            candidates.append(cand_s)
    m_colon = re.match(r"^admin:\s*(.+)$", raw, flags=re.IGNORECASE)
    if m_colon:
        cand_c = m_colon.group(1).strip()
        if cand_c:
            candidates.append(cand_c)

    if hasattr(db, "is_admin_license_code"):
        for cand in candidates:
            try:
                is_admin = bool(db.is_admin_license_code(cand))
            except Exception:
                is_admin = False
            if is_admin:
                ip = (client_ip or "").strip() or _resolve_client_ip(None)
                res = (
                    db.activate_license_code(cand, client_ip=ip, current_version=SOONY_APP_VERSION)
                    if hasattr(db, "activate_license_code")
                    else {"ok": True, "activated": True, "admin_active": True}
                )
                hub.broadcast("license_updated", res)
                hub.log("system", "license", "تم تفعيل وضع الأدمن المؤقت على هذا الجهاز (صالح لمدة ساعة بدون أوامر) ✓")
                reply_txt = "تم تفعيل وضع الأدمن المؤقت على هذا الجهاز بنجاح (صالح لمدة ساعة من آخر أمر، ويمكنك مسحه في أي وقت)."
                return {
                    "ok": bool(res.get("ok", True)) if isinstance(res, dict) else True,
                    "action": "activate",
                    "admin_active": True,
                    "provider": "soony-system",
                    "model_used": "admin-session",
                    "text": reply_txt,
                    "message": reply_txt,
                    "license": res,
                }

    if _normalize_inline_admin_clear_text(raw) in _INLINE_ADMIN_CLEAR_COMMANDS:
        st = _clear_admin_session_and_broadcast(None, client_ip=client_ip, reason="manual")
        reply_txt = "تم مسح كود الأدمن من هذا الجهاز يدوياً ✓"
        return {
            "ok": True,
            "action": "clear",
            "admin_active": False,
            "provider": "soony-system",
            "model_used": "admin-session",
            "text": reply_txt,
            "message": reply_txt,
            "license": st,
        }

    return None


async def _admin_idle_reaper() -> None:
    while True:
        await asyncio.sleep(20.0)
        try:
            if hasattr(db, "enforce_admin_idle_expiry") and db.enforce_admin_idle_expiry():
                if hasattr(db, "get_license_status"):
                    try:
                        st = db.get_license_status(current_version=SOONY_APP_VERSION)
                    except TypeError:
                        st = db.get_license_status()
                else:
                    st = {"activated": False, "needs_activation": True, "admin_active": False, "admin_expired_reason": "idle_1h"}
                hub.broadcast("license_updated", st)
                hub.broadcast(
                    "toast",
                    {
                        "kind": "warn",
                        "text": "انتهت ساعة خمول الأدمن وتم مسح الكود تلقائياً",
                    },
                )
                hub.log("warn", "license", "انتهت ساعة خمول الأدمن وتم مسح الكود تلقائياً")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _log.debug("Admin idle reaper check skipped: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    loop = asyncio.get_running_loop()
    hub.bind_loop(loop)
    if not os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("SOONY_DISABLE_CPU_CAP") != "1":
        resource_governor.start_adaptive_governor(startup_burst_sec=12.0)
    hub.log("system", "startup", "بدأ تشغيل محرك Soony الخلفي بنجاح (الإصدار الكامل)")
    voice_mgr.start(loop)
    scheduler.start()
    health_task = asyncio.create_task(_health_publisher())
    guard_task = asyncio.create_task(_resource_guard_loop())
    warm_task = asyncio.create_task(_warm_router_clients())
    app_scan_task = asyncio.create_task(_background_app_catalog_warmup())
    seed_task = asyncio.create_task(_background_seed_startup())
    reaper_task = asyncio.create_task(_admin_idle_reaper())
    try:
        yield
    finally:
        reaper_task.cancel()
        try:
            await reaper_task
        except (asyncio.CancelledError, Exception):
            pass
        guard_task.cancel()
        try:
            await guard_task
        except (asyncio.CancelledError, Exception):
            pass
        seed_task.cancel()
        app_scan_task.cancel()
        warm_task.cancel()
        health_task.cancel()
        scheduler.stop()
        cua_agent.cancel()
        voice_mgr.stop()
        resource_governor.close()
        db.close()
        hub.close()
        _cleanup_runtime_file_if_owned()


class _PayloadTooLargeError(Exception):
    pass


class _SoonySecurityMiddleware:
    """Pure ASGI auth, strict local-origin guard, and 24 MB body size cap (preserves StreamingResponse)."""

    def __init__(self, asgi_app: Any) -> None:
        self.asgi_app = asgi_app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.asgi_app(scope, receive, send)
            return

        method = str(scope.get("method") or "GET").upper()
        path = str(scope.get("path") or "")
        if method == "OPTIONS" or (path == "/health" and method in {"GET", "HEAD"}):
            await self.asgi_app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        origin = (headers.get("origin") or "").strip()
        if origin and not _is_allowed_origin(origin):
            resp = JSONResponse(
                status_code=403,
                content={"detail": "مصدر الطلب (Origin) غير مصرح به."},
            )
            await resp(scope, receive, send)
            return

        expected = str(getattr(app.state, "api_token", "") or "")
        provided = _extract_auth_token(headers, QueryParams(scope.get("query_string", b"")))
        if not expected or not provided or not secrets.compare_digest(provided, expected):
            resp = JSONResponse(
                status_code=401,
                content={"detail": "مطلوب رمز مصادقة صالح (X-Soony-Token)."},
            )
            await resp(scope, receive, send)
            return

        if path not in {"/health", "/telemetry/electron"} and not path.startswith("/telemetry/"):
            resource_governor.enter_active_burst(10.0)

        cl_raw = (headers.get("content-length") or "").strip()
        if cl_raw:
            try:
                if int(cl_raw) > MAX_HTTP_BODY_BYTES:
                    resp = JSONResponse(
                        status_code=413,
                        content={"detail": "حجم الطلب يتجاوز الحد الأقصى المسموح به (24 ميجابايت)."},
                    )
                    await resp(scope, receive, send)
                    return
            except ValueError:
                pass

        total_bytes = 0
        response_started = False

        async def _guarded_receive() -> dict[str, Any]:
            nonlocal total_bytes
            msg = await receive()
            if msg.get("type") == "http.request":
                total_bytes += len(msg.get("body") or b"")
                if total_bytes > MAX_HTTP_BODY_BYTES:
                    raise _PayloadTooLargeError()
            return msg

        async def _tracked_send(msg: dict[str, Any]) -> None:
            nonlocal response_started
            if msg.get("type") == "http.response.start":
                response_started = True
            await send(msg)

        try:
            await self.asgi_app(scope, _guarded_receive, _tracked_send)
        except _PayloadTooLargeError:
            if not response_started:
                resp = JSONResponse(
                    status_code=413,
                    content={"detail": "حجم الطلب يتجاوز الحد الأقصى المسموح به (24 ميجابايت)."},
                )
                await resp(scope, receive, send)
            return


app = FastAPI(title="Soony Backend", version=SOONY_APP_VERSION, lifespan=lifespan)
app.state.api_token = _load_or_create_api_token(settings_mgr.data_dir)
app.add_middleware(_SoonySecurityMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["file://", "app://-"],
    allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$",
    allow_credentials=True,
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
    stream_id: str | None = None
    attachment_name: str | None = None
    attachment_base64: str | None = None


class SpeakRequest(BaseModel):
    text: str


class TelemetryRequest(BaseModel):
    electron_rss_mb: float
    electron_pids: list[int] = []


@app.get("/health")
async def get_health() -> dict[str, Any]:
    cfg = settings_mgr.current
    return {
        **hub.get_health(),
        "version": SOONY_APP_VERSION,
        "wake_model_ready": voice_mgr.wake.is_ready,
        "wake_model_downloaded": voice_mgr.wake.is_downloaded,
        "custom_wake_ready": voice_mgr.custom_wake.is_ready,
        "custom_wake_count": voice_mgr.custom_wake.template_count,
        "silero_vad_ready": voice_mgr.vad.is_ready,
        "whisper_model_ready": voice_mgr.stt.is_whisper_ready(getattr(cfg, "offline_stt_model", "base")),
        "piper_voice_ready": voice_mgr.tts.is_piper_voice_ready(getattr(cfg, "piper_voice_id", "arabic-female")),
        "gemini_voice_pack_ready": bool(get_voice_pack_status().get("ready")),
        "gemini_voice_pack_count": int(get_voice_pack_status().get("count") or 0),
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
    elec_mb = max(0.0, float(body.electron_rss_mb or 0.0))
    hub.set_electron_rss(elec_mb)
    resource_governor._last_electron_rss_mb = elec_mb
    ram_state = resource_governor.status(electron_rss_mb=elec_mb)
    total_ram_mb = float(ram_state.get("total_ram_mb") or 0.0)
    return {
        **hub.get_health(),
        "app_quitting": _app_quit_requested,
        "trim_memory": bool(total_ram_mb >= 760.0),
        "total_ram_mb": total_ram_mb,
    }


@app.post("/app/quit")
async def quit_entire_app(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    reason = str((payload or {}).get("reason") or "طلب المستخدم إغلاق سوني بالكامل")
    schedule_full_app_quit(reason, delay_sec=0.8)
    return {"ok": True, "quitting": True, "message": "تم بدء إغلاق تطبيق سوني بالكامل."}


_TTS_OFFSET_PATTERNS = {
    "%": re.compile(r"^\s*([+-]?)(\d+)\s*%?\s*$"),
    "Hz": re.compile(r"^\s*([+-]?)(\d+)\s*(?:hz)?\s*$", re.IGNORECASE),
}

_FEMALE_GEMINI_VOICES = frozenset({
    "Leda",
    "Achernar",
    "Sulafat",
    "Vindemiatrix",
    "Despina",
    "Laomedeia",
    "Autonoe",
    "Callirrhoe",
    "Zephyr",
    "Aoede",
})

_MALE_GEMINI_VOICES = frozenset({
    "Achird",
    "Puck",
    "Zubenelgenubi",
    "Enceladus",
    "Umbriel",
    "Fenrir",
    "Charon",
    "Orus",
    "Pulcherrima",
})

_VOICE_GENDER_DEFAULTS: dict[str, dict[str, Any]] = {
    "female": {
        "valid_gemini": _FEMALE_GEMINI_VOICES,
        "gemini": "Leda",
        "edge": "ar-EG-SalmaNeural",
        "opposite_edge_marker": "Shakir",
        "piper": "arabic-female",
        "opposite_piper": frozenset({"", "arabic-kareem", "arabic-male"}),
    },
    "male": {
        "valid_gemini": _MALE_GEMINI_VOICES,
        "gemini": "Achird",
        "edge": "ar-EG-ShakirNeural",
        "opposite_edge_marker": "Salma",
        "piper": "arabic-kareem",
        "opposite_piper": frozenset({"", "arabic-female"}),
    },
}


def _pair_voice_gender_defaults(target: dict[str, Any], current: Any) -> None:
    """Pairs matching default Gemini/Edge/Piper voices when voice_gender is set or toggled."""
    if "voice_gender" not in target:
        return
    gender = str(target.get("voice_gender") or "").strip().lower()
    spec = _VOICE_GENDER_DEFAULTS.get(gender)
    if not spec:
        return
    cur_gemini = str(target.get("gemini_tts_voice") or getattr(current, "gemini_tts_voice", "") or "").strip()
    if cur_gemini not in spec["valid_gemini"]:
        target["gemini_tts_voice"] = spec["gemini"]
    if "tts_voice" not in target:
        cur_edge = str(getattr(current, "tts_voice", "") or "").strip()
        if not cur_edge or spec["opposite_edge_marker"] in cur_edge:
            target["tts_voice"] = spec["edge"]
    if "piper_voice_id" not in target:
        cur_piper = str(getattr(current, "piper_voice_id", "") or "").strip()
        if cur_piper in spec["opposite_piper"]:
            target["piper_voice_id"] = spec["piper"]


def _normalize_tts_offset(val: Any, unit: str) -> str | None:
    """Normalizes a signed Edge/TTS rate ('%') or pitch ('Hz') setting value."""
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        n = int(round(val))
        return f"{'+' if n >= 0 else ''}{n}{unit}"
    if isinstance(val, str):
        m = _TTS_OFFSET_PATTERNS[unit].match(val)
        if m:
            num = int(m.group(2))
            if num == 0:
                return f"+0{unit}"
            sign = m.group(1) or "+"
            return f"{sign}{num}{unit}"
    return None


def _clamp_speech_pause_grace_sec(val: Any) -> float | None:
    """Validates and clamps speech_pause_grace_sec into [0.5, 4.5] seconds."""
    if isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    return round(max(0.5, min(4.5, num)), 2)


@app.get("/settings")
async def get_settings() -> dict[str, Any]:
    return settings_mgr.masked_public_view()


@app.patch("/settings")
async def patch_settings(patch: dict[str, Any], raw_request: Request) -> dict[str, Any]:
    confirm_hdr = (raw_request.headers.get("x-soony-confirm") or "").strip().lower()
    user_confirmed_autonomous = patch.get("_user_confirmed_autonomous") is True
    if str(patch.get("agent_confirm_mode") or "").strip() == "full_autonomous":
        if confirm_hdr != "user-ui" and not user_confirmed_autonomous:
            hub.log("warn", "security", "تم حظر تفعيل الوضع التلقائي الكامل بدون تأكيد من واجهة المستخدم")
            raise HTTPException(
                status_code=403,
                detail="تفعيل الوضع التلقائي الكامل (full_autonomous) يتطلب تأكيداً صريحاً من واجهة المستخدم.",
            )

    cleaned: dict[str, Any] = {}
    for k, v in patch.items():
        if k == "_user_confirmed_autonomous":
            continue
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
        if k in {"tts_rate", "tts_pitch"}:
            norm = _normalize_tts_offset(v, "%" if k == "tts_rate" else "Hz")
            if norm is None:
                continue
            v = norm
        if k == "speech_pause_grace_sec":
            clamped = _clamp_speech_pause_grace_sec(v)
            if clamped is None:
                continue
            v = clamped
        cleaned[k] = v
    _pair_voice_gender_defaults(cleaned, settings_mgr.current)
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


class _ActiveChatStream:
    def __init__(self, stream_id: str, session_id: str) -> None:
        self.stream_id = stream_id
        self.session_id = session_id
        self.cancel_event = asyncio.Event()
        self.task: asyncio.Task[Any] | None = None


_active_chat_streams: dict[str, _ActiveChatStream] = {}


def _validate_attachment_b64_size(attachment_base64: str | None) -> str | None:
    if not attachment_base64:
        return None
    raw_b64 = attachment_base64.strip()
    if raw_b64.lower().startswith("data:") and "," in raw_b64[:96]:
        raw_b64 = raw_b64.split(",", 1)[1].strip()
    if len(raw_b64) > MAX_ATTACHMENT_B64_BYTES:
        raise HTTPException(
            status_code=413,
            detail="حجم المرفق يتجاوز الحد الأقصى المسموح به (15 ميجابايت).",
        )
    return raw_b64


def _build_stop_chat_response(req: ChatRequest, session_id: str, cfg: Any) -> dict[str, Any]:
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


_CHAT_AUTO_WEB_SEARCH_RE = re.compile(
    r"(?:"
    r"ابحث\s*(?:لي|لى|عن|في\s*(?:النت|الإنترنت|الانترنت|جوجل|الويب))|"
    r"ابحثي\s*(?:لي|لى|عن|في\s*(?:النت|الإنترنت|الانترنت|جوجل|الويب))|"
    r"دور(?:ي)?\s*(?:لي|لى)?\s*(?:في|على)\s*(?:النت|الإنترنت|الانترنت|جوجل|الويب)|"
    r"تحقق\s+من\s+صحة|هل\s+ده\s+صح|هل\s+هذا\s+صحيح|حقيقي\s+ولا\s+(?:إشاعة|اشاعة|كذب)|"
    r"\b(?:search\s+(?:online|the\s+web|internet|google)\s+(?:for|about)?|"
    r"web\s+search\s+(?:for|about)?|look\s+up\s+online|"
    r"fact[\s-]?check|verify\s+(?:online|this\s+claim|whether)|"
    r"cherche(?:r)?\s+en\s+ligne|recherche\s+sur\s+(?:le\s+web|internet|google)|"
    r"buscar?\s+en\s+(?:internet|la\s+web|google)|suche\s+im\s+(?:internet|web)|"
    r"поиск\s+в\s+интернете|найди\s+в\s+интернете|オンラインで検索|ネットで検索|在网上搜索|搜索一下)\b"
    r")",
    re.IGNORECASE,
)

_CHAT_FACT_CHECK_RE = re.compile(
    r"(?:تحقق\s+من\s+صحة|هل\s+ده\s+صح|هل\s+هذا\s+صحيح|حقيقي|\bfact[\s-]?check\b|\bverify\b)",
    re.IGNORECASE,
)


def _should_auto_web_search_in_chat(prompt: str) -> tuple[bool, bool]:
    """Detects explicit online search or fact-check requests in any language."""
    p = (prompt or "").strip()
    if not p or len(p) > 420:
        return False, False
    if not _CHAT_AUTO_WEB_SEARCH_RE.search(p):
        return False, False
    return True, bool(_CHAT_FACT_CHECK_RE.search(p))


def _format_web_search_chat_reply(ws_res: dict[str, Any], prompt: str) -> str:
    answer = str(ws_res.get("answer") or "").strip()
    sources = ws_res.get("sources") or []
    if not answer:
        return ""
    if sources and "http" not in answer:
        prompt_lang = detect_dominant_input_language(prompt)
        src_header = "المصادر:" if prompt_lang == "ar" else "Sources:"
        lines = [
            f"- [{str(s.get('title') or s.get('url') or 'Source').strip()[:90]}]({str(s.get('url') or '').strip()})"
            for s in sources[:4]
            if isinstance(s, dict) and str(s.get("url") or "").strip().startswith(("http://", "https://"))
        ]
        if lines:
            answer = f"{answer}\n\n{src_header}\n" + "\n".join(lines)
    return answer


async def _prepare_chat_context(req: ChatRequest, session_id: str, cfg: Any, validated_b64: str | None) -> dict[str, Any]:
    def _load_history() -> list[dict[str, Any]]:
        return [] if cfg.incognito else db.get_messages(session_id, limit=24)

    def _load_memories() -> list[dict[str, Any]]:
        if cfg.incognito:
            return []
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
        return (core_mems[:8] + working_mems[:4])[:12]

    def _load_religious_ctx() -> dict[str, Any]:
        return _lookup_religion(req.prompt, max_items=2 if req.speak_reply else 4)

    async def _capture_screen_fast() -> tuple[Any, str]:
        if req.disable_screen:
            return None, ""
        low_p = req.prompt.lower()
        explicit_screen_q = req.force_screen or any(
            k in low_p
            for k in (
                "الشاشة",
                "الشاشه",
                "شايف",
                "قدامي",
                "screen",
                "screenshot",
                "on my screen",
                "what do you see",
                "écran",
                "pantalla",
                "bildschirm",
                "экран",
            )
        )
        try:
            privacy = await asyncio.wait_for(
                asyncio.to_thread(check_screen_privacy, cfg, force_screen=explicit_screen_q),
                timeout=0.35,
            )
        except Exception:
            return None, ""
        if privacy.allowed:
            try:
                snap = await asyncio.wait_for(
                    asyncio.to_thread(
                        capture_active_screen,
                        active_process=privacy.active_process,
                        window_title=privacy.window_title,
                    ),
                    timeout=0.45,
                )
                return snap, ""
            except asyncio.TimeoutError:
                _log.debug("Screen capture timed out after 0.45s; continuing without screen snapshot")
                return None, ""
            except Exception:
                return None, ""
        if "حماية الخصوصية" in privacy.reason:
            hub.log("warn", "privacy", privacy.reason)
            return None, privacy.reason
        return None, ""

    history, memories, screen_res, religious_ref = await asyncio.gather(
        asyncio.to_thread(_load_history),
        asyncio.to_thread(_load_memories),
        _capture_screen_fast(),
        asyncio.to_thread(_load_religious_ctx),
    )
    snapshot, privacy_note = screen_res

    effective_prompt = req.prompt
    extra_img_bytes: bytes | None = None
    extra_img_mime = "image/png"
    if validated_b64 and req.attachment_name:
        try:
            raw = base64.b64decode(validated_b64)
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
        if not validated_b64
        else None
    )
    if direct_hit is None and not validated_b64:
        wants_web, is_fc = _should_auto_web_search_in_chat(req.prompt)
        if wants_web:
            try:
                ws_t0 = time.perf_counter()
                ws_res = await web_search_and_fact_check(
                    query=req.prompt,
                    settings=cfg,
                    router=router,
                    hub=hub,
                    fact_check=is_fc,
                )
                formatted_ws = _format_web_search_chat_reply(ws_res or {}, req.prompt)
                if formatted_ws:
                    ws_lat = round((time.perf_counter() - ws_t0) * 1000.0, 1)
                    direct_hit = (
                        formatted_ws,
                        str((ws_res or {}).get("provider") or "web-search"),
                        "web-search",
                        "balanced",
                        ws_lat,
                    )
            except Exception as exc:
                _log.debug("Chat auto web search fallback to LLM: %s", exc)

    return {
        "history": history,
        "memories": memories,
        "snapshot": snapshot,
        "privacy_note": privacy_note,
        "effective_prompt": effective_prompt,
        "extra_img_bytes": extra_img_bytes,
        "extra_img_mime": extra_img_mime,
        "direct_hit": direct_hit,
        "religious_ref": religious_ref if isinstance(religious_ref, dict) else {},
    }


def _clean_chat_reply_text(req: ChatRequest, session_id: str, cfg: Any, reply: LLMReply) -> tuple[str, str]:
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

    display_text = re.sub(r"\[sfx:[a-z0-9_-]+\]", " ", spoken_raw or "", flags=re.I)
    display_text = " ".join(display_text.split()) if "[sfx:" in (spoken_raw or "").lower() else spoken_raw
    display_text = strip_leaked_ai_instructions(display_text or "", strip_exec_tags=True)
    return display_text, spoken_raw


def _remaining_after_early_tts(full_clean: str, spoken_parts: list[str]) -> tuple[bool, str]:
    rem = (full_clean or "").strip()
    for part in spoken_parts:
        words = " ".join((part or "").split()).strip().split()
        if not words:
            continue
        pat = r"\s+".join(re.escape(w) for w in words)
        m = re.match(r"^\s*" + pat + r"\s*", rem)
        if not m:
            return False, ""
        rem = rem[m.end() :]
    return True, rem.strip()


def _finalize_chat_reply(
    req: ChatRequest,
    session_id: str,
    cfg: Any,
    reply: LLMReply,
    snapshot: Any,
    privacy_note: str,
    *,
    cleaned_pair: tuple[str, str] | None = None,
    early_handled: bool = False,
) -> dict[str, Any]:
    display_text, spoken_raw = cleaned_pair or _clean_chat_reply_text(req, session_id, cfg, reply)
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
    if (
        not early_handled
        and req.speak_reply
        and not is_stop_command(req.prompt)
        and reply.model_used != "stopped"
        and speak_clean.strip()
    ):
        hub.set_phase("speaking", display_text[:70])
        asyncio.create_task(_speak_and_reset(speak_clean))

    return {
        "session_id": session_id,
        "message": ai_msg,
        "privacy_note": privacy_note,
        "attachments": attachments,
        "output_files": output_files,
    }


def _chunk_text_for_stream(text: str, chunk_size: int = 24) -> list[str]:
    if not text:
        return []
    parts: list[str] = []
    idx = 0
    while idx < len(text):
        end = min(len(text), idx + chunk_size)
        if end < len(text):
            sp = text.rfind(" ", idx, end + 1)
            if sp > idx:
                end = sp + 1
        parts.append(text[idx:end])
        idx = end
    return parts


@app.post("/chat")
async def post_chat(req: ChatRequest, raw_request: Request) -> Any:
    admin_cmd = _maybe_handle_inline_admin_command(req.prompt, client_ip=_resolve_client_ip(raw_request))
    if admin_cmd is not None:
        sid = (req.session_id or "").strip() or "incognito-session"
        ai_msg = {
            "id": f"admin-{int(time.time() * 1000)}",
            "session_id": sid,
            "role": "assistant",
            "content": admin_cmd["text"],
            "provider": admin_cmd["provider"],
            "model_used": admin_cmd["model_used"],
            "speed_tier": "fast",
            "latency_ms": 1.0,
            "has_screen": False,
        }
        hub.broadcast("chat_message", ai_msg)
        hub.set_phase("standby")
        payload_out = {
            "session_id": sid,
            "message": ai_msg,
            "privacy_note": "",
            "attachments": [],
            "output_files": [],
            "admin_command": True,
            "license_updated": True,
            "action": admin_cmd["action"],
            "license": admin_cmd["license"],
        }
        accept_hdr = (raw_request.headers.get("accept") or "").lower()
        if req.stream or "text/event-stream" in accept_hdr:
            display_text = ai_msg["content"]

            async def _admin_sse_gen():
                yield f"data: {json.dumps({'type': 'delta', 'text': display_text}, ensure_ascii=False)}\n\n"
                yield f"data: {json.dumps({'type': 'done', **payload_out}, ensure_ascii=False)}\n\n"

            return StreamingResponse(_admin_sse_gen(), media_type="text/event-stream")
        return payload_out

    _raise_if_app_locked()
    _record_user_order_activity()
    validated_b64 = _validate_attachment_b64_size(req.attachment_base64)
    cfg = settings_mgr.current
    session_id = req.session_id
    if not session_id and not cfg.incognito:
        session_id = db.create_session(title=req.prompt[:42] or "محادثة جديدة")["id"]
    session_id = session_id or "incognito-session"

    if is_stop_command(req.prompt):
        return _build_stop_chat_response(req, session_id, cfg)

    ctx = await _prepare_chat_context(req, session_id, cfg, validated_b64)
    try:
        if ctx["direct_hit"] is not None:
            d_text, d_prov, d_model, d_tier, d_lat = ctx["direct_hit"]
            reply = LLMReply(
                text=d_text,
                provider=d_prov,
                model_used=d_model,
                speed_tier=d_tier,
                latency_ms=d_lat,
            )
        else:
            reply = await router.generate(
                prompt=ctx["effective_prompt"],
                settings=cfg,
                history=ctx["history"],
                screen=ctx["snapshot"],
                is_voice=req.speak_reply,
                speed_override=req.speed_override,
                memories=ctx["memories"],
                extra_image_bytes=ctx["extra_img_bytes"],
                extra_image_mime=ctx["extra_img_mime"],
            )
    finally:
        if not req.speak_reply and not voice_mgr._is_agent_busy():
            hub.set_phase("standby")

    payload_out = _finalize_chat_reply(req, session_id, cfg, reply, ctx["snapshot"], ctx["privacy_note"])
    accept_hdr = (raw_request.headers.get("accept") or "").lower()
    if req.stream or "text/event-stream" in accept_hdr:
        display_text = payload_out["message"]["content"]

        async def _sse_gen():
            yield f"data: {json.dumps({'type': 'delta', 'text': display_text}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'type': 'done', **payload_out}, ensure_ascii=False)}\n\n"

        return StreamingResponse(_sse_gen(), media_type="text/event-stream")
    return payload_out


@app.post("/chat/stream")
async def post_chat_stream(req: ChatRequest, raw_request: Request) -> StreamingResponse:
    admin_cmd = _maybe_handle_inline_admin_command(req.prompt, client_ip=_resolve_client_ip(raw_request))
    if admin_cmd is not None:
        sid = (req.session_id or "").strip() or "incognito-session"
        stream_id = (req.stream_id or "").strip() or str(uuid.uuid4())
        ai_msg = {
            "id": f"admin-{int(time.time() * 1000)}",
            "session_id": sid,
            "role": "assistant",
            "content": admin_cmd["text"],
            "provider": admin_cmd["provider"],
            "model_used": admin_cmd["model_used"],
            "speed_tier": "fast",
            "latency_ms": 1.0,
            "has_screen": False,
        }
        payload_out = {
            "session_id": sid,
            "message": ai_msg,
            "privacy_note": "",
            "attachments": [],
            "output_files": [],
            "admin_command": True,
            "license_updated": True,
            "action": admin_cmd["action"],
            "license": admin_cmd["license"],
        }

        async def _admin_stream_gen():
            yield f"data: {json.dumps({'type': 'meta', 'stream_id': stream_id, 'session_id': sid}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'type': 'delta', 'text': ai_msg['content']}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'stream_id': stream_id, **payload_out}, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            _admin_stream_gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "X-Stream-Id": stream_id,
            },
        )

    _raise_if_app_locked()
    _record_user_order_activity()
    validated_b64 = _validate_attachment_b64_size(req.attachment_base64)
    cfg = settings_mgr.current
    session_id = req.session_id
    if not session_id and not cfg.incognito:
        session_id = db.create_session(title=req.prompt[:42] or "محادثة جديدة")["id"]
    session_id = session_id or "incognito-session"

    stream_id = (req.stream_id or "").strip() or str(uuid.uuid4())
    stream_ctx = _ActiveChatStream(stream_id=stream_id, session_id=session_id)
    _active_chat_streams[stream_id] = stream_ctx

    async def _sse_event_generator():
        try:
            yield f"data: {json.dumps({'type': 'meta', 'stream_id': stream_id, 'session_id': session_id}, ensure_ascii=False)}\n\n"
            if is_stop_command(req.prompt):
                stop_out = _build_stop_chat_response(req, session_id, cfg)
                stop_text = stop_out["message"]["content"]
                yield f"data: {json.dumps({'type': 'delta', 'text': stop_text}, ensure_ascii=False)}\n\n"
                yield f"data: {json.dumps({'type': 'done', **stop_out}, ensure_ascii=False)}\n\n"
                return

            ctx = await _prepare_chat_context(req, session_id, cfg, validated_b64)
            if stream_ctx.cancel_event.is_set() or await raw_request.is_disconnected():
                yield f"data: {json.dumps({'type': 'cancelled', 'stream_id': stream_id, 'session_id': session_id}, ensure_ascii=False)}\n\n"
                return

            reply: LLMReply | None = None
            streamed_live_chunks = False
            early_tts_queue: asyncio.Queue[str | None] | None = None
            early_tts_task: asyncio.Task[None] | None = None
            early_tts_closed = False
            early_spoken_parts: list[str] = []
            early_buf = ""
            early_stopped = False

            def _enqueue_early_tts(sentence_text: str) -> None:
                nonlocal early_tts_queue, early_tts_task
                cand = strip_leaked_ai_instructions(sentence_text or "", strip_exec_tags=True).strip()
                if not cand:
                    return
                if early_tts_queue is None:
                    early_tts_queue = asyncio.Queue()
                    hub.set_phase("speaking", cand[:70])
                    early_tts_task = asyncio.create_task(_speak_queue_and_reset(early_tts_queue))
                early_tts_queue.put_nowait(cand)
                early_spoken_parts.append(cand)

            if ctx["direct_hit"] is not None:
                d_text, d_prov, d_model, d_tier, d_lat = ctx["direct_hit"]
                reply = LLMReply(
                    text=d_text,
                    provider=d_prov,
                    model_used=d_model,
                    speed_tier=d_tier,
                    latency_ms=d_lat,
                )
            else:
                # If router.generate isn't monkeypatched and Gemini key exists, stream real Gemini tokens live
                router_unpatched = getattr(router.generate, "__func__", None) is LLMRouter.generate
                if router_unpatched and cfg.gemini_api_key.strip():
                    try:
                        from google.genai import types as _genai_types
                        from router.complexity import classify_complexity
                        from router.llm_router import UNRESPONSIVE_GEMINI_MODELS, _thinking_config_for

                        dec = classify_complexity(
                            prompt=ctx["effective_prompt"],
                            has_image=ctx["snapshot"] is not None or ctx["extra_img_bytes"] is not None,
                            mode_override=req.speed_override or cfg.speed_mode,
                            history_len=len(ctx["history"]),
                        )
                        sys_prompt = build_system_prompt(
                            cfg,
                            is_voice=req.speak_reply,
                            has_screen=ctx["snapshot"] is not None,
                            memories=ctx["memories"],
                            agent_status=router._get_agent_status_text(),
                            accounts_summary=router._get_accounts_summary_text(),
                            user_prompt=ctx["effective_prompt"],
                            history=ctx["history"],
                            learned_context="" if cfg.incognito else router._get_learned_context_text(),
                            self_directives="" if cfg.incognito else router._get_self_directives_text(),
                        )
                        client = router._get_gemini_client(cfg.gemini_api_key.strip())
                        contents: list[Any] = []
                        for h in ctx["history"][-20:]:
                            role = "user" if h.get("role") == "user" else "model"
                            contents.append(_genai_types.Content(role=role, parts=[_genai_types.Part.from_text(text=h.get("content", ""))]))
                        u_parts: list[Any] = [_genai_types.Part.from_text(text=ctx["effective_prompt"])]
                        if ctx["extra_img_bytes"] is not None:
                            u_parts.append(_genai_types.Part.from_bytes(data=ctx["extra_img_bytes"], mime_type=ctx["extra_img_mime"]))
                        if ctx["snapshot"] is not None:
                            u_parts.append(_genai_types.Part.from_bytes(data=ctx["snapshot"].jpeg_bytes, mime_type="image/jpeg"))
                        contents.append(_genai_types.Content(role="user", parts=u_parts))

                        raw_model = (
                            cfg.gemini_deep_model if dec.tier == "deep" else (cfg.gemini_balanced_model if dec.tier == "balanced" else cfg.gemini_fast_model)
                        ) or "gemini-3.1-flash-lite"
                        if raw_model in UNRESPONSIVE_GEMINI_MODELS or router._model_cooldowns.get(raw_model, 0.0) > time.monotonic():
                            model_name = "gemini-3-flash-preview" if dec.tier == "deep" else "gemini-3.1-flash-lite"
                        else:
                            model_name = raw_model
                        cfg_kwargs: dict[str, Any] = {"system_instruction": sys_prompt, "temperature": 0.7}
                        tcfg = _thinking_config_for(model_name, dec.tier)
                        if tcfg is not None:
                            cfg_kwargs["thinking_config"] = tcfg
                        started_t = time.perf_counter()
                        collected: list[str] = []
                        gem_stream = await asyncio.wait_for(
                            client.aio.models.generate_content_stream(
                                model=model_name,
                                contents=contents,
                                config=_genai_types.GenerateContentConfig(**cfg_kwargs),
                            ),
                            timeout=2.8 if (req.speak_reply and dec.tier == "fast") else 5.5,
                        )
                        async for ch in gem_stream:
                            if stream_ctx.cancel_event.is_set() or await raw_request.is_disconnected():
                                if early_tts_task is not None:
                                    voice_mgr.tts.stop_speaking()
                                yield f"data: {json.dumps({'type': 'cancelled', 'stream_id': stream_id, 'session_id': session_id, 'partial_text': ''.join(collected)}, ensure_ascii=False)}\n\n"
                                return
                            piece = getattr(ch, "text", None) or ""
                            if piece:
                                streamed_live_chunks = True
                                collected.append(piece)
                                if req.speak_reply and not early_stopped and not is_stop_command(req.prompt):
                                    early_buf += piece
                                    if "<" in early_buf:
                                        pre_lt = early_buf.split("<", 1)[0]
                                        if pre_lt.strip() and (
                                            re.search(r"[.!?\u061f\n]\s*$", pre_lt)
                                            or (early_tts_queue is not None and len(pre_lt.strip()) >= 10)
                                        ):
                                            _enqueue_early_tts(pre_lt)
                                        early_buf = ""
                                        early_stopped = True
                                    else:
                                        while len(early_buf.strip()) >= 22:
                                            m_b = re.search(r"[.!?\u061f\n]", early_buf[18:])
                                            if not m_b:
                                                break
                                            cut = 18 + m_b.end()
                                            _enqueue_early_tts(early_buf[:cut])
                                            early_buf = early_buf[cut:]
                                yield f"data: {json.dumps({'type': 'delta', 'text': piece}, ensure_ascii=False)}\n\n"
                        if collected:
                            full_txt = enforce_soony_identity("".join(collected), prompt=req.prompt)
                            lat_ms = round((time.perf_counter() - started_t) * 1000.0, 1)
                            hub.record_ai_metrics("gemini", lat_ms)
                            reply = LLMReply(
                                text=full_txt,
                                provider="gemini",
                                model_used=model_name,
                                speed_tier=dec.tier,
                                latency_ms=lat_ms,
                            )
                    except asyncio.CancelledError:
                        yield f"data: {json.dumps({'type': 'cancelled', 'stream_id': stream_id, 'session_id': session_id}, ensure_ascii=False)}\n\n"
                        return
                    except Exception as exc:
                        if streamed_live_chunks:
                            _log.warning("Gemini stream aborted after partial output: %s", exc)
                            yield f"data: {json.dumps({'type': 'error', 'error': str(exc)}, ensure_ascii=False)}\n\n"
                            return
                        _log.debug("Gemini live stream fallback to router.generate: %s", exc)

                if reply is None:
                    gen_task = asyncio.create_task(
                        router.generate(
                            prompt=ctx["effective_prompt"],
                            settings=cfg,
                            history=ctx["history"],
                            screen=ctx["snapshot"],
                            is_voice=req.speak_reply,
                            speed_override=req.speed_override,
                            memories=ctx["memories"],
                            extra_image_bytes=ctx["extra_img_bytes"],
                            extra_image_mime=ctx["extra_img_mime"],
                        )
                    )
                    stream_ctx.task = gen_task
                    cancel_wait = asyncio.create_task(stream_ctx.cancel_event.wait())
                    try:
                        done, _ = await asyncio.wait(
                            {gen_task, cancel_wait},
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        if cancel_wait in done or stream_ctx.cancel_event.is_set():
                            gen_task.cancel()
                            try:
                                await gen_task
                            except (asyncio.CancelledError, Exception):
                                pass
                            yield f"data: {json.dumps({'type': 'cancelled', 'stream_id': stream_id, 'session_id': session_id}, ensure_ascii=False)}\n\n"
                            return
                        reply = gen_task.result()
                    finally:
                        if not cancel_wait.done():
                            cancel_wait.cancel()
                            try:
                                await cancel_wait
                            except (asyncio.CancelledError, Exception):
                                pass

            if reply is None:
                yield f"data: {json.dumps({'type': 'error', 'error': 'تعذر توليد الرد'}, ensure_ascii=False)}\n\n"
                return

            cleaned_pair = _clean_chat_reply_text(req, session_id, cfg, reply)
            display_text = cleaned_pair[0]
            speak_clean_final = strip_leaked_ai_instructions(cleaned_pair[1] or "", strip_exec_tags=True).strip()

            early_handled = False
            if early_tts_queue is not None:
                early_handled = True
                matched_prefix, rest_tts = _remaining_after_early_tts(speak_clean_final, early_spoken_parts)
                if (
                    matched_prefix
                    and rest_tts
                    and req.speak_reply
                    and not is_stop_command(req.prompt)
                    and reply.model_used != "stopped"
                ):
                    for tail_sent in (split_tts_sentences(rest_tts) or [rest_tts]):
                        if tail_sent.strip():
                            early_tts_queue.put_nowait(tail_sent.strip())
                early_tts_queue.put_nowait(None)
                early_tts_closed = True

            if not streamed_live_chunks:
                for delta_piece in _chunk_text_for_stream(display_text):
                    if stream_ctx.cancel_event.is_set() or await raw_request.is_disconnected():
                        if early_tts_task is not None:
                            voice_mgr.tts.stop_speaking()
                        yield f"data: {json.dumps({'type': 'cancelled', 'stream_id': stream_id, 'session_id': session_id}, ensure_ascii=False)}\n\n"
                        return
                    yield f"data: {json.dumps({'type': 'delta', 'text': delta_piece}, ensure_ascii=False)}\n\n"
                    await asyncio.sleep(0)

            payload_out = _finalize_chat_reply(
                req,
                session_id,
                cfg,
                reply,
                ctx["snapshot"],
                ctx["privacy_note"],
                cleaned_pair=cleaned_pair,
                early_handled=early_handled,
            )
            yield f"data: {json.dumps({'type': 'done', 'stream_id': stream_id, **payload_out}, ensure_ascii=False)}\n\n"
        except asyncio.CancelledError:
            yield f"data: {json.dumps({'type': 'cancelled', 'stream_id': stream_id, 'session_id': session_id}, ensure_ascii=False)}\n\n"
        except Exception as exc:
            _log.error("Chat stream error: %s", exc)
            yield f"data: {json.dumps({'type': 'error', 'error': str(exc)}, ensure_ascii=False)}\n\n"
        finally:
            _active_chat_streams.pop(stream_id, None)
            if early_tts_queue is not None and not early_tts_closed:
                early_tts_queue.put_nowait(None)
                early_tts_closed = True
            if (not req.speak_reply or (early_tts_task is None and not voice_mgr.tts.is_speaking)) and not voice_mgr._is_agent_busy():
                hub.set_phase("standby")

    return StreamingResponse(
        _sse_event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "X-Stream-Id": stream_id,
        },
    )


@app.post("/chat/cancel")
async def cancel_chat_stream(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = payload or {}
    target_stream_id = str(body.get("stream_id") or "").strip()
    target_session_id = str(body.get("session_id") or "").strip()
    cancelled_ids: list[str] = []
    for sid, ctx in list(_active_chat_streams.items()):
        if target_stream_id and sid != target_stream_id:
            continue
        if target_session_id and ctx.session_id != target_session_id:
            continue
        ctx.cancel_event.set()
        if ctx.task is not None and not ctx.task.done():
            ctx.task.cancel()
        cancelled_ids.append(sid)
    if cancelled_ids:
        hub.log("system", "chat", f"تم إيقاف البث النشط للدردشة ({len(cancelled_ids)})")
    hub.set_phase("standby")
    return {"ok": True, "cancelled": len(cancelled_ids), "stream_ids": cancelled_ids}


async def _speak_queue_and_reset(tts_q: "asyncio.Queue[str | None]") -> None:
    async def _iter_sentences():
        while True:
            item = await tts_q.get()
            if item is None:
                break
            yield item

    try:
        if hasattr(voice_mgr.tts, "speak_streaming_sentences"):
            await voice_mgr.tts.speak_streaming_sentences(_iter_sentences(), settings_mgr.current)
        else:
            async for sent in _iter_sentences():
                clean_tts = strip_leaked_ai_instructions(sent or "", strip_exec_tags=True)
                if clean_tts.strip():
                    await voice_mgr.tts.speak(clean_tts, settings_mgr.current)
    finally:
        if voice_mgr._is_agent_busy():
            hub.set_phase("thinking", "جاري تنفيذ طلبك قدامك...")
        elif not voice_mgr.tts.is_speaking:
            hub.set_phase("standby")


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
async def run_agent(payload: dict[str, Any], raw_request: Request) -> dict[str, Any]:
    goal = str(payload.get("goal", "")).strip()
    admin_cmd = _maybe_handle_inline_admin_command(goal, client_ip=_resolve_client_ip(raw_request))
    if admin_cmd is not None:
        return {
            "ok": True,
            "started": False,
            "admin_command": True,
            "license_updated": True,
            "action": admin_cmd["action"],
            "provider": admin_cmd["provider"],
            "model_used": admin_cmd["model_used"],
            "message": admin_cmd["text"],
            "license": admin_cmd["license"],
        }
    _raise_if_app_locked()
    if not goal:
        return {"ok": False, "message": "اكتب المهمة المطلوب تنفيذها أولاً"}
    _record_user_order_activity()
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
        if res.get("ok") and res.get("output_path"):
            hub.broadcast("workspace_updated", {"kind": "outputs", "path": str(res["output_path"])})
    finally:
        voice_mgr._agent_task_active = False
        voice_mgr._post_task_wake_cooldown = time.monotonic() + 1.5
        voice_mgr._drain_frames()
        if not cua_agent.is_running and hub.phase in {"thinking", "researching"}:
            hub.set_phase("standby")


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
    _record_user_order_activity()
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
    _record_user_order_activity()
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
    _record_user_order_activity()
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
        except Exception as exc:
            _log.debug("FTS search fallback to standard search: %s", exc)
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
    _raise_if_app_locked()
    _record_user_order_activity()
    skill_id = str(payload.get("skill_id") or "").strip()
    if skill_id == "app.install":
        skill_id = "apps.install_package"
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
    _record_user_order_activity()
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
    _record_user_order_activity()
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
    _record_user_order_activity()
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


def _document_scan_roots() -> list[Path]:
    roots = _allowed_outputs_roots()
    try:
        g_out = get_outputs_dir().resolve(strict=False)
        default_out = (get_data_dir() / "outputs").resolve(strict=False)
        if g_out != default_out and g_out not in roots:
            roots.append(g_out)
        elif (
            not os.environ.get("PYTEST_CURRENT_TEST")
            and settings_mgr.data_dir.resolve(strict=False) == get_data_dir().resolve(strict=False)
            and g_out not in roots
        ):
            roots.append(g_out)
    except Exception:
        pass
    return roots


def _estimate_doc_pages_and_title(p: Path, size_bytes: int) -> tuple[int, str]:
    ext = p.suffix.lower()
    fallback_pages = max(1, round(size_bytes / 2200)) if size_bytes > 0 else 1
    try:
        if ext in {".md", ".txt"}:
            with p.open("r", encoding="utf-8", errors="replace") as fh:
                text = fh.read(1_500_000)
            title = p.stem
            for ln in text.splitlines()[:25]:
                s = ln.strip()
                if s.startswith("# "):
                    cand = s[2:].strip()
                    if cand:
                        title = cand[:120]
                    break
            est = estimate_document_pages(text)
            return max(1, int(est.get("estimated_pages") or fallback_pages)), title
        if ext == ".pdf":
            pages = int(count_pdf_pages(p) or 0)
            return (pages if pages > 0 else fallback_pages), p.stem
        if ext == ".docx":
            pages = int(count_docx_estimated_pages(p) or 0)
            return (pages if pages > 0 else fallback_pages), p.stem
    except Exception:
        pass
    return fallback_pages, p.stem


def _list_output_documents_sync(ext_filter: str = "all", q: str = "", limit: int = 30) -> list[dict[str, Any]]:
    clean_ext = (ext_filter or "all").strip().lower().lstrip(".")
    clean_q = (q or "").strip().lower()
    max_items = max(1, min(200, int(limit or 30)))
    seen_paths: set[str] = set()
    candidates: list[tuple[float, Path, os.stat_result]] = []

    def _consider(p: Path) -> None:
        if p.name.startswith(("~$", ".")):
            return
        if p.suffix.lower() not in _DOCUMENT_SCAN_EXTS:
            return
        resolved = p.resolve(strict=False)
        key = str(resolved).lower()
        if key in seen_paths:
            return
        try:
            if not resolved.exists() or not resolved.is_file():
                return
            st = resolved.stat()
        except OSError:
            return
        seen_paths.add(key)
        candidates.append((float(st.st_mtime), resolved, st))

    for root in _document_scan_roots():
        if not root.exists() or not root.is_dir():
            continue
        try:
            for p in root.rglob("*"):
                if p.is_file():
                    _consider(p)
        except Exception:
            continue

    candidates.sort(key=lambda row: row[0], reverse=True)
    docs: list[dict[str, Any]] = []
    for mtime_val, resolved, st in candidates:
        ext_dot = resolved.suffix.lower()
        kind = ext_dot.lstrip(".")
        if clean_ext and clean_ext != "all" and kind != clean_ext:
            continue
        pages, title = _estimate_doc_pages_and_title(resolved, st.st_size)
        if clean_q and clean_q not in resolved.name.lower() and clean_q not in title.lower() and clean_q not in str(resolved).lower():
            continue
        size_kb = round(st.st_size / 1024.0, 1) if st.st_size > 0 else 0.0
        if st.st_size > 0 and size_kb == 0.0:
            size_kb = 0.1
        in_outputs = _resolve_output_media_path(str(resolved)) is not None
        docs.append(
            {
                "name": resolved.name,
                "stem": resolved.stem,
                "title": title,
                "path": str(resolved),
                "ext": ext_dot,
                "kind": kind,
                "size_kb": size_kb,
                "estimated_pages": pages,
                "mtime": mtime_val,
                "modified_at": datetime.fromtimestamp(mtime_val).isoformat(timespec="seconds"),
                "media_url": f"/media/file?path={quote(str(resolved))}" if in_outputs else "",
            }
        )
        if len(docs) >= max_items:
            break
    return docs


@app.get("/outputs/documents")
async def list_output_documents(ext: str = "all", q: str = "", limit: int = 30) -> dict[str, Any]:
    docs = await asyncio.to_thread(_list_output_documents_sync, ext, q, limit)
    return {"ok": True, "documents": docs, "total": len(docs)}


@app.post("/outputs/continue")
async def continue_output_document(payload: dict[str, Any]) -> dict[str, Any]:
    _raise_if_app_locked()
    _record_user_order_activity()
    raw_path = str(payload.get("path") or "").strip()
    instruction = str(payload.get("instruction") or payload.get("prompt") or "").strip()
    session_id = str(payload.get("session_id") or "").strip()
    try:
        extend_pages = max(1, min(250, int(payload.get("extend_pages") or 25)))
    except Exception:
        extend_pages = 25

    resolved_path: Path | None = None
    if raw_path:
        if ".." in Path(raw_path).parts:
            return {"ok": False, "started": False, "error": "مسار غير صالح"}
        cand = Path(raw_path).expanduser().resolve(strict=False)
        allowed: Path | None = _resolve_output_media_path(str(cand))
        if allowed is None:
            for root in _document_scan_roots():
                try:
                    cand.relative_to(root)
                    allowed = cand
                    break
                except ValueError:
                    continue
        if allowed is None:
            for adir in getattr(settings_mgr.current, "allowed_directories", []) or []:
                try:
                    cand.relative_to(Path(adir).expanduser().resolve(strict=False))
                    allowed = cand
                    break
                except ValueError:
                    continue
        if allowed is None or not allowed.exists() or not allowed.is_file():
            return {"ok": False, "started": False, "error": "الملف المطلوب غير موجود أو غير مصرح بالوصول إليه"}
        if allowed.suffix.lower() not in _DOCUMENT_SCAN_EXTS:
            return {"ok": False, "started": False, "error": "نوع الملف غير مدعوم للاستكمال حالياً"}
        resolved_path = allowed

    if cua_agent.is_running:
        return {
            "ok": False,
            "started": False,
            "message": "في مهمة وكيل شغالة حالياً، استنى تخلص أو ألغيها الأول.",
        }

    if resolved_path is not None:
        goal = f'كملي على الملف "{resolved_path}" وزودي عليه {extend_pages} صفحة جديدة بدون تكرار المحتوى السابق'
    else:
        goal = f"كملي على آخر بحث أو ملف وزودي عليه {extend_pages} صفحة جديدة بدون تكرار المحتوى السابق"
    if instruction:
        goal = f"{goal} — {instruction}"

    voice_mgr._agent_task_active = True
    hub.set_phase("researching", f"استكمال وتوسيع (+{extend_pages} صفحة)...")
    if session_id:
        asyncio.create_task(
            voice_mgr._run_agent_and_notify(goal, settings_mgr.current, session_id=session_id)
        )
    else:
        asyncio.create_task(_execute_and_report_agent(goal))

    return {
        "ok": True,
        "started": True,
        "goal": goal,
        "path": str(resolved_path) if resolved_path else "",
        "extend_pages": extend_pages,
        "message": f"بدأت استكمال وتوسيع الملف (+{extend_pages} صفحة) قدامك وهقولك أول ما يخلص.",
    }


@app.post("/outputs/open")
async def open_output_path(payload: dict[str, Any]) -> dict[str, Any]:
    target = payload.get("path", "")
    reveal = bool(payload.get("reveal", False))
    if not target or not os.path.exists(target):
        return {"ok": False, "error": "المسار غير موجود"}
    try:
        norm = os.path.normpath(target)
        if sys.platform == "win32":
            if reveal:
                subprocess.Popen(["explorer", "/select,", norm])
            else:
                os.startfile(norm)  # type: ignore[attr-defined]
        else:
            opener = "open" if sys.platform == "darwin" else "xdg-open"
            open_target = str(Path(norm).parent) if reveal else norm
            subprocess.Popen([opener, open_target])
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
    _record_user_order_activity()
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
    _record_user_order_activity()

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
    _record_user_order_activity()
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
        except Exception as exc:
            hub.log("warn", "media", f"تعذر حفظ سجل الفيديو في قاعدة البيانات: {exc}")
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


@app.post("/learning/pause")
async def pause_learning_session(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    trainer = _get_self_trainer_instance()
    if trainer is None:
        return {"ok": False, "paused": False, "message": "محرك التعلم الذاتي غير محمل حالياً."}
    reason = str((payload or {}).get("reason") or "manual").strip() or "manual"
    fn = getattr(trainer, "pause", None)
    if callable(fn):
        res = fn(reason=reason)
        if asyncio.iscoroutine(res):
            res = await res
        return res if isinstance(res, dict) else {"ok": True, "paused": True, "paused_reason": reason}
    return {"ok": False, "message": "pause unavailable"}


@app.post("/learning/resume")
async def resume_learning_session(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    trainer = _get_self_trainer_instance()
    if trainer is None:
        return {"ok": False, "paused": False, "message": "محرك التعلم الذاتي غير محمل حالياً."}
    body = payload or {}
    fn = getattr(trainer, "resume", None)
    if callable(fn):
        res = fn(
            start=bool(body.get("start", False)),
            reset_counters=bool(body.get("reset_counters", False)),
            max_daily_requests=body.get("max_daily_requests"),
            max_daily_tokens=body.get("max_daily_tokens"),
        )
        if asyncio.iscoroutine(res):
            res = await res
        return res if isinstance(res, dict) else {"ok": True, "paused": False}
    return {"ok": False, "message": "resume unavailable"}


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
    repo_dir = get_repo_root()
    return await asyncio.to_thread(_inspect_git_repo_sync, repo_dir)


@app.post("/git/sync")
async def run_git_sync(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = payload or {}
    repo_dir = get_repo_root()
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
            db.ensure_license_codes_seeded(100)
        except Exception as exc:
            _log.warning("License seeding skipped in status endpoint: %s", exc)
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
    raw_code = str(payload.get("code") or "").strip()
    ip = _resolve_client_ip(raw_request, str(payload.get("client_ip") or ""))
    if hasattr(db, "ensure_license_codes_seeded"):
        try:
            db.ensure_license_codes_seeded(100)
        except Exception as exc:
            _log.warning("License seeding skipped in activate endpoint: %s", exc)
    is_admin_input = bool(hasattr(db, "is_admin_license_code") and db.is_admin_license_code(raw_code))
    # Pull remote central license bindings first when online sync is configured (client codes only)
    mgr = None if is_admin_input else _get_cloud_sync_instance()
    if mgr is not None and hasattr(mgr, "sync_pending"):
        try:
            st = mgr.sync_pending()
            if asyncio.iscoroutine(st):
                await st
        except Exception as exc:
            _log.debug("Pre-activation cloud sync skipped: %s", exc)
    if not hasattr(db, "activate_license_code"):
        return {"ok": False, "activated": False, "message": "نظام الأكواد غير مفعّل في قاعدة البيانات."}
    res = db.activate_license_code(raw_code, client_ip=ip, current_version=SOONY_APP_VERSION)
    if isinstance(res, dict):
        if res.get("admin_active"):
            hub.log("system", "license", "تم تفعيل وضع الأدمن المؤقت على هذا الجهاز (صالح لمدة ساعة بدون أوامر) ✓")
        elif res.get("locked") or res.get("app_locked"):
            res.setdefault("locked", True)
            res.setdefault("app_locked", True)
            res.setdefault("whatsapp", "@mo7amed3dl")
        elif int(res.get("attempt") or 0) >= 2:
            res.setdefault("whatsapp", "@mo7amed3dl")
    _export_license_codes_to_file()
    if mgr is not None and hasattr(mgr, "sync_pending"):
        try:
            async def _bg_push():
                try:
                    out = mgr.sync_pending()
                    if asyncio.iscoroutine(out):
                        await out
                except Exception as exc:
                    _log.debug("Post-activation cloud sync skipped: %s", exc)

            asyncio.create_task(_bg_push())
        except Exception as exc:
            _log.debug("Could not schedule post-activation sync: %s", exc)
    hub.broadcast("license_updated", res)
    return res


@app.post("/license/admin/clear")
async def clear_admin_license_post(raw_request: Request) -> dict[str, Any]:
    return _clear_admin_session_and_broadcast(raw_request, reason="manual")


@app.delete("/license/admin")
async def clear_admin_license_delete(raw_request: Request) -> dict[str, Any]:
    return _clear_admin_session_and_broadcast(raw_request, reason="manual")


@app.get("/license/codes")
async def list_license_codes_endpoint(export: bool = True) -> dict[str, Any]:
    if hasattr(db, "ensure_license_codes_seeded"):
        try:
            db.ensure_license_codes_seeded(100)
        except Exception as exc:
            _log.warning("License seeding skipped in codes endpoint: %s", exc)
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
    _record_user_order_activity()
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
        except Exception as exc:
            _log.debug("Religious LLM enrichment skipped: %s", exc)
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
    _raise_if_app_locked()
    _record_user_order_activity()
    cfg = settings_mgr.current
    url = str(payload.get("url") or "").strip()
    package = str(payload.get("package") or payload.get("query") or payload.get("app") or "").strip()
    filename = str(payload.get("filename") or "").strip() or None
    visible = bool(payload.get("visible", False))
    pre_confirmed = bool(payload.get("confirm", False))

    if url:
        risky = needs_download_confirmation(url, filename)
        need_confirm, reason = requires_confirmation("download_file", {"target": url, "path": filename or ""}, cfg)
        if need_confirm and not pre_confirmed:
            approved = await safety_gate.request_confirmation(
                action_type="download_file",
                summary=f"تنزيل ملف {'تنفيذي ' if risky else ''}من الإنترنت إلى Downloads",
                detail=f"الرابط: {url}" + (f" ({reason})" if reason else ""),
            )
            if not approved:
                return {"ok": False, "text": "تم إلغاء التنزيل بناءً على رفضك."}
        return await download_file_from_url(url=url, filename=filename, hub=hub)

    if package:
        need_confirm, reason = requires_confirmation("install_app", {"target": package}, cfg)
        if need_confirm and not pre_confirmed:
            approved = await safety_gate.request_confirmation(
                action_type="install_app",
                summary=f"تنزيل وتثبيت برنامج عبر winget: {package}",
                detail=f"سيتم البحث وتثبيت الحزمة «{package}» على جهازك." + (f" ({reason})" if reason else ""),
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


def _arabic_spoken_user_name(raw_name: Any) -> str:
    """Normalizes ASCII/default user names into clean Arabic for smooth Egyptian TTS."""
    name = str(raw_name or "").strip()
    if not name:
        return "صديقي"
    low = name.lower()
    if re.search(r"\b(?:moham+[ae]d|muham+ad)\b", low):
        ar_only = re.sub(r"[A-Za-z0-9_.\-]+", " ", name).strip()
        return f"{ar_only} محمد".strip() if ar_only else "محمد"
    if re.search(r"[A-Za-z]", name):
        ar_only = re.sub(r"[A-Za-z0-9_.\-]+", " ", name).strip()
        return ar_only or "صديقي"
    return name


@app.post("/audio/test-voice")
async def test_soony_voice(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = settings_mgr.current
    body = payload or {}
    overrides: dict[str, Any] = {}
    for key in ("voice_style", "gemini_tts_voice", "voice_gender", "tts_engine", "tts_rate", "tts_pitch"):
        val = body.get(key)
        if key in {"tts_rate", "tts_pitch"}:
            norm = _normalize_tts_offset(val, "%" if key == "tts_rate" else "Hz")
            if norm is not None:
                overrides[key] = norm
        elif isinstance(val, str) and val.strip():
            overrides[key] = val.strip()
    _pair_voice_gender_defaults(overrides, cfg)
    if overrides:
        try:
            cfg = cfg.__class__(**{**cfg.model_dump(), **overrides})
        except Exception as exc:
            _log.debug("Falling back to per-field test-voice override %s: %s", overrides, exc)
            for k, v in overrides.items():
                try:
                    cfg = cfg.__class__(**{**cfg.model_dump(), k: v})
                except Exception as field_exc:
                    _log.debug("Ignoring invalid test-voice override %s=%r: %s", k, v, field_exc)
    spoken_name = _arabic_spoken_user_name(getattr(cfg, "user_name", ""))
    if getattr(cfg, "voice_gender", "female") == "male":
        default_sample = (
            f"أهلاً يا {spoken_name}، أنا سوني! جاهز معاك وبسمعك وبفهمك، قولي تحب نبدأ بإيه دلوقتي؟"
        )
    else:
        default_sample = (
            f"أهلاً يا {spoken_name}، أنا سوني! معاك وبسمعك وبفهمك، قولي تحب نبدأ بإيه دلوقتي؟"
        )
    raw_text = body.get("text")
    sample = (str(raw_text).strip() if raw_text is not None else "") or default_sample
    hub.set_phase("speaking", sample[:60])
    try:
        ok = await voice_mgr.tts.speak(sample, cfg)
    finally:
        hub.set_phase("idle", "")
    return {
        "ok": bool(ok),
        "voice": cfg.gemini_tts_voice,
        "style": getattr(cfg, "voice_style", "soft-lively"),
        "rate": getattr(cfg, "tts_rate", "+6%"),
        "pitch": getattr(cfg, "tts_pitch", "+2Hz"),
        "engine": getattr(cfg, "tts_engine", "auto"),
        "engine_used": getattr(voice_mgr.tts, "last_used_engine", "") if ok else "",
        "model_used": getattr(voice_mgr.tts, "last_used_model", "") if ok else "",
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


@app.get("/logs/export")
async def export_logs_endpoint(format: str = "text", level: str = "all", q: str = "") -> Response:
    fmt = (format or "text").strip().lower()
    if fmt == "zip":
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            files = hub.list_log_files() if hasattr(hub, "list_log_files") else []
            if files:
                for fp in files:
                    zf.write(fp, arcname=fp.name)
            else:
                txt = hub.export_logs_text(level=level, query=q) if hasattr(hub, "export_logs_text") else ""
                zf.writestr("soony.log", txt.encode("utf-8"))
        return Response(
            content=buf.getvalue(),
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="soony-logs.zip"'},
        )
    text = hub.export_logs_text(level=level, query=q) if hasattr(hub, "export_logs_text") else ""
    return Response(
        content=text.encode("utf-8"),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="soony-logs.log"'},
    )


@app.delete("/logs")
async def clear_logs() -> dict[str, bool]:
    hub.clear_logs()
    return {"ok": True}


# ── Full Database + Settings Backup Export & Restore ─────────────────────────
def _extract_backup_zip_bytes(raw_body: bytes, content_type: str) -> bytes:
    ct_low = (content_type or "").lower()
    if raw_body.startswith(b"PK\x03\x04"):
        return raw_body
    if "multipart/form-data" in ct_low:
        msg = email.parser.BytesParser().parsebytes(
            f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1", errors="ignore") + raw_body
        )
        for part in msg.walk():
            if part.get_content_maintype() == "multipart":
                continue
            cd = str(part.get("Content-Disposition") or "")
            payload = part.get_payload(decode=True)
            if payload and ('name="file"' in cd or part.get_filename() or payload.startswith(b"PK\x03\x04")):
                return payload
        raise HTTPException(status_code=400, detail="لم يتم العثور على ملف النسخة الاحتياطية في الطلب.")
    if "application/json" in ct_low or raw_body.lstrip().startswith(b"{"):
        try:
            obj = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"بيانات JSON غير صالحة: {exc}") from exc
        b64_val = str(
            (obj or {}).get("zip_base64")
            or (obj or {}).get("backup_base64")
            or (obj or {}).get("data_base64")
            or ""
        ).strip()
        if b64_val.lower().startswith("data:") and "," in b64_val[:96]:
            b64_val = b64_val.split(",", 1)[1].strip()
        if not b64_val:
            raise HTTPException(status_code=400, detail="حقل zip_base64 مطلوب للاستعادة.")
        try:
            return base64.b64decode(b64_val)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"ترميز base64 غير صالح: {exc}") from exc
    return raw_body


@app.get("/backup/export")
async def export_full_backup() -> Response:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    with tempfile.TemporaryDirectory(prefix="soony_backup_") as tmp_dir_s:
        tmp_db = Path(tmp_dir_s) / "soony.db"
        bk_res = db.backup_db(tmp_db)
        if not bk_res.get("ok") or not tmp_db.is_file():
            raise HTTPException(status_code=500, detail="تعذر إنشاء نسخة احتياطية من قاعدة البيانات.")
        db_bytes = tmp_db.read_bytes()

    settings_json = settings_mgr.current.model_dump_json(indent=2)
    manifest_json = json.dumps(
        {
            "version": SOONY_APP_VERSION,
            "exported_at": datetime.utcnow().isoformat() + "Z",
            "files": ["soony.db", "settings.json"],
        },
        ensure_ascii=False,
        indent=2,
    )
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("soony.db", db_bytes)
        zf.writestr("settings.json", settings_json.encode("utf-8"))
        zf.writestr("manifest.json", manifest_json.encode("utf-8"))
    hub.log("system", "backup", f"تم تصدير نسخة احتياطية كاملة ({len(db_bytes)} بايت)")
    return Response(
        content=zip_buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="soony_backup_{stamp}.zip"'},
    )


@app.post("/backup/import")
async def import_full_backup(raw_request: Request) -> dict[str, Any]:
    raw_body = await raw_request.body()
    if not raw_body:
        raise HTTPException(status_code=400, detail="لم يتم إرفاق ملف النسخة الاحتياطية.")
    zip_bytes = _extract_backup_zip_bytes(raw_body, raw_request.headers.get("content-type", ""))
    try:
        zf_ctx = zipfile.ZipFile(io.BytesIO(zip_bytes), "r")
    except zipfile.BadZipFile as exc:
        raise HTTPException(status_code=400, detail="ملف النسخة الاحتياطية غير صالح (ليس أرشيف ZIP صحيحاً).") from exc

    with zf_ctx as zf:
        db_member: zipfile.ZipInfo | None = None
        settings_member: zipfile.ZipInfo | None = None
        for info in zf.infolist():
            if info.is_dir():
                continue
            parts = Path(info.filename).parts
            if ".." in parts:
                raise HTTPException(status_code=400, detail="مسار غير آمن داخل أرشيف النسخة الاحتياطية.")
            if info.file_size > 128 * 1024 * 1024:
                raise HTTPException(status_code=400, detail="حجم الملف المفكوك يتجاوز الحد الآمن.")
            fname = Path(info.filename).name.lower()
            if fname == "soony.db" and db_member is None:
                db_member = info
            elif fname == "settings.json" and settings_member is None:
                settings_member = info

        if db_member is None:
            raise HTTPException(status_code=400, detail="الأرشيف لا يحتوي على قاعدة بيانات soony.db.")

        raw_db_bytes = zf.read(db_member)
        if not raw_db_bytes.startswith(b"SQLite format 3\x00"):
            raise HTTPException(status_code=400, detail="ملف soony.db ليس قاعدة بيانات SQLite صالحة.")

        restored_settings_dict: dict[str, Any] | None = None
        if settings_member is not None:
            try:
                parsed_cfg = json.loads(zf.read(settings_member).decode("utf-8-sig"))
                if isinstance(parsed_cfg, dict):
                    restored_settings_dict = parsed_cfg
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"ملف settings.json داخل النسخة تالف: {exc}") from exc

    with tempfile.TemporaryDirectory(prefix="soony_restore_") as tmp_dir_s:
        tmp_db = Path(tmp_dir_s) / "validated.db"
        tmp_db.write_bytes(raw_db_bytes)
        check_conn = sqlite3.connect(str(tmp_db))
        try:
            integrity_rows = check_conn.execute("PRAGMA integrity_check;").fetchall()
            if [str(r[0]) for r in integrity_rows] != ["ok"]:
                raise HTTPException(status_code=400, detail="فشل فحص سلامة قاعدة البيانات (PRAGMA integrity_check).")
            tables = {
                str(r[0])
                for r in check_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            if not {"sessions", "messages", "app_meta"}.issubset(tables):
                raise HTTPException(status_code=400, detail="قاعدة البيانات لا تحتوي على جداول سوني الأساسية.")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"تعذر التحقق من سلامة قاعدة البيانات: {exc}") from exc
        finally:
            check_conn.close()

        target_db_path = Path(db._db_path)
        target_db_path.parent.mkdir(parents=True, exist_ok=True)
        staged_path = target_db_path.with_suffix(".db.restore_tmp")
        shutil.copyfile(tmp_db, staged_path)

        with db._lock:
            try:
                db._conn.close()
            except Exception as exc:
                _log.debug("Closing DB prior to restore: %s", exc)
            if target_db_path.exists():
                try:
                    shutil.copy2(target_db_path, target_db_path.with_suffix(".db.pre_restore.bak"))
                except Exception as exc:
                    _log.warning("Pre-restore backup copy skipped: %s", exc)
            for suffix in ("-wal", "-shm"):
                side_file = Path(f"{target_db_path}{suffix}")
                try:
                    side_file.unlink(missing_ok=True)
                except Exception as exc:
                    _log.warning("Failed removing stale %s: %s", side_file.name, exc)
            os.replace(staged_path, target_db_path)
            db._conn = sqlite3.connect(str(target_db_path), check_same_thread=False)
            db._conn.row_factory = sqlite3.Row
            db._device_id = ""
            db._init_schema()

    restored_settings = False
    if restored_settings_dict is not None:
        safe_patch = {
            k: v
            for k, v in restored_settings_dict.items()
            if k in type(settings_mgr.current).model_fields
        }
        out_val = str(safe_patch.get("outputs_dir") or "").strip()
        if out_val and not Path(out_val).parent.exists():
            safe_patch["outputs_dir"] = str(get_outputs_dir())
        settings_mgr.update(safe_patch)
        restored_settings = True
        hub.broadcast("settings", settings_mgr.masked_public_view())

    hub.broadcast("workspace_updated", {"kind": "backup_restored"})
    hub.log("system", "backup", "تمت استعادة النسخة الاحتياطية لقاعدة البيانات والإعدادات بنجاح")
    return {
        "ok": True,
        "message": "تمت استعادة النسخة الاحتياطية بنجاح.",
        "restored_settings": restored_settings,
        "stats": db.get_db_stats(),
    }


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
    _record_user_order_activity()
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
    origin = (ws.headers.get("origin") or "").strip()
    if origin and not _is_allowed_origin(origin):
        await ws.close(code=4403)
        return
    expected = str(getattr(app.state, "api_token", "") or "")
    provided = _extract_auth_token(ws.headers, ws.query_params)
    if not expected or not provided or not secrets.compare_digest(provided, expected):
        await ws.close(code=4401)
        return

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
    except Exception as exc:
        _log.debug("WebSocket session ended: %s", exc)
    finally:
        hub.unsubscribe(q)
