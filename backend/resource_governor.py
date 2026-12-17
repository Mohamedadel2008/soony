from __future__ import annotations

import ctypes
import gc
import logging
import os
import sys
import threading
import time
from typing import Any

import psutil

_log = logging.getLogger("soony.resource_governor")

DEFAULT_MAX_CPU_PERCENT = 1.0
DEFAULT_MAX_RAM_MB = 900.0
SOFT_RAM_TRIM_MB = 680.0
HARD_RAM_EVICT_MB = 820.0
MIN_WS_TRIM_INTERVAL_SEC = 120.0

_JOB_OBJECT_CPU_RATE_CONTROL_INFORMATION = 15
_JOB_OBJECT_CPU_RATE_CONTROL_ENABLE = 0x1
_JOB_OBJECT_CPU_RATE_CONTROL_HARD_CAP = 0x4
_PROCESS_TERMINATE = 0x0001
_PROCESS_SET_QUOTA = 0x0100


def configure_single_thread_env() -> None:
    """Caps native BLAS/OpenMP/ONNX Runtime thread pools to 1 thread to prevent CPU spikes."""
    for key in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
        "ORT_INTRA_OP_NUM_THREADS",
        "ORT_INTER_OP_NUM_THREADS",
    ):
        os.environ.setdefault(key, "1")


if sys.platform == "win32":
    from ctypes import wintypes

    class _JOBOBJECT_CPU_RATE_CONTROL_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("ControlFlags", wintypes.DWORD),
            ("CpuRate", wintypes.DWORD),
        ]

    def _load_kernel32() -> ctypes.WinDLL:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        k32.SetInformationJobObject.restype = wintypes.BOOL
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.AssignProcessToJobObject.restype = wintypes.BOOL
        k32.GetCurrentProcess.argtypes = []
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        return k32

    def _empty_working_set_win32() -> None:
        try:
            from logging_hub import trim_process_working_set

            trim_process_working_set()
            return
        except Exception:
            pass
        try:
            k32 = _load_kernel32()
            h_cur = k32.GetCurrentProcess()
            k32.SetProcessWorkingSetSize.argtypes = [
                wintypes.HANDLE,
                ctypes.c_size_t,
                ctypes.c_size_t,
            ]
            k32.SetProcessWorkingSetSize.restype = wintypes.BOOL
            k32.SetProcessWorkingSetSize(h_cur, ctypes.c_size_t(-1), ctypes.c_size_t(-1))
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            psapi.EmptyWorkingSet.argtypes = [wintypes.HANDLE]
            psapi.EmptyWorkingSet.restype = wintypes.BOOL
            psapi.EmptyWorkingSet(h_cur)
        except Exception as exc:
            _log.debug("Working set trim skipped: %s", exc)
else:
    def _empty_working_set_win32() -> None:
        return


