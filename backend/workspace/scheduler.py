from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone

from audio.tts import TTSEngine
from config import SettingsManager
from logging_hub import EventHub
from storage.db import SoonyDB
from vision.privacy import check_screen_privacy, get_active_window_info


def categorize_process(process_name: str, window_title: str = "") -> str:
    low = f"{process_name} {window_title}".lower()
    if any(k in low for k in ("code", "cursor", "pycharm", "idea", "powershell", "windowsterminal", "antigravity")):
        return "coding"
    if any(k in low for k in ("winword", "excel", "powerpnt", "notion", "obsidian", "slack", "teams")):
        return "work"
    if any(k in low for k in ("chrome", "msedge", "firefox", "brave")):
        if any(k in low for k in ("youtube", "udemy", "coursera", "docs", "study", "lecture")):
            return "study"
        return "browsing"
    if any(k in low for k in ("steam", "epic", "valorant", "riot", "minecraft", "gta")):
        return "gaming"
    return "other"


def parse_natural_due_at(text: str, now: datetime | None = None) -> str:
    """Parses natural Egyptian Arabic / English reminder timing into an ISO UTC timestamp."""
    base = now or datetime.now(timezone.utc)
    low = text.strip().lower()

    # Check ISO datetime directly
    try:
        parsed = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.astimezone(timezone.utc)
        return parsed.isoformat()
    except Exception:
        pass

    # "بعد X دقائق / دقيقة / دقايق" or "in X minutes"
    m_min = re.search(r"(?:بعد|in)\s+(\d+)\s*(?:دقيقة|دقائق|دقايق|min|minute|minutes|m)\b", low)
    if m_min:
        return (base + timedelta(minutes=int(m_min.group(1)))).isoformat()
    if re.search(r"بعد\s+دقيقة", low):
        return (base + timedelta(minutes=1)).isoformat()
    if re.search(r"بعد\s+ربع\s+ساعة", low):
        return (base + timedelta(minutes=15)).isoformat()
    if re.search(r"بعد\s+نص\s+ساعة", low):
        return (base + timedelta(minutes=30)).isoformat()

    # "بعد X ساعة / ساعات" or "in X hours"
    m_hr = re.search(r"(?:بعد|in)\s+(\d+)\s*(?:ساعة|ساعات|hour|hours|hr|h)\b", low)
    if m_hr:
        return (base + timedelta(hours=int(m_hr.group(1)))).isoformat()
    if re.search(r"بعد\s+ساعة", low):
        return (base + timedelta(hours=1)).isoformat()
    if re.search(r"بعد\s+ساعتين", low):
        return (base + timedelta(hours=2)).isoformat()

    # Explicit clock time like "الساعة 5:30" or "5pm" or "بكرة 9"
    m_time = re.search(r"(?:الساعة|at)?\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm|ص|م|صباحا|صباحاً|مساء|مساءً|المغرب|العصر|بليل)?", low)
    if m_time and ("الساعة" in low or m_time.group(2) or m_time.group(3) or "بكرة" in low or "غدا" in low):
        hr = int(m_time.group(1))
        mn = int(m_time.group(2) or 0)
        ampm = (m_time.group(3) or "").lower()
        if ampm in {"pm", "م", "مساء", "مساءً", "المغرب", "العصر", "بليل"} and hr < 12:
            hr += 12
        elif ampm in {"am", "ص", "صباحا", "صباحاً"} and hr == 12:
            hr = 0
        local_now = datetime.now().astimezone()
        target = local_now.replace(hour=min(23, hr), minute=min(59, mn), second=0, microsecond=0)
        if "بكرة" in low or "غدا" in low or "tomorrow" in low or target <= local_now:
            target += timedelta(days=1)
        return target.astimezone(timezone.utc).isoformat()

    return (base + timedelta(minutes=15)).isoformat()


