from __future__ import annotations

import asyncio
import sys
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil


def trim_process_working_set() -> None:
    """Gently trims idle OS working set pages on Windows after heavy buffers are freed."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.kernel32.SetProcessWorkingSetSize(-1, -1, -1)
    except Exception:
        pass


class EventHub:
    """Central ring-buffer log, real-time WebSocket broadcaster, and RAM/CPU health monitor."""

    def __init__(self, log_dir: Path | None = None, maxlen: int = 500) -> None:
        self._logs: deque[dict[str, Any]] = deque(maxlen=maxlen)
        self._clients: set[asyncio.Queue[dict[str, Any]]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._log_dir = log_dir
        self._last_latency_ms: float | None = None
        self._last_provider: str = "ready"
        self._phase: str = "standby"
        self._electron_rss_mb: float = 0.0
        self._process = psutil.Process()
        # Prime cpu_percent once
        self._process.cpu_percent(interval=None)
        psutil.cpu_percent(interval=None)

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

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
        entry = {
            "id": int(time.time() * 1000),
            "ts": datetime.now().strftime("%H:%M:%S"),
            "level": level,  # info | warn | error | ai | system
            "category": category,
            "message": message,
            "meta": meta or {},
        }
        self._logs.appendleft(entry)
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

    def clear_logs(self) -> None:
        self._logs.clear()
        self.log("system", "logs", "تم مسح سجل الأحداث")

    def get_health(self) -> dict[str, Any]:
        backend_rss_mb = round(self._process.memory_info().rss / (1024 * 1024), 1)
        total_app_ram_mb = round(backend_rss_mb + self._electron_rss_mb, 1)
        vm = psutil.virtual_memory()
        disk_path = self._log_dir.parent if self._log_dir else Path(r"D:\Soony\data")
        try:
            usage = psutil.disk_usage(str(disk_path if disk_path.exists() else Path.cwd()))
            disk_free_gb = round(usage.free / (1024 ** 3), 1)
        except Exception:
            disk_free_gb = 0.0
        return {
            "phase": self._phase,
            "backend_ram_mb": backend_rss_mb,
            "electron_ram_mb": round(self._electron_rss_mb, 1),
            "total_soony_ram_mb": total_app_ram_mb,
            "ram_budget_mb": 1024,
            "within_budget": total_app_ram_mb <= 1024.0,
            "backend_cpu_pct": round(self._process.cpu_percent(interval=None), 1),
            "system_cpu_pct": round(psutil.cpu_percent(interval=None), 1),
            "system_ram_pct": round(vm.percent, 1),
            "disk_free_gb": disk_free_gb,
            "disk_budget_ok": disk_free_gb >= 5.0,
            "last_provider": self._last_provider,
            "last_latency_ms": self._last_latency_ms,
        }
