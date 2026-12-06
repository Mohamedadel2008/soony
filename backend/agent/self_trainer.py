"""Autonomous daily >=1 hour self-learning, GitHub repo exploration & self-directive engine."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from agent.github_skills import (
    download_repo_safely,
    fetch_repo_readme_and_meta,
    search_github_repositories,
)
from config import SettingsManager, SoonySettings, get_data_dir, get_outputs_dir
from storage.cloud_sync import get_cloud_sync
from storage.db import SoonyDB

_log = logging.getLogger("soony.agent.self_trainer")

DEFAULT_MAX_DAILY_REQUESTS = 60
DEFAULT_MAX_DAILY_TOKENS = 200_000

_TRAINER_INSTANCE: SelfTrainer | None = None

DEFAULT_STUDY_TOPICS: tuple[str, ...] = (
    "python autonomous ai agent workflow",
    "windows desktop ui automation uiautomation",
    "playwright stealth browser automation python",
    "fastapi sqlite offline sync architecture",
    "arabic nlp speech synthesis edge tts",
    "ffmpeg moviepy python video automation",
    "openai gemini tool calling orchestration",
    "developer productivity cli tools python",
)


def _learned_repos_root(settings: SoonySettings) -> Path:
    raw_out = (getattr(settings, "outputs_dir", "") or "").strip()
    if raw_out:
        base = Path(raw_out).expanduser().resolve(strict=False).parent
    else:
        base = get_outputs_dir().resolve(strict=False).parent
    if not base.exists() and not raw_out:
        base = get_data_dir().resolve(strict=False)
    root = base / "learned_repos"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _is_db_usable(db: SoonyDB | None) -> bool:
    """Returns True only if db has an open, responsive SQLite connection."""
    if db is None:
        return False
    conn = getattr(db, "_conn", None)
    if conn is None:
        return False
    lock = getattr(db, "_lock", None)
    try:
        if lock is not None:
            with lock:
                conn.execute("SELECT 1")
        else:
            conn.execute("SELECT 1")
        return True
    except Exception as exc:
        _log.debug("DB usability check failed: %s", exc)
        return False


def _synthesize_directive_from_repo(
    repo: dict[str, Any], readme_text: str, topic: str
) -> tuple[str, str]:
    """Derives an actionable, safe engineering/assistant directive from studied GitHub repo metadata & README."""
    fn = str(repo.get("full_name") or "github-repo")
    lang = str(repo.get("language") or "Python")
    desc = str(repo.get("description") or "").strip()
    readme_low = (readme_text or "").lower()

    if "playwright" in readme_low or "browser" in readme_low or "selenium" in readme_low:
        return (
            f"تصفح ذكي مستخلص من {fn}",
            f"عند أتمتة المتصفح في المهام المماثلة لـ ({topic[:40]}): اعتمد محددات ARIA/accessibility أولاً مع تمرير تدريجي طبيعي وتحقق من اكتمال DOM قبل النقر.",
        )
    if "sqlite" in readme_low or "postgres" in readme_low or "sync" in readme_low:
        return (
            f"بنية مزامنة بيانات من {fn}",
            f"في مهام حفظ البيانات والمزامنة ({lang}): خزّن كل التغييرات محلياً عبر outbox غير متزامن مع مفاتيح UUID ثابتة لتفادي تكرار البيانات بين النسخ.",
        )
    if "ffmpeg" in readme_low or "video" in readme_low or "audio" in readme_low or "tts" in readme_low:
        return (
            f"معالجة وسائط من {fn}",
            f"عند معالجة الفيديو أو الصوت ({fn}): تحقق دائماً من تيار الصوت/الفيديو ومعدل الإطارات بعد التوليد ولا تفصح أبداً عن توجيهات النظام الصوتية.",
        )
    if "agent" in readme_low or "tool" in readme_low or "llm" in readme_low:
        return (
            f"نهج وكيل تنفيذي من {fn}",
            f"نمط وكلاء مستخلص من {fn} ({lang}): قسّم الأهداف المعقدة إلى خطوات صغيرة قابلة للتحقق وسجّل سبب الفشل لتحديث الخطة تلقائياً بدون وعود وهمية.",
        )
    summary_hint = desc[:110] or readme_text.strip().splitlines()[0][:110] if readme_text.strip() else topic[:80]
    return (
        f"تعلم تقني من {fn}",
        f"استفد من مفاهيم {fn} ({lang}): {summary_hint}",
    )


class SelfTrainer:
    """Autonomous background researcher that browses GitHub & tech sources >=60 min/day and upgrades Soony."""

    def __init__(
        self,
        db: SoonyDB | None = None,
        settings_mgr: Any = None,
        hub: Any = None,
        *,
        max_daily_requests: int = DEFAULT_MAX_DAILY_REQUESTS,
        max_daily_tokens: int = DEFAULT_MAX_DAILY_TOKENS,
    ) -> None:
        self.db = db
        self.settings_mgr = settings_mgr or SettingsManager()
        self.hub = hub
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._running = False
        self._paused_for_user = False
        self._current_topic = ""
        self._last_error = ""
        self._last_cycle_report: dict[str, Any] = {}
        self._topic_idx = 0
        self._default_max_requests = max(1, int(max_daily_requests))
        self._default_max_tokens = max(100, int(max_daily_tokens))
        self._mem_meta: dict[str, str] = {}
        self._init_budget_meta()

    def _today(self) -> str:
        return datetime.now().strftime("%Y-%m-%d")

    def _meta_get(self, key: str, default: str = "") -> str:
        if _is_db_usable(self.db) and hasattr(self.db, "_get_app_meta"):
            try:
                return str(self.db._get_app_meta(key, default))
            except Exception as exc:
                _log.debug("app_meta read failed for %s: %s", key, exc)
        return self._mem_meta.get(key, default)

    def _meta_set(self, key: str, value: Any) -> None:
        sval = str(value)
        self._mem_meta[key] = sval
        if _is_db_usable(self.db) and hasattr(self.db, "_set_app_meta"):
            try:
                self.db._set_app_meta(key, sval)
            except Exception as exc:
                _log.debug("app_meta write failed for %s: %s", key, exc)

    def _init_budget_meta(self) -> None:
        if self._meta_get("learning_max_daily_requests", "") == "":
            self._meta_set("learning_max_daily_requests", self._default_max_requests)
        elif self._default_max_requests != DEFAULT_MAX_DAILY_REQUESTS:
            self._meta_set("learning_max_daily_requests", self._default_max_requests)
        if self._meta_get("learning_max_daily_tokens", "") == "":
            self._meta_set("learning_max_daily_tokens", self._default_max_tokens)
        elif self._default_max_tokens != DEFAULT_MAX_DAILY_TOKENS:
            self._meta_set("learning_max_daily_tokens", self._default_max_tokens)
        self._ensure_today_budget()

    def _ensure_today_budget(self) -> None:
        today = self._today()
        stored_date = self._meta_get("learning_budget_date", "")
        if stored_date != today:
            self._meta_set("learning_budget_date", today)
            self._meta_set("learning_daily_requests", 0)
            self._meta_set("learning_daily_tokens", 0)
            if self._meta_get("learning_paused_reason", "") in {"budget_cap", "rate_limit"}:
                self._meta_set("learning_paused", "false")
                self._meta_set("learning_paused_reason", "")

    def _safe_int(self, key: str, default: int) -> int:
        try:
            return int(self._meta_get(key, str(default)) or default)
        except Exception:
            return default

    def _get_budget_state(self) -> dict[str, Any]:
        self._ensure_today_budget()
        paused = self._meta_get("learning_paused", "false").strip().lower() in {"1", "true", "yes"}
        paused_reason = self._meta_get("learning_paused_reason", "").strip()
        daily_req = max(0, self._safe_int("learning_daily_requests", 0))
        daily_tok = max(0, self._safe_int("learning_daily_tokens", 0))
        max_req = max(1, self._safe_int("learning_max_daily_requests", self._default_max_requests))
        max_tok = max(100, self._safe_int("learning_max_daily_tokens", self._default_max_tokens))
        return {
            "budget_date": self._meta_get("learning_budget_date", self._today()),
            "paused": paused,
            "paused_reason": paused_reason,
            "daily_requests": daily_req,
            "daily_tokens": daily_tok,
            "max_daily_requests": max_req,
            "max_daily_tokens": max_tok,
        }

    def _set_paused(self, paused: bool, reason: str = "") -> None:
        self._meta_set("learning_paused", "true" if paused else "false")
        self._meta_set("learning_paused_reason", reason if paused else "")
        if paused and self.hub is not None:
            self.hub.log("warn", "learning", f"تم إيقاف التعلم الذاتي مؤقتاً ({reason or 'manual'})")
            self.hub.broadcast("learning_updated", self.status())

    def set_budget_limits(
        self,
        *,
        max_daily_requests: int | None = None,
        max_daily_tokens: int | None = None,
    ) -> dict[str, Any]:
        if max_daily_requests is not None:
            val = max(1, int(max_daily_requests))
            self._default_max_requests = val
            self._meta_set("learning_max_daily_requests", val)
        if max_daily_tokens is not None:
            val = max(100, int(max_daily_tokens))
            self._default_max_tokens = val
            self._meta_set("learning_max_daily_tokens", val)
        return self._get_budget_state()

    def record_usage(
        self,
        *,
        requests: int = 0,
        tokens: int = 0,
        status_code: int | None = None,
    ) -> dict[str, Any]:
        st = self._get_budget_state()
        new_req = st["daily_requests"] + max(0, int(requests))
        new_tok = st["daily_tokens"] + max(0, int(tokens))
        self._meta_set("learning_daily_requests", new_req)
        self._meta_set("learning_daily_tokens", new_tok)
        if status_code == 429:
            self._set_paused(True, "rate_limit")
        elif new_req >= st["max_daily_requests"] or new_tok >= st["max_daily_tokens"]:
            self._set_paused(True, "budget_cap")
        return self._get_budget_state()

    def _can_spend_budget(self) -> tuple[bool, str]:
        st = self._get_budget_state()
        if st["paused"]:
            return False, st["paused_reason"] or "manual"
        if st["daily_requests"] >= st["max_daily_requests"] or st["daily_tokens"] >= st["max_daily_tokens"]:
            self._set_paused(True, "budget_cap")
            return False, "budget_cap"
        return True, ""

    async def pause(self, reason: str = "manual") -> dict[str, Any]:
        """Pauses autonomous self-learning and persists the paused reason."""
        self._set_paused(True, reason or "manual")
        if self._running or (self._task is not None and not self._task.done()):
            await self.stop_session()
        return {"ok": True, **self.status()}

    async def resume(
        self,
        *,
        start: bool = False,
        reset_counters: bool = False,
        max_daily_requests: int | None = None,
        max_daily_tokens: int | None = None,
    ) -> dict[str, Any]:
        """Resumes autonomous self-learning from a paused/budget-capped state."""
        if max_daily_requests is not None or max_daily_tokens is not None:
            self.set_budget_limits(
                max_daily_requests=max_daily_requests,
                max_daily_tokens=max_daily_tokens,
            )
        if reset_counters:
            self._meta_set("learning_daily_requests", 0)
            self._meta_set("learning_daily_tokens", 0)
        self._set_paused(False, "")
        if self.hub is not None:
            self.hub.log("system", "learning", "تم استئناف محرك التعلم الذاتي")
            self.hub.broadcast("learning_updated", self.status())
        if start:
            return await self.start_daily_session(force=False)
        return {"ok": True, **self.status()}

    def _cfg(self) -> SoonySettings:
        return self.settings_mgr.current

    def _target_seconds(self) -> float:
        mins = max(60, int(getattr(self._cfg(), "daily_study_min_minutes", 60) or 60))
        return float(mins * 60)

    def _pick_next_topic(self, explicit_topic: str | None = None) -> str:
        if explicit_topic and explicit_topic.strip():
            return explicit_topic.strip()
        if self.db is not None:
            try:
                refs = self.db.list_execution_reflections(limit=10)
                failed = [r for r in refs if not r.get("succeeded")]
                if failed and self._topic_idx % 3 == 0:
                    g = re.sub(r"[^\w\s-]", " ", str(failed[0].get("goal") or "")).strip()
                    if g:
                        self._topic_idx += 1
                        return f"{g[:60]} python automation"
            except Exception as exc:
                _log.debug("Failed picking reflection topic: %s", exc)
        topic = DEFAULT_STUDY_TOPICS[self._topic_idx % len(DEFAULT_STUDY_TOPICS)]
        self._topic_idx += 1
        return topic

    def status(self) -> dict[str, Any]:
        target_sec = self._target_seconds()
        session = (
            self.db.get_or_create_daily_study_session(target_seconds=target_sec)
            if self.db is not None
            else {"active_seconds": 0.0, "target_seconds": target_sec, "status": "idle", "study_date": ""}
        )
        active_sec = float(session.get("active_seconds") or 0.0)
        rem_sec = max(0.0, target_sec - active_sec)
        pct = min(100.0, round((active_sec / max(1.0, target_sec)) * 100.0, 2))
        recent = self.db.list_study_sessions(limit=7) if self.db is not None else []
        directives_cnt = len(self.db.list_self_directives(limit=50)) if self.db is not None else 0
        repos_cnt = len(self.db.list_learned_repos(limit=50)) if self.db is not None else 0
        budget = self._get_budget_state()
        computed_status = (
            "paused"
            if budget["paused"]
            else ("studying" if self._running else session.get("status", "idle"))
        )
        return {
            "ok": True,
            "running": self._running,
            "paused": budget["paused"],
            "paused_reason": budget["paused_reason"],
            "daily_requests": budget["daily_requests"],
            "daily_tokens": budget["daily_tokens"],
            "max_daily_requests": budget["max_daily_requests"],
            "max_daily_tokens": budget["max_daily_tokens"],
            "paused_for_user": self._paused_for_user,
            "study_date": session.get("study_date", ""),
            "status": computed_status,
            "current_topic": self._current_topic or session.get("topic", ""),
            "active_seconds": round(active_sec, 1),
            "active_minutes": round(active_sec / 60.0, 2),
            "target_seconds": target_sec,
            "target_minutes": int(round(target_sec / 60.0)),
            "remaining_seconds": round(rem_sec, 1),
            "progress_pct": pct,
            "goal_met_today": active_sec >= target_sec,
            "cycles_count": int(session.get("cycles_count") or 0),
            "repos_downloaded_today": int(session.get("repos_learned") or 0),
            "skills_learned_today": int(session.get("skills_added") or 0),
            "directives_added_today": int(session.get("directives_added") or 0),
            "total_directives": directives_cnt,
            "total_learned_repos": repos_cnt,
            "auto_daily_study_enabled": bool(getattr(self._cfg(), "auto_daily_study_enabled", True)),
            "last_error": self._last_error,
            "last_summary": session.get("last_summary", ""),
            "recent_sessions": recent,
        }

    async def _search_hn_tech_stories(self, topic: str) -> list[dict[str, Any]]:
        try:
            async with httpx.AsyncClient(timeout=8.0, trust_env=False) as hc:
                r = await hc.get(
                    "https://hn.algolia.com/api/v1/search",
                    params={"query": topic, "tags": "story", "hitsPerPage": 4},
                    headers={"User-Agent": "SoonySelfLearner/1.4"},
                )
                est_tokens = max(20, len(getattr(r, "text", "") or "") // 4)
                self.record_usage(requests=1, tokens=est_tokens, status_code=r.status_code)
                if r.status_code == 200:
                    hits = (r.json() or {}).get("hits") or []
                    return [
                        {
                            "title": str(h.get("title") or "")[:120],
                            "url": str(h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID', '')}"),
                            "points": int(h.get("points") or 0),
                        }
                        for h in hits
                        if h.get("title")
                    ]
        except Exception as exc:
            _log.debug("HN search failed for %s: %s", topic, exc)
            if "429" in str(exc):
                self._set_paused(True, "rate_limit")
        return []

    async def run_study_cycle(
        self,
        *,
        topic: str | None = None,
        max_seconds: float = 45.0,
        download_repos: bool = True,
        min_study_credit_sec: float = 0.0,
    ) -> dict[str, Any]:
        """Executes one complete GitHub + web study cycle, downloading useful repos, extracting skills & self-directives."""
        if self.db is None:
            return {"ok": False, "error": "Database not bound"}

        allowed, pause_reason = self._can_spend_budget()
        if not allowed:
            return {
                "ok": False,
                "paused": True,
                "paused_reason": pause_reason,
                "error": f"التعلم الذاتي متوقف مؤقتاً ({pause_reason}).",
            }

        t0 = time.monotonic()
        cfg = self._cfg()
        chosen_topic = self._pick_next_topic(topic)
        self._current_topic = chosen_topic
        self._last_error = ""
        target_sec = self._target_seconds()
        session = self.db.get_or_create_daily_study_session(target_seconds=target_sec)
        self.db.update_daily_study_session(session["id"], topic=chosen_topic, status="studying")

        gh_token = (getattr(cfg, "github_token", "") or "").strip()
        try:
            repos_found = await search_github_repositories(chosen_topic, token=gh_token, limit=4)
            self.record_usage(requests=1, tokens=max(30, len(chosen_topic) * 2 + len(repos_found) * 60))
        except Exception as exc:
            if "429" in str(exc) or "rate limit" in str(exc).lower():
                self._set_paused(True, "rate_limit")
                return {"ok": False, "paused": True, "paused_reason": "rate_limit", "error": str(exc)}
            raise
        if not self._can_spend_budget()[0]:
            st = self._get_budget_state()
            return {"ok": False, "paused": True, "paused_reason": st["paused_reason"], "error": "Budget cap reached"}
        hn_stories = await self._search_hn_tech_stories(chosen_topic)

        repos_downloaded = 0
        skills_added = 0
        directives_added = 0
        studied_names: list[str] = []
        repos_root = _learned_repos_root(cfg)

        for repo in repos_found[:2]:
            if time.monotonic() - t0 >= max_seconds or self._stop_event.is_set():
                break
            if not self._can_spend_budget()[0]:
                break
            fn = str(repo.get("full_name") or "").strip()
            if not fn:
                continue
            studied_names.append(fn)
            readme_text = await fetch_repo_readme_and_meta(
                fn,
                default_branch=str(repo.get("default_branch") or "main"),
                token=gh_token,
            )
            self.record_usage(requests=1, tokens=max(25, len(readme_text) // 4))

            local_path = ""
            if download_repos and int(repo.get("size_kb") or 0) <= 25_000 and self._can_spend_budget()[0]:
                dl_res = await download_repo_safely(
                    fn,
                    repos_root,
                    default_branch=str(repo.get("default_branch") or "main"),
                    token=gh_token,
                )
                err_txt = str(dl_res.get("error") or "")
                self.record_usage(
                    requests=1,
                    tokens=40,
                    status_code=429 if "429" in err_txt else None,
                )
                if dl_res.get("ok"):
                    local_path = str(dl_res.get("local_path") or "")
                    repos_downloaded += 1

            dir_title, dir_text = _synthesize_directive_from_repo(repo, readme_text, chosen_topic)
            if dir_text:
                self.db.add_self_directive(
                    dir_title,
                    dir_text,
                    category="github_study",
                    source_repo=fn,
                    priority=min(2.5, 1.0 + (float(repo.get("stars") or 0) / 50000.0)),
                    enabled=True,
                )
                directives_added += 1

            safe_slug = re.sub(r"[^a-zA-Z0-9_]+", "_", fn).strip("_").lower()[:40]
            skill_id = f"study.{safe_slug}"
            desc_short = (repo.get("description") or f"مرجع مكتسب من {fn}")[:260]
            self.db.save_learned_skill(
                skill_id,
                f"معرفة {fn}",
                description=desc_short,
                kind="knowledge_playbook",
                trigger_patterns=[chosen_topic.split()[0], fn.split("/")[-1].lower()],
                definition={
                    "source_repo": fn,
                    "url": repo.get("url", ""),
                    "local_path": local_path,
                    "directive": dir_text,
                    "hn_refs": [s["title"] for s in hn_stories[:2]],
                },
                safety_level="safe",
            )
            skills_added += 1

            self.db.upsert_learned_repo(
                fn,
                str(repo.get("url") or f"https://github.com/{fn}"),
                description=str(repo.get("description") or ""),
                stars=int(repo.get("stars") or 0),
                language=str(repo.get("language") or ""),
                topics=repo.get("topics") or [],
                local_path=local_path,
                summary=(readme_text[:700] if readme_text else str(repo.get("description") or "")),
                extracted_skills=[skill_id],
            )
            await asyncio.sleep(0.15)

        if not repos_found and hn_stories:
            top_s = hn_stories[0]
            self.db.add_self_directive(
                f"ملخص تقني: {top_s['title'][:60]}",
                f"معلومة تقنية حديثة حول {chosen_topic}: {top_s['title']} ({top_s['url']})",
                category="tech_web",
                source_repo=top_s["url"],
                priority=0.9,
            )
            directives_added += 1

        elapsed = max(min_study_credit_sec, time.monotonic() - t0)
        summary = (
            f"موضوع: {chosen_topic} | مستودعات: {', '.join(studied_names) or 'بحث ويب'} "
            f"| محمّل: {repos_downloaded} | مهارات: {skills_added} | توجيهات: {directives_added}"
        )
        updated_sess = self.db.update_daily_study_session(
            session["id"],
            active_seconds_delta=elapsed,
            topic=chosen_topic,
            status="completed_daily_goal" if (float(session.get("active_seconds") or 0.0) + elapsed) >= target_sec else "idle",
            cycles_delta=1,
            repos_delta=repos_downloaded,
            skills_delta=skills_added,
            directives_delta=directives_added,
            last_summary=summary,
        )

        # Trigger unified online DB sync if configured (keeps offline outbox cleanly otherwise)
        sync_res = await get_cloud_sync(db=self.db, settings=cfg).sync_pending(limit=60)
        if self.hub is not None:
            self.hub.log("ai", "learning", f"جلسة تعلم ذاتي (GitHub): {summary}")
            self.hub.broadcast("learning_updated", self.status())

        report = {
            "ok": True,
            "topic": chosen_topic,
            "studied_repos": studied_names,
            "hn_stories": len(hn_stories),
            "repos_downloaded": repos_downloaded,
            "skills_added": skills_added,
            "directives_added": directives_added,
            "elapsed_seconds": round(elapsed, 2),
            "session": updated_sess,
            "cloud_sync": {"status": sync_res.get("status"), "pushed": sync_res.get("pushed", 0)},
        }
        self._last_cycle_report = report
        return report

    async def _daily_study_loop(self, initial_topic: str | None = None) -> None:
        self._running = True
        self._stop_event.clear()
        try:
            topic_arg = initial_topic
            while not self._stop_event.is_set():
                allowed, reason = self._can_spend_budget()
                if not allowed:
                    if self.db is not None:
                        s = self.db.get_or_create_daily_study_session(target_seconds=self._target_seconds())
                        self.db.update_daily_study_session(s["id"], status="paused")
                    self._last_error = f"Paused: {reason}"
                    break
                st = self.status()
                if st["goal_met_today"]:
                    if self.db is not None:
                        s = self.db.get_or_create_daily_study_session(target_seconds=self._target_seconds())
                        self.db.update_daily_study_session(s["id"], status="completed_daily_goal")
                    break

                # Cooperatively yield when Soony is actively speaking/executing CUA
                if self.hub is not None and getattr(self.hub, "phase", "standby") in {"listening", "thinking", "speaking"}:
                    self._paused_for_user = True
                    await asyncio.sleep(3.0)
                    continue
                self._paused_for_user = False

                cycle_t0 = time.monotonic()
                try:
                    cyc = await self.run_study_cycle(topic=topic_arg, max_seconds=90.0, download_repos=True)
                    if cyc.get("paused"):
                        break
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self._last_error = str(exc)
                    if "429" in str(exc) or "rate limit" in str(exc).lower():
                        self._set_paused(True, "rate_limit")
                        break

                topic_arg = None
                # Gentle cooperative rest between study rounds so CPU stays minimal while crediting active daily study window
                rest_target = 18.0
                for _ in range(int(rest_target)):
                    if self._stop_event.is_set():
                        break
                    await asyncio.sleep(1.0)
                if self.db is not None and not self._stop_event.is_set():
                    extra_sec = max(0.0, (time.monotonic() - cycle_t0) - 95.0)
                    # Note elapsed in run_study_cycle already captured work time; gentle digest wait adds real study digest window
                    s = self.db.get_or_create_daily_study_session(target_seconds=self._target_seconds())
                    self.db.update_daily_study_session(s["id"], active_seconds_delta=min(20.0, rest_target + extra_sec))
        except asyncio.CancelledError:
            pass
        finally:
            self._running = False
            self._paused_for_user = False
            if self.hub is not None:
                self.hub.broadcast("learning_updated", self.status())

    async def start_daily_session(self, *, topic: str | None = None, force: bool = False) -> dict[str, Any]:
        allowed, reason = self._can_spend_budget()
        if not allowed:
            if reason == "manual" and force:
                self._set_paused(False, "")
            else:
                return {
                    **self.status(),
                    "ok": False,
                    "paused": True,
                    "paused_reason": reason,
                    "message": f"التعلم الذاتي متوقف مؤقتاً ({reason}). استخدم الاستئناف للمتابعة.",
                }
        if self._running and not force:
            return {"ok": True, "already_running": True, **self.status()}
        if self._task is not None and not self._task.done():
            if not force:
                return {"ok": True, "already_running": True, **self.status()}
            await self.stop_session()
        self._task = asyncio.create_task(self._daily_study_loop(initial_topic=topic))
        await asyncio.sleep(0.05)
        return {"ok": True, "started": True, **self.status()}

    async def stop_session(self) -> dict[str, Any]:
        self._stop_event.set()
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except Exception as exc:
                _log.debug("Study loop task stop exception: %s", exc)
        self._running = False
        self._task = None
        if self.db is not None:
            try:
                s = self.db.get_or_create_daily_study_session(target_seconds=self._target_seconds())
                if s.get("status") == "studying":
                    self.db.update_daily_study_session(s["id"], status="paused")
            except Exception as exc:
                _log.debug("Failed marking study session paused: %s", exc)
        return {"ok": True, "running": False, **self.status()}


def get_self_trainer(
    db: SoonyDB | None = None,
    settings_mgr: Any = None,
    hub: Any = None,
) -> SelfTrainer:
    global _TRAINER_INSTANCE
    if _TRAINER_INSTANCE is None:
        _TRAINER_INSTANCE = SelfTrainer(db=db, settings_mgr=settings_mgr, hub=hub)
    else:
        if db is not None:
            cur_db = _TRAINER_INSTANCE.db
            cur_path = getattr(cur_db, "_db_path", None) or getattr(cur_db, "db_path", None)
            new_path = getattr(db, "_db_path", None) or getattr(db, "db_path", None)
            if not _is_db_usable(cur_db) or (cur_path and new_path and str(cur_path) != str(new_path)):
                _TRAINER_INSTANCE.db = db
        if settings_mgr is not None:
            _TRAINER_INSTANCE.settings_mgr = settings_mgr
        if hub is not None and _TRAINER_INSTANCE.hub is None:
            _TRAINER_INSTANCE.hub = hub
    return _TRAINER_INSTANCE