class WorkspaceScheduler:
    """Runs background checks for spoken reminders and local 30-day activity tracking."""

    def __init__(
        self,
        settings_mgr: SettingsManager,
        db: SoonyDB,
        hub: EventHub,
        tts: TTSEngine,
    ) -> None:
        self.settings_mgr = settings_mgr
        self.db = db
        self.hub = hub
        self.tts = tts
        self._task: asyncio.Task | None = None
        self._tick_count = 0
        self._last_proactive_at = 0.0
        self._auto_gaming_active = False
        self._last_clip_hash = ""

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop())

    def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()

    async def _loop(self) -> None:
        self.db.prune_old_activity(keep_days=30)
        while True:
            try:
                await asyncio.sleep(10.0)
                self._tick_count += 1
                await self._check_reminders()
                self._watch_clipboard()
                if self._tick_count % 3 == 0:  # Every 30 seconds
                    self._track_local_activity()
                    await self._maybe_proactive_nudge()
                if self._tick_count % 6 == 0:  # Every 60 seconds: low-overhead cloud sync + >=60m/day autonomous study check
                    await self._sync_and_autonomous_learn()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.hub.log("warn", "scheduler", f"تنبيه في المجدول: {exc}")

    def _watch_clipboard(self) -> None:
        """Captures non-sensitive clipboard updates locally while respecting privacy/incognito rules."""
        import hashlib
        import pyperclip

        cfg = self.settings_mgr.current
        if cfg.incognito or not getattr(cfg, "activity_tracking_enabled", True):
            return
        privacy = check_screen_privacy(cfg)
        if not privacy.allowed:
            return
        try:
            txt = pyperclip.paste() or ""
        except Exception:
            return
        clean = txt.strip()
        if not clean or len(clean) > 50000:
            return
        digest = hashlib.sha256(clean.encode("utf-8", errors="replace")).hexdigest()
        if digest == self._last_clip_hash:
            return
        self._last_clip_hash = digest
        saved = self.db.record_clipboard_entry(clean, source_app=privacy.active_process)
        if saved:
            self.hub.broadcast("workspace_updated", {"kind": "clipboard"})

    async def _check_reminders(self) -> None:
        due = self.db.get_due_reminders()
        if not due:
            return
        cfg = self.settings_mgr.current
        for rem in due:
            self.db.update_reminder(rem["id"], {"status": "fired"})
            self.hub.log("ai", "reminder", f"تذكير مستحق: {rem['title']}")
            self.hub.set_phase("reminder", rem["title"])
            self.hub.broadcast(
                "reminder_fired",
                {"id": rem["id"], "title": rem["title"], "due_at": rem["due_at"]},
            )
            if cfg.voice_reply_enabled:
                spoken = f"تذكير يا {cfg.user_name}: {rem['title']}"
                await self.tts.speak(spoken, cfg)
            self.hub.set_phase("standby")

    def _track_local_activity(self) -> None:
        cfg = self.settings_mgr.current
        if cfg.incognito or not cfg.activity_tracking_enabled:
            return
        proc, title = get_active_window_info()
        if not proc:
            return
        cat = categorize_process(proc, title)
        self.db.record_activity(process_name=proc, window_title=title, category=cat, duration_sec=30)

        if getattr(cfg, "auto_detect_gaming", True):
            if cat == "gaming" and not cfg.gaming_mode:
                self._auto_gaming_active = True
                self.settings_mgr.update({"gaming_mode": True})
                self.hub.log("system", "gaming", f"تم اكتشاف لعبة ({proc}) وتفعيل وضع اللعب تلقائياً")
                self.hub.broadcast("settings", self.settings_mgr.masked_public_view())
            elif cat != "gaming" and self._auto_gaming_active and cfg.gaming_mode:
                self._auto_gaming_active = False
                self.settings_mgr.update({"gaming_mode": False})
                self.hub.log("system", "gaming", "تم الخروج من اللعبة والعودة للوضع الطبيعي")
                self.hub.broadcast("settings", self.settings_mgr.masked_public_view())

    async def _maybe_proactive_nudge(self) -> None:
        import time

        cfg = self.settings_mgr.current
        if not cfg.proactive_mode or cfg.incognito or cfg.gaming_mode:
            return
        now = time.monotonic()
        if now - self._last_proactive_at < max(30, cfg.proactive_interval_sec):
            return
        privacy = check_screen_privacy(cfg)
        if not privacy.allowed or not privacy.window_title:
            return
        self._last_proactive_at = now
        suggestion = f"شغال على «{privacy.window_title[:32]}» — تحب ألخصه أو أطلّع منه مهام؟"
        mode = getattr(cfg, "proactive_output_mode", "toast")
        if mode == "silent":
            self.hub.log("ai", "proactive", suggestion)
            return
        self.hub.broadcast(
            "proactive_nudge",
            {
                "window_title": privacy.window_title[:60],
                "suggestion": suggestion,
                "mode": mode,
            },
        )
        if mode == "voice" and cfg.voice_reply_enabled and self.hub.phase == "standby":
            self.hub.set_phase("speaking", suggestion[:60])
            try:
                await self.tts.speak(suggestion, cfg)
            finally:
                self.hub.set_phase("standby")

    async def _sync_and_autonomous_learn(self) -> None:
        """Runs periodic online DB sync and starts daily >=60m autonomous GitHub learning after standby warmup."""
        import os
        import time

        if os.environ.get("PYTEST_CURRENT_TEST"):
            return
        cfg = self.settings_mgr.current

        # 1. Flush queued outbox events if central online DB is configured
        try:
            from storage.cloud_sync import get_cloud_sync

            sync_mgr = get_cloud_sync(db=self.db, settings=cfg)
            if sync_mgr.is_configured(cfg):
                await sync_mgr.sync_pending(limit=60)
        except Exception:
            pass

        # 2. Launch autonomous >=60m/day GitHub study after 120s boot standby window
        if not getattr(cfg, "auto_daily_study_enabled", True):
            return
        boot_ts = getattr(self, "_scheduler_boot_ts", None)
        if boot_ts is None:
            self._scheduler_boot_ts = time.monotonic()
            return
        if time.monotonic() - boot_ts < 120.0:
            return
        try:
            from agent.self_trainer import get_self_trainer

            trainer = get_self_trainer(db=self.db, settings_mgr=self.settings_mgr, hub=self.hub)
            st = trainer.status()
            if not st.get("running") and not st.get("goal_met_today") and st.get("status") != "paused":
                await trainer.start_daily_session(force=False)
        except Exception:
            pass

