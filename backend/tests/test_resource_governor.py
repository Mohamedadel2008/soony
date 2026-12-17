from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import main as main_mod
import resource_governor as rg_mod
from resource_governor import (
    DEFAULT_MAX_CPU_PERCENT,
    DEFAULT_MAX_RAM_MB,
    ResourceGovernor,
    _JOB_OBJECT_CPU_RATE_CONTROL_ENABLE,
    _JOB_OBJECT_CPU_RATE_CONTROL_HARD_CAP,
    _JOB_OBJECT_CPU_RATE_CONTROL_INFORMATION,
)


_SPIN_SCRIPT = """
import os, sys, time
print(os.getpid(), flush=True)
sys.stdin.readline()
t0 = time.perf_counter()
c0 = time.process_time()
x = 0
while time.perf_counter() - t0 < 1.8:
    x += 1
c1 = time.process_time()
t1 = time.perf_counter()
print(f"{c1 - c0:.6f} {t1 - t0:.6f} {x}", flush=True)
""".strip()


def _run_spin_subprocess(governor: ResourceGovernor | None = None) -> float:
    """Spawns a busy-spin Python subprocess, optionally attaches its real PID to a Windows Job Object, and returns total-system CPU %."""
    proc = subprocess.Popen(
        [sys.executable, "-c", _SPIN_SCRIPT],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None and proc.stdin is not None
        pid_line = proc.stdout.readline().strip()
        assert pid_line.isdigit(), f"Subprocess failed to start: {proc.stderr.read() if proc.stderr else ''}"
        real_pid = int(pid_line)
        if governor is not None:
            assert governor.attach_pid(real_pid) is True
        proc.stdin.write("GO\n")
        proc.stdin.flush()
        result_line = proc.stdout.readline().strip()
        proc.wait(timeout=15)
        assert result_line, f"Subprocess produced no output: {proc.stderr.read() if proc.stderr else ''}"
        cpu_s, wall_s, _ = result_line.split()
        logical_cpus = max(1, os.cpu_count() or 1)
        return (float(cpu_s) / (float(wall_s) * logical_cpus)) * 100.0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object CPU hard cap test requires win32")
def test_windows_job_object_hard_caps_subprocess_cpu_to_1_percent() -> None:
    """Proves ResourceGovernor creates a Windows Job Object with CpuRate==100 (HARD_CAP) and kernels-throttles a busy-spin subprocess to <= 1.5%."""
    from ctypes import wintypes

    gov = ResourceGovernor(max_cpu_percent=1.0, max_ram_mb=900.0)
    try:
        assert gov.apply_os_cpu_hard_cap(attach_current=False) is True
        assert gov._job_handle is not None

        # Verify directly with the Windows kernel via QueryInformationJobObject that CpuRate == 100 and HARD_CAP is enabled.
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.QueryInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        k32.QueryInformationJobObject.restype = wintypes.BOOL

        info = rg_mod._JOBOBJECT_CPU_RATE_CONTROL_INFORMATION()
        ret_len = wintypes.DWORD(0)
        ok = k32.QueryInformationJobObject(
            gov._job_handle,
            _JOB_OBJECT_CPU_RATE_CONTROL_INFORMATION,
            ctypes.byref(info),
            ctypes.sizeof(info),
            ctypes.byref(ret_len),
        )
        assert ok != 0, f"QueryInformationJobObject failed (err={ctypes.get_last_error()})"
        assert info.CpuRate == 100
        assert (info.ControlFlags & _JOB_OBJECT_CPU_RATE_CONTROL_ENABLE) != 0
        assert (info.ControlFlags & _JOB_OBJECT_CPU_RATE_CONTROL_HARD_CAP) != 0

        # Empirical proof: uncapped busy-spin vs kernel-capped busy-spin subprocess.
        uncapped_cpu_pct = _run_spin_subprocess(governor=None)
        capped_cpu_pct = _run_spin_subprocess(governor=gov)

        assert uncapped_cpu_pct > 2.0, f"Expected uncapped busy-spin > 2.0% system CPU, got {uncapped_cpu_pct:.2f}%"
        assert capped_cpu_pct <= 1.5, f"Expected kernel-capped subprocess <= 1.5% system CPU, got {capped_cpu_pct:.2f}%"
        assert capped_cpu_pct < uncapped_cpu_pct * 0.5
    finally:
        gov.close()


def test_enforce_ram_budget_unloads_whisper_trims_working_set_and_requests_electron_trim(monkeypatch) -> None:
    """Proves enforce_ram_budget() unloads idle Whisper model, invokes working-set trim, and requests Electron trim under high pressure."""
    gov = ResourceGovernor(max_cpu_percent=DEFAULT_MAX_CPU_PERCENT, max_ram_mb=DEFAULT_MAX_RAM_MB)

    unloaded_args: list[float] = []
    trim_calls: list[bool] = []
    sqlite_cmds: list[str] = []

    class _FakeSTT:
        def unload_idle_models(self, idle_sec: float = 60.0) -> bool:
            unloaded_args.append(idle_sec)
            return True

    class _FakeTTS:
        def __init__(self) -> None:
            self._cue_cache = {"a": b"123"}

    class _FakeDB:
        def execute(self, sql: str) -> None:
            sqlite_cmds.append(sql)

    monkeypatch.setattr(rg_mod, "_empty_working_set_win32", lambda: trim_calls.append(True))
    monkeypatch.setattr(gov, "_read_backend_rss_mb", lambda: 260.0)

    fake_stt = _FakeSTT()
    fake_tts = _FakeTTS()
    fake_db = _FakeDB()

    # Under low pressure: no eviction, no electron trim request.
    low = gov.enforce_ram_budget(electron_rss_mb=150.0, db=fake_db, stt=fake_stt, tts=fake_tts)
    assert low["trimmed"] is False
    assert low["evicted"] is False
    assert low["trim_electron_requested"] is False
    assert low["within_ram_budget"] is True
    assert unloaded_args == []

    # Under high pressure (260 + 560 = 820 MB >= HARD_RAM_EVICT_MB=760): evicts Whisper, trims working set, requests Electron trim.
    high = gov.enforce_ram_budget(electron_rss_mb=560.0, db=fake_db, stt=fake_stt, tts=fake_tts)
    assert high["trimmed"] is True
    assert high["evicted"] is True
    assert high["trim_electron_requested"] is True
    assert high["cpu_cap_pct"] == 1.0
    assert high["ram_cap_mb"] == 900.0
    assert high["within_ram_budget"] is True
    assert unloaded_args == [0.0]
    assert len(trim_calls) >= 1
    assert "PRAGMA shrink_memory" in sqlite_cmds
    assert fake_tts._cue_cache == {}


def test_health_and_electron_telemetry_expose_resource_governor_fields(monkeypatch) -> None:
    """Proves GET /health and POST /telemetry/electron expose cpu_cap_pct == 1.0, ram_cap_mb == 900.0, and within_ram_budget."""
    monkeypatch.setattr(main_mod.voice_mgr, "start", lambda _loop: None)
    monkeypatch.setattr(main_mod.voice_mgr, "stop", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "start", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "stop", lambda: None)

    headers = {"X-Soony-Token": main_mod.app.state.api_token}
    with TestClient(main_mod.app) as client:
        h_res = client.get("/health", headers=headers)
        assert h_res.status_code == 200
        h_data = h_res.json()
        assert h_data["cpu_cap_pct"] == 1.0
        assert h_data["ram_cap_mb"] == 900.0
        assert isinstance(h_data["within_ram_budget"], bool)

        t_res = client.post(
            "/telemetry/electron",
            headers=headers,
            json={"electron_rss_mb": 210.5, "electron_pids": []},
        )
        assert t_res.status_code == 200
        t_data = t_res.json()
        assert t_data["cpu_cap_pct"] == 1.0
        assert t_data["ram_cap_mb"] == 900.0
        assert t_data["within_ram_budget"] is True
        assert "trim_memory" in t_data
        assert "total_ram_mb" in t_data


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object adaptive mode test requires win32")
def test_adaptive_governor_dynamic_burst_and_idle_cap_switching() -> None:
    """Proves ResourceGovernor switches dynamically between active_burst and idle_1pct on a Windows Job Object."""
    gov = ResourceGovernor(max_cpu_percent=1.0, max_ram_mb=900.0)
    try:
        assert gov.apply_os_cpu_hard_cap(attach_current=False) is True
        assert gov.enter_active_burst(ttl_sec=10.0) is True
        st_burst = gov.status()
        assert st_burst["mode"] == "active_burst"
        assert st_burst["job_cap_active"] is False

        # Without force=True, still inside active burst TTL -> stays active_burst
        assert gov.engage_idle_cpu_cap(force=False) is False
        assert gov.status()["mode"] == "active_burst"

        # With force=True -> immediately re-engages 1% idle CPU cap
        assert gov.engage_idle_cpu_cap(force=True) is True
        st_idle = gov.status()
        assert st_idle["mode"] == "idle_1pct"
        assert st_idle["job_cap_active"] is True
    finally:
        gov.close()


def test_soft_ram_trim_skips_empty_working_set_and_telemetry_never_attaches_electron_pids(monkeypatch) -> None:
    """Proves soft RAM trim skips EmptyWorkingSet and POST /telemetry/electron never attaches electron_pids to Job Object."""
    gov = ResourceGovernor(max_cpu_percent=DEFAULT_MAX_CPU_PERCENT, max_ram_mb=DEFAULT_MAX_RAM_MB)
    ws_trim_calls: list[bool] = []
    sqlite_cmds: list[str] = []

    class _FakeDB:
        def execute(self, sql: str) -> None:
            sqlite_cmds.append(sql)

    monkeypatch.setattr(rg_mod, "_empty_working_set_win32", lambda: ws_trim_calls.append(True))
    monkeypatch.setattr(gov, "_read_backend_rss_mb", lambda: 260.0)

    # Soft pressure: 260 + 440 = 700 MB (>= SOFT_RAM_TRIM_MB=680, < HARD_RAM_EVICT_MB=820)
    soft = gov.enforce_ram_budget(electron_rss_mb=440.0, db=_FakeDB())
    assert soft["trimmed"] is True
    assert soft["evicted"] is False
    assert "PRAGMA shrink_memory" in sqlite_cmds
    assert ws_trim_calls == [], "EmptyWorkingSet must NOT be called during soft RAM trim"

    # Verify POST /telemetry/electron does not call resource_governor.attach_pid even if electron_pids are sent
    monkeypatch.setattr(main_mod.voice_mgr, "start", lambda _loop: None)
    monkeypatch.setattr(main_mod.voice_mgr, "stop", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "start", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "stop", lambda: None)

    attach_calls: list[int] = []
    monkeypatch.setattr(main_mod.resource_governor, "attach_pid", lambda pid: attach_calls.append(pid) or True)

    headers = {"X-Soony-Token": main_mod.app.state.api_token}
    with TestClient(main_mod.app) as client:
        res = client.post(
            "/telemetry/electron",
            headers=headers,
            json={"electron_rss_mb": 215.0, "electron_pids": [999991, 999992]},
        )
        assert res.status_code == 200
        assert attach_calls == [], "POST /telemetry/electron must NOT attach electron_pids to Job Object"