class ResourceGovernor:
    """Enforces OS-level hard CPU rate cap (<=1% via Windows Job Object) and strict RAM budget (<1 GB)."""

    def __init__(
        self,
        max_cpu_percent: float = DEFAULT_MAX_CPU_PERCENT,
        max_ram_mb: float = DEFAULT_MAX_RAM_MB,
    ) -> None:
        self.max_cpu_percent = max(0.5, min(100.0, float(max_cpu_percent)))
        self.max_ram_mb = max(128.0, float(max_ram_mb))
        self._lock = threading.RLock()
        self._process = psutil.Process()
        self._job_handle: Any = None
        self._job_cap_active = False
        self._attached_pids: set[int] = set()
        self._trim_count = 0
        self._last_error: str | None = None
        self._last_electron_rss_mb: float = 0.0
        self._last_ws_trim_ts: float = 0.0
        self._burst_until: float = 0.0
        self._mode: str = "idle_1pct"

    def _set_cpu_rate_locked(self, enable_cap: bool) -> bool:
        if sys.platform != "win32" or not self._job_handle:
            return False
        try:
            k32 = _load_kernel32()
            if enable_cap:
                rate = max(100, min(10000, int(round(self.max_cpu_percent * 100))))
                info = _JOBOBJECT_CPU_RATE_CONTROL_INFORMATION(
                    ControlFlags=_JOB_OBJECT_CPU_RATE_CONTROL_ENABLE | _JOB_OBJECT_CPU_RATE_CONTROL_HARD_CAP,
                    CpuRate=rate,
                )
            else:
                info = _JOBOBJECT_CPU_RATE_CONTROL_INFORMATION(
                    ControlFlags=0,
                    CpuRate=0,
                )
            ok = k32.SetInformationJobObject(
                self._job_handle,
                _JOB_OBJECT_CPU_RATE_CONTROL_INFORMATION,
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
            if not ok:
                err = ctypes.get_last_error()
                self._last_error = f"SetInformationJobObject(enable={enable_cap}) failed (err={err})"
                _log.warning(self._last_error)
                return False
            self._last_error = None
            return True
        except Exception as exc:
            self._last_error = f"SetInformationJobObject(enable={enable_cap}) error: {exc}"
            _log.warning(self._last_error)
            return False

    def _ensure_job_object_locked(self, apply_cap: bool = True) -> bool:
        if sys.platform != "win32":
            self._last_error = "Windows Job Object CPU cap is only supported on win32"
            return False
        if self._job_handle:
            if apply_cap and not self._job_cap_active:
                if not self._set_cpu_rate_locked(enable_cap=True):
                    return False
                self._job_cap_active = True
            return True
        try:
            k32 = _load_kernel32()
            job = k32.CreateJobObjectW(None, None)
            if not job:
                err = ctypes.get_last_error()
                self._last_error = f"CreateJobObjectW failed (err={err})"
                _log.warning(self._last_error)
                return False

            self._job_handle = job
            if apply_cap:
                if not self._set_cpu_rate_locked(enable_cap=True):
                    k32.CloseHandle(job)
                    self._job_handle = None
                    return False
                self._job_cap_active = True
                self._mode = "capped"
            else:
                self._job_cap_active = False
            self._last_error = None
            return True
        except Exception as exc:
            self._last_error = f"Job object init error: {exc}"
            _log.warning(self._last_error)
            return False

    def enter_active_burst(self, ttl_sec: float = 12.0) -> bool:
        """Temporarily lifts the 1% CPU cap (<0.2ms) for responsive startup and user interaction."""
        ttl = max(0.5, float(ttl_sec))
        with self._lock:
            self._burst_until = max(self._burst_until, time.monotonic() + ttl)
            if not self._job_handle or sys.platform != "win32":
                self._job_cap_active = False
                self._mode = "active_burst"
                return True
            if self._job_cap_active or self._mode != "active_burst":
                if not self._set_cpu_rate_locked(enable_cap=False):
                    return False
            self._job_cap_active = False
            self._mode = "active_burst"
            return True

    def engage_idle_cpu_cap(self, force: bool = False) -> bool:
        """Re-engages the strict 1% CPU hard cap once the active burst TTL has expired (or immediately if force=True)."""
        with self._lock:
            if not force and time.monotonic() < self._burst_until:
                return False
            if sys.platform != "win32" or not self._job_handle:
                return False
            if self._job_cap_active and self._mode == "idle_1pct":
                return True
            if not self._set_cpu_rate_locked(enable_cap=True):
                return False
            self._job_cap_active = True
            self._mode = "idle_1pct"
            return True

    def start_adaptive_governor(self, startup_burst_sec: float = 12.0) -> bool:
        """Attaches the backend process to the Job Object in active_burst mode so startup is instant, then auto-caps to 1% when idle."""
        with self._lock:
            if not self._ensure_job_object_locked(apply_cap=False):
                return False
            cur_pid = os.getpid()
            if cur_pid not in self._attached_pids:
                try:
                    k32 = _load_kernel32()
                    ok = k32.AssignProcessToJobObject(self._job_handle, k32.GetCurrentProcess())
                    if not ok:
                        err = ctypes.get_last_error()
                        self._last_error = f"AssignProcessToJobObject(current) failed (err={err})"
                        _log.warning(self._last_error)
                        return False
                    self._attached_pids.add(cur_pid)
                except Exception as exc:
                    self._last_error = f"AssignProcessToJobObject(current) error: {exc}"
                    _log.warning(self._last_error)
                    return False
            return self.enter_active_burst(startup_burst_sec)

    def apply_os_cpu_hard_cap(self, attach_current: bool = True) -> bool:
        """Creates a Windows Job Object with a hard CPU rate cap and optionally attaches the current process."""
        with self._lock:
            if not self._ensure_job_object_locked(apply_cap=True):
                return False
            self._job_cap_active = True
            self._mode = "capped"
            if not attach_current:
                return True
            cur_pid = os.getpid()
            if cur_pid not in self._attached_pids:
                try:
                    k32 = _load_kernel32()
                    ok = k32.AssignProcessToJobObject(self._job_handle, k32.GetCurrentProcess())
                    if not ok:
                        err = ctypes.get_last_error()
                        self._last_error = f"AssignProcessToJobObject(current) failed (err={err})"
                        _log.warning(self._last_error)
                        return False
                    self._attached_pids.add(cur_pid)
                    self._last_error = None
                except Exception as exc:
                    self._last_error = f"AssignProcessToJobObject(current) error: {exc}"
                    _log.warning(self._last_error)
                    return False

        # Lower process priority to BELOW_NORMAL_PRIORITY_CLASS so foreground apps stay responsive.
        try:
            below_normal = getattr(psutil, "BELOW_NORMAL_PRIORITY_CLASS", None)
            if below_normal is not None:
                self._process.nice(below_normal)
        except Exception as exc:
            _log.debug("Process priority adjustment skipped: %s", exc)
        return True

    def attach_pid(self, pid: int) -> bool:
        """Attaches an external process (e.g. Electron main/renderer/GPU) to the shared CPU-capped Job Object."""
        try:
            target_pid = int(pid)
        except (TypeError, ValueError):
            return False
        if target_pid <= 0 or sys.platform != "win32":
            return False

        with self._lock:
            if target_pid in self._attached_pids:
                return True
            if not self._ensure_job_object_locked():
                return False
            k32 = _load_kernel32()
            h_proc = k32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, target_pid)
            if not h_proc:
                err = ctypes.get_last_error()
                self._last_error = f"OpenProcess(pid={target_pid}) failed (err={err})"
                _log.debug(self._last_error)
                return False
            try:
                ok = k32.AssignProcessToJobObject(self._job_handle, h_proc)
                if not ok:
                    err = ctypes.get_last_error()
                    self._last_error = f"AssignProcessToJobObject(pid={target_pid}) failed (err={err})"
                    _log.debug(self._last_error)
                    return False
                self._attached_pids.add(target_pid)
                self._job_cap_active = True
                return True
            except Exception as exc:
                self._last_error = f"attach_pid({target_pid}) error: {exc}"
                _log.debug(self._last_error)
                return False
            finally:
                try:
                    k32.CloseHandle(h_proc)
                except Exception:
                    pass

    def close(self) -> None:
        """Releases the Windows Job Object handle cleanly."""
        with self._lock:
            handle = self._job_handle
            self._job_handle = None
            self._job_cap_active = False
            if handle and sys.platform == "win32":
                try:
                    _load_kernel32().CloseHandle(handle)
                except Exception as exc:
                    _log.debug("CloseHandle(job) skipped: %s", exc)

    def _read_backend_rss_mb(self) -> float:
        try:
            return round(self._process.memory_info().rss / (1024 * 1024), 1)
        except Exception:
            return 0.0

    def _shrink_sqlite(self, db: Any) -> None:
        if db is None:
            return
        try:
            conn = getattr(db, "_conn", None)
            lock = getattr(db, "_lock", None)
            if conn is not None:
                if lock is not None:
                    with lock:
                        conn.execute("PRAGMA shrink_memory")
                else:
                    conn.execute("PRAGMA shrink_memory")
            elif hasattr(db, "execute") and callable(db.execute):
                db.execute("PRAGMA shrink_memory")
        except Exception as exc:
            _log.debug("SQLite PRAGMA shrink_memory skipped: %s", exc)

    def _evict_tts_cache(self, tts: Any) -> None:
        if tts is None:
            return
        try:
            clear_fn = getattr(tts, "clear_cache", None)
            if callable(clear_fn):
                clear_fn()
        except Exception as exc:
            _log.debug("tts.clear_cache skipped: %s", exc)
        for attr in ("_cue_cache", "_audio_cache", "_pcm_cache"):
            cache_obj = getattr(tts, attr, None)
            if isinstance(cache_obj, dict):
                try:
                    cache_obj.clear()
                except Exception:
                    pass

    def enforce_ram_budget(
        self,
        *,
        electron_rss_mb: float = 0.0,
        db: Any = None,
        stt: Any = None,
        tts: Any = None,
        force_trim: bool = False,
    ) -> dict[str, Any]:
        """Enforces soft/hard RAM ceilings via GC, SQLite shrink, working-set trim, and model/cache eviction."""
        elec_mb = max(0.0, float(electron_rss_mb or 0.0))
        self._last_electron_rss_mb = elec_mb
        backend_mb = self._read_backend_rss_mb()
        total_mb = round(backend_mb + elec_mb, 1)

        hard_triggered = total_mb >= HARD_RAM_EVICT_MB or total_mb >= self.max_ram_mb
        soft_triggered = force_trim or hard_triggered or total_mb >= SOFT_RAM_TRIM_MB
        trim_electron_requested = False

        if soft_triggered:
            gc.collect()
            self._shrink_sqlite(db)
            with self._lock:
                self._trim_count += 1

        if hard_triggered:
            if stt is not None:
                unload_fn = getattr(stt, "unload_idle_models", None)
                if callable(unload_fn):
                    try:
                        unload_fn(idle_sec=0.0)
                    except TypeError:
                        try:
                            unload_fn(0.0)
                        except Exception as exc:
                            _log.debug("stt.unload_idle_models failed: %s", exc)
                    except Exception as exc:
                        _log.debug("stt.unload_idle_models failed: %s", exc)
            self._evict_tts_cache(tts)
            gc.collect(2)
            trim_electron_requested = True

        if hard_triggered or force_trim:
            now = time.monotonic()
            with self._lock:
                can_ws_trim = (
                    force_trim
                    or self._last_ws_trim_ts <= 0.0
                    or (now - self._last_ws_trim_ts) >= MIN_WS_TRIM_INTERVAL_SEC
                )
                if can_ws_trim:
                    self._last_ws_trim_ts = now
            if can_ws_trim:
                _empty_working_set_win32()

        st = self.status(electron_rss_mb=elec_mb)
        st["trimmed"] = bool(soft_triggered)
        st["evicted"] = bool(hard_triggered)
        st["trim_electron_requested"] = bool(trim_electron_requested)
        return st

    def status(self, electron_rss_mb: float | None = None) -> dict[str, Any]:
        """Returns current CPU cap and RAM budget telemetry."""
        elec_mb = (
            max(0.0, float(electron_rss_mb))
            if electron_rss_mb is not None
            else self._last_electron_rss_mb
        )
        backend_mb = self._read_backend_rss_mb()
        total_mb = round(backend_mb + elec_mb, 1)
        with self._lock:
            attached = sorted(self._attached_pids)
            active = bool(self._job_cap_active)
            mode = str(self._mode)
            trims = int(self._trim_count)
            last_err = self._last_error
        return {
            "cpu_cap_pct": self.max_cpu_percent,
            "ram_cap_mb": self.max_ram_mb,
            "job_cap_active": active,
            "mode": mode,
            "attached_pids": attached,
            "backend_rss_mb": backend_mb,
            "electron_rss_mb": round(elec_mb, 1),
            "total_ram_mb": total_mb,
            "within_ram_budget": total_mb < 1024.0,
            "trim_count": trims,
            "last_error": last_err,
        }
