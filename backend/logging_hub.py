from __future__ import annotations

import asyncio
import json
import logging
import logging.handlers
import sys
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil

from config import get_data_dir

_std_log = logging.getLogger("soony.hub")


def trim_process_working_set() -> None:
    """Gently trims idle OS working set pages on Windows after heavy buffers are freed."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.argtypes = []
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.SetProcessWorkingSetSize.argtypes = [
            wintypes.HANDLE,
            ctypes.c_size_t,
            ctypes.c_size_t,
        ]
        kernel32.SetProcessWorkingSetSize.restype = wintypes.BOOL
        h_cur = kernel32.GetCurrentProcess()
        kernel32.SetProcessWorkingSetSize(h_cur, ctypes.c_size_t(-1), ctypes.c_size_t(-1))
        try:
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            psapi.EmptyWorkingSet.argtypes = [wintypes.HANDLE]
            psapi.EmptyWorkingSet.restype = wintypes.BOOL
            psapi.EmptyWorkingSet(h_cur)
        except Exception as exc:
            _std_log.debug("EmptyWorkingSet skipped: %s", exc)
    except Exception as exc:
        _std_log.debug("SetProcessWorkingSetSize skipped: %s", exc)


class EventHub:
    """Central ring-buffer log, persistent rotating file logger, WebSocket broadcaster, and RAM/CPU health monitor."""

    def __init__(self, log_dir: Path | None = None, maxlen: int = 500) -> None:
        self._logs: deque[dict[str, Any]] = deque(maxlen=maxlen)
        self._clients: set[asyncio.Queue[dict[str, Any]]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._log_dir = Path(log_dir) if log_dir is not None else None
        self._log_file_path: Path | None = None
        self._file_handler: logging.handlers.RotatingFileHandler | None = None
        self._file_logger: logging.Logger | None = None
        if self._log_dir is not None:
            self._init_file_logger(self._log_dir)
        self._last_latency_ms: float | None = None
        self._last_provider: str = "ready"
        self._phase: str = "standby"
        self._electron_rss_mb: float = 0.0
        self._governor: Any = None
        self._process = psutil.Process()
        # Prime cpu_percent once
        self._process.cpu_percent(interval=None)
        psutil.cpu_percent(interval=None)

    def _init_file_logger(self, log_dir: Path) -> None:
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / "soony.log"
            handler = logging.handlers.RotatingFileHandler(
                filename=str(log_path),
                maxBytes=5 * 1024 * 1024,
                backupCount=5,
                encoding="utf-8",
            )
            handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
            flog = logging.getLogger(f"soony.hub.file.{id(self)}")
            flog.setLevel(logging.INFO)
            flog.propagate = False
            for existing in list(flog.handlers):
                flog.removeHandler(existing)
                try:
                    existing.close()
                except Exception:
                    pass
            flog.addHandler(handler)
            self._log_file_path = log_path
            self._file_handler = handler
            self._file_logger = flog
        except Exception as exc:
            _std_log.warning("Failed to initialize rotating log file in %s: %s", log_dir, exc)

    def close(self) -> None:
        """Closes rotating file log handler cleanly."""
        if self._file_logger is not None and self._file_handler is not None:
            try:
                self._file_logger.removeHandler(self._file_handler)
                self._file_handler.flush()
                self._file_handler.close()
            except Exception as exc:
                _std_log.debug("Failed to close rotating log handler cleanly: %s", exc)
            finally:
                self._file_handler = None
                self._file_logger = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def bind_governor(self, governor: Any) -> None:
        self._governor = governor

    @property
    def phase(self) -> str:
        return self._phase

    def set_electron_rss(self, rss_mb: float) -> None:
        self._electron_rss_mb = max(0.0, float(rss_mb))

    def record_ai_metrics(self, provider: str, latency_ms: float) -> None:
        self._last_provider = provider
        self._last_latency_ms = round(latency_ms, 1)

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=200)
        self._clients.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._clients.discard(q)

    def broadcast(self, event_type: str, payload: dict[str, Any]) -> None:
        msg = {
            "type": event_type,
            "ts": datetime.now(timezone.utc).isoformat(),
            "payload": payload,
        }
        if not self._loop or not self._clients:
            return

        def _dispatch() -> None:
            dead: list[asyncio.Queue[dict[str, Any]]] = []
            for q in self._clients:
                try:
                    q.put_nowait(msg)
                except asyncio.QueueFull:
                    try:
                        q.get_nowait()
                        q.put_nowait(msg)
                    except Exception:
                        dead.append(q)
            for q in dead:
                self._clients.discard(q)

        if self._loop.is_running():
            self._loop.call_soon_threadsafe(_dispatch)

    def set_phase(self, phase: str, detail: str = "") -> None:
        self._phase = phase
        self.broadcast("phase", {"phase": phase, "detail": detail})

    def log(self, level: str, category: str, message: str, meta: dict[str, Any] | None = None) -> None:
        clean_meta = meta or {}
        entry = {
            "id": int(time.time() * 1000),
            "ts": datetime.now().strftime("%H:%M:%S"),
            "level": level,  # info | warn | error | ai | system
            "category": category,
            "message": message,
            "meta": clean_meta,
        }
        self._logs.appendleft(entry)
        if self._file_logger is not None:
            try:
                meta_suffix = f" | {json.dumps(clean_meta, ensure_ascii=False)}" if clean_meta else ""
                line = f"[{level}] [{category}] {message}{meta_suffix}"
                lvl_low = str(level or "").strip().lower()
                if lvl_low == "error":
                    self._file_logger.error(line)
                elif lvl_low in {"warn", "warning"}:
                    self._file_logger.warning(line)
                else:
                    self._file_logger.info(line)
            except Exception as exc:
                _std_log.debug("Failed to write rotating log entry: %s", exc)
        self.broadcast("log", entry)

    def get_logs(self, level: str | None = None, query: str = "") -> list[dict[str, Any]]:
        items = list(self._logs)
        if level and level != "all":
            items = [i for i in items if i["level"] == level]
        if query.strip():
            q = query.strip().lower()
            items = [
                i
                for i in items
                if q in i["message"].lower() or q in i["category"].lower()
            ]
        return items

    def list_log_files(self) -> list[Path]:
        """Returns existing persistent log files ordered oldest -> newest."""
        if self._log_dir is None:
            return []
        files: list[Path] = []
        for idx in range(5, 0, -1):
            rotated = self._log_dir / f"soony.log.{idx}"
            if rotated.is_file():
                files.append(rotated)
        primary = self._log_dir / "soony.log"
        if primary.is_file():
            files.append(primary)
        return files

    def export_logs_text(self, level: str | None = None, query: str = "") -> str:
        """Exports persistent rotating log contents (or ring buffer fallback) as UTF-8 text."""
        if self._file_handler is not None:
            try:
                self._file_handler.flush()
            except Exception as exc:
                _std_log.debug("Failed to flush log handler before export: %s", exc)
        files = self.list_log_files()
        q_low = (query or "").strip().lower()
        lvl_filter = (level or "").strip().lower()
        lines: list[str] = []
        if files:
            for fp in files:
                try:
                    raw = fp.read_text(encoding="utf-8", errors="replace")
                    for ln in raw.splitlines():
                        if lvl_filter and lvl_filter != "all" and f"[{lvl_filter}]" not in ln.lower():
                            continue
                        if q_low and q_low not in ln.lower():
                            continue
                        lines.append(ln)
                except Exception as exc:
                    _std_log.warning("Failed to read log file %s: %s", fp, exc)
        if not lines:
            for item in reversed(self.get_logs(level=level, query=query)):
                meta = item.get("meta") or {}
                meta_suffix = f" | {json.dumps(meta, ensure_ascii=False)}" if meta else ""
                lines.append(
                    f"{item.get('ts', '')} [{item.get('level', 'info')}] [{item.get('category', 'system')}] {item.get('message', '')}{meta_suffix}"
                )
        return "\n".join(lines) + ("\n" if lines else "")

    def clear_logs(self) -> None:
        self._logs.clear()
        self.log("system", "logs", "تم مسح سجل الأحداث")

    def get_health(self) -> dict[str, Any]:
        backend_rss_mb = round(self._process.memory_info().rss / (1024 * 1024), 1)
        total_app_ram_mb = round(backend_rss_mb + self._electron_rss_mb, 1)
        vm = psutil.virtual_memory()
        disk_path = self._log_dir.parent if self._log_dir else get_data_dir()
        try:
            usage = psutil.disk_usage(str(disk_path if disk_path.exists() else Path.cwd()))
            disk_free_gb = round(usage.free / (1024 ** 3), 1)
        except Exception as exc:
            _std_log.warning("Failed to read disk usage at %s: %s", disk_path, exc)
            disk_free_gb = 0.0
        gov_status: dict[str, Any] = {}
        if self._governor is not None and callable(getattr(self._governor, "status", None)):
            try:
                gov_status = self._governor.status(electron_rss_mb=self._electron_rss_mb) or {}
            except Exception as exc:
                _std_log.debug("Governor status skipped: %s", exc)
        return {
            "phase": self._phase,
            "backend_ram_mb": backend_rss_mb,
            "electron_ram_mb": round(self._electron_rss_mb, 1),
            "total_soony_ram_mb": total_app_ram_mb,
            "ram_budget_mb": 1024,
            "within_budget": total_app_ram_mb <= 1024.0,
            "cpu_cap_pct": gov_status.get("cpu_cap_pct", 1.0),
            "ram_cap_mb": gov_status.get("ram_cap_mb", 900.0),
            "job_cap_active": bool(gov_status.get("job_cap_active", False)),
            "governor_mode": gov_status.get("mode", "idle_1pct"),
            "within_ram_budget": bool(gov_status.get("within_ram_budget", total_app_ram_mb < 1024.0)),
            "backend_cpu_pct": round(self._process.cpu_percent(interval=None), 1),
            "system_cpu_pct": round(psutil.cpu_percent(interval=None), 1),
            "system_ram_pct": round(vm.percent, 1),
            "disk_free_gb": disk_free_gb,
            "disk_budget_ok": disk_free_gb >= 5.0,
            "last_provider": self._last_provider,
            "last_latency_ms": self._last_latency_ms,
        }
