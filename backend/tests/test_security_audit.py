from __future__ import annotations

import asyncio
import io
import json
import logging.handlers
import re
import sqlite3
import sys
import threading
import time
import tokenize
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect


def _setup_isolated_main(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("SOONY_DATA_DIR", str(tmp_path))
    import main as main_mod
    from config import SettingsManager
    from logging_hub import EventHub
    from storage.db import SoonyDB

    test_mgr = SettingsManager(data_dir=tmp_path)
    test_mgr.update({"outputs_dir": str(tmp_path / "outputs")})
    test_hub = EventHub(log_dir=tmp_path / "logs")
    test_db = SoonyDB(tmp_path / "sec_audit.db")

    monkeypatch.setattr(main_mod, "settings_mgr", test_mgr)
    monkeypatch.setattr(main_mod, "hub", test_hub)
    monkeypatch.setattr(main_mod, "db", test_db)
    monkeypatch.setattr(main_mod.voice_mgr, "db", test_db)
    monkeypatch.setattr(main_mod.voice_mgr, "settings_mgr", test_mgr)
    monkeypatch.setattr(main_mod.voice_mgr, "start", lambda loop: None)
    monkeypatch.setattr(main_mod.voice_mgr, "stop", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "start", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "stop", lambda: None)
    assert len(str(getattr(main_mod.app.state, "api_token", "") or "")) >= 32
    return main_mod, test_mgr, test_hub, test_db


@pytest.mark.no_auto_auth
def test_unauthenticated_endpoints_return_401(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    main_mod, _mgr, test_hub, test_db = _setup_isolated_main(monkeypatch, tmp_path)
    try:
        with TestClient(main_mod.app) as client:
            assert client.get("/settings").status_code == 401
            assert client.patch("/settings", json={"user_name": "attacker"}).status_code == 401
            assert client.post("/powershell/execute", json={"command": "whoami"}).status_code == 401
            assert client.post("/chat", json={"prompt": "مرحبا", "disable_screen": True}).status_code == 401

            # Wrong token is also rejected with 401
            bad_headers = {"X-Soony-Token": "wrong-token"}
            assert client.get("/settings", headers=bad_headers).status_code == 401
            assert client.post("/chat", json={"prompt": "hi"}, headers=bad_headers).status_code == 401
    finally:
        test_db.close()
        test_hub.close()


@pytest.mark.no_auto_auth
def test_health_is_public_and_leaks_zero_secrets(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    main_mod, test_mgr, test_hub, test_db = _setup_isolated_main(monkeypatch, tmp_path)
    secrets_map = {
        "gemini_api_key": "AIzaSySecretUnitTestValue998877",
        "groq_api_key": "gsk_SecretUnitTestValue998877",
        "openrouter_api_key": "sk-or-v1-SecretUnitTestValue998877",
        "gmail_app_password": "abcd-efgh-ijkl-mnop",
        "cloud_db_key": "cloud-secret-unit-test-9988",
        "github_token": "ghp_SecretUnitTestToken998877",
    }
    test_mgr.update(secrets_map)
    try:
        with TestClient(main_mod.app) as client:
            res = client.get("/health")
            assert res.status_code == 200
            body = res.json()
            from config import get_app_version as _cfg_ver

            assert body.get("version") == _cfg_ver()
            assert "phase" in body and "within_budget" in body

            serialized = json.dumps(body, ensure_ascii=False)
            for field_name, secret_val in secrets_map.items():
                assert field_name not in body
                assert secret_val not in serialized
            assert main_mod.app.state.api_token not in serialized
    finally:
        test_db.close()
        test_hub.close()


@pytest.mark.no_auto_auth
def test_cross_origin_rejected_403_and_no_wildcard_cors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    main_mod, _mgr, test_hub, test_db = _setup_isolated_main(monkeypatch, tmp_path)
    token = main_mod.app.state.api_token
    try:
        with TestClient(main_mod.app) as client:
            # Non-local Origin must be blocked with 403 even when token is valid
            evil_res = client.get(
                "/settings",
                headers={"Origin": "https://evil.com", "X-Soony-Token": token},
            )
            assert evil_res.status_code == 403
            assert evil_res.headers.get("access-control-allow-origin") != "*"

            evil_post = client.post(
                "/chat",
                json={"prompt": "hi"},
                headers={"Origin": "https://evil.com", "X-Soony-Token": token},
            )
            assert evil_post.status_code == 403

            # Preflight from evil.com must never return wildcard or echo evil origin
            pre_evil = client.options(
                "/settings",
                headers={
                    "Origin": "https://evil.com",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert pre_evil.headers.get("access-control-allow-origin") not in ("*", "https://evil.com")

            # Loopback Origin is explicitly permitted without wildcard
            ok_res = client.get(
                "/settings",
                headers={"Origin": "http://127.0.0.1:5179", "X-Soony-Token": token},
            )
            assert ok_res.status_code == 200
            assert ok_res.headers.get("access-control-allow-origin") == "http://127.0.0.1:5179"
    finally:
        test_db.close()
        test_hub.close()


def test_patch_settings_full_autonomous_requires_ui_confirm_header(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    main_mod, test_mgr, test_hub, test_db = _setup_isolated_main(monkeypatch, tmp_path)
    try:
        with TestClient(main_mod.app) as client:
            blocked = client.patch("/settings", json={"agent_confirm_mode": "full_autonomous"})
            assert blocked.status_code == 403
            assert test_mgr.current.agent_confirm_mode != "full_autonomous"

            allowed = client.patch(
                "/settings",
                json={"agent_confirm_mode": "full_autonomous"},
                headers={"X-Soony-Confirm": "user-ui"},
            )
            assert allowed.status_code == 200
            assert allowed.json().get("agent_confirm_mode") == "full_autonomous"
            assert test_mgr.current.agent_confirm_mode == "full_autonomous"
    finally:
        test_db.close()
        test_hub.close()


@pytest.mark.no_auto_auth
def test_websocket_auth_rejects_4401_and_allows_valid_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    main_mod, _mgr, test_hub, test_db = _setup_isolated_main(monkeypatch, tmp_path)
    token = main_mod.app.state.api_token
    try:
        with TestClient(main_mod.app) as client:
            with pytest.raises(WebSocketDisconnect) as exc_missing:
                with client.websocket_connect("/ws"):
                    pass
            assert exc_missing.value.code == 4401

            with pytest.raises(WebSocketDisconnect) as exc_bad:
                with client.websocket_connect("/ws?token=invalid-token"):
                    pass
            assert exc_bad.value.code == 4401

            with pytest.raises(WebSocketDisconnect) as exc_origin:
                with client.websocket_connect(
                    f"/ws?token={token}",
                    headers={"Origin": "https://evil.com"},
                ):
                    pass
            assert exc_origin.value.code == 4403

            with client.websocket_connect(f"/ws?token={token}") as ws:
                first = ws.receive_json()
                second = ws.receive_json()
                assert first["type"] == "health"
                assert second["type"] == "phase"
    finally:
        test_db.close()
        test_hub.close()


def test_chat_oversized_body_and_attachment_return_413(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    main_mod, _mgr, test_hub, test_db = _setup_isolated_main(monkeypatch, tmp_path)
    try:
        with TestClient(main_mod.app) as client:
            # 1. >15MB attachment_base64 inside <24MB request body -> 413
            oversized_b64 = "A" * (15 * 1024 * 1024 + 64)
            r_att = client.post(
                "/chat",
                json={
                    "prompt": "لخص المرفق",
                    "disable_screen": True,
                    "attachment_name": "big.txt",
                    "attachment_base64": oversized_b64,
                },
            )
            assert r_att.status_code == 413

            # 2. >24MB raw HTTP body -> 413 from _SoonySecurityMiddleware
            huge_json = json.dumps({"prompt": "X" * (24 * 1024 * 1024 + 4096)}).encode("utf-8")
            r_body = client.post(
                "/chat",
                content=huge_json,
                headers={"Content-Type": "application/json"},
            )
            assert r_body.status_code == 413
    finally:
        test_db.close()
        test_hub.close()


def test_chat_stream_sse_and_cancel(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    main_mod, _mgr, test_hub, test_db = _setup_isolated_main(monkeypatch, tmp_path)

    async def fake_fast_generate(*_args, **_kwargs):
        return SimpleNamespace(
            text="هذا رد متدفق تجريبي من سوني لاختبار البث المباشر.",
            provider="gemini",
            model_used="gemini-3.1-flash-lite",
            speed_tier="fast",
            latency_ms=45.0,
        )

    monkeypatch.setattr(main_mod.router, "generate", fake_fast_generate)

    try:
        with TestClient(main_mod.app) as client:
            events: list[dict] = []
            with client.stream(
                "POST",
                "/chat/stream",
                json={"prompt": "اختبري البث المباشر", "disable_screen": True},
            ) as resp:
                assert resp.status_code == 200
                assert "text/event-stream" in resp.headers.get("content-type", "").lower()
                for line in resp.iter_lines():
                    if line.startswith("data: "):
                        events.append(json.loads(line[6:]))

            types = [e.get("type") for e in events]
            assert "meta" in types
            assert "delta" in types
            assert "done" in types
            deltas = "".join(e.get("text", "") for e in events if e.get("type") == "delta")
            done_evt = next(e for e in events if e.get("type") == "done")
            assert "رد متدفق تجريبي" in deltas
            assert deltas == done_evt["message"]["content"]

            # Now test /chat/cancel on an in-flight stream
            async def slow_generate(*_args, **_kwargs):
                await asyncio.sleep(10.0)
                return SimpleNamespace(
                    text="لن يكتمل",
                    provider="gemini",
                    model_used="gemini-3.1-flash-lite",
                    speed_tier="fast",
                    latency_ms=10000.0,
                )

            monkeypatch.setattr(main_mod.router, "generate", slow_generate)
            cancel_result: dict = {}

            def _cancel_worker() -> None:
                for _ in range(50):
                    if "stream_cancel_probe" in main_mod._active_chat_streams:
                        break
                    time.sleep(0.02)
                c_resp = client.post("/chat/cancel", json={"stream_id": "stream_cancel_probe"})
                cancel_result["status"] = c_resp.status_code
                cancel_result["json"] = c_resp.json()

            t_cancel = threading.Thread(target=_cancel_worker, daemon=True)
            t_cancel.start()
            cancelled_events: list[dict] = []
            with client.stream(
                "POST",
                "/chat/stream",
                json={
                    "prompt": "بث بطيء للإلغاء",
                    "disable_screen": True,
                    "stream_id": "stream_cancel_probe",
                },
            ) as resp2:
                assert resp2.status_code == 200
                for line in resp2.iter_lines():
                    if line.startswith("data: "):
                        cancelled_events.append(json.loads(line[6:]))
            t_cancel.join(timeout=3.0)

            assert cancel_result.get("status") == 200
            assert cancel_result["json"]["ok"] is True
            assert cancel_result["json"]["cancelled"] >= 1
            assert any(e.get("type") == "cancelled" for e in cancelled_events)
    finally:
        test_db.close()
        test_hub.close()


def test_event_hub_rotating_log_and_export(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    main_mod, _mgr, test_hub, test_db = _setup_isolated_main(monkeypatch, tmp_path)
    try:
        assert isinstance(test_hub._file_handler, logging.handlers.RotatingFileHandler)
        assert test_hub._file_handler.maxBytes == 5 * 1024 * 1024
        assert test_hub._file_handler.backupCount == 5

        test_hub.log("info", "audit", "حدث تجريبي في السجل الدوار")
        test_hub.log("error", "audit", "خطأ تجريبي للفحص")
        log_file = tmp_path / "logs" / "soony.log"
        assert log_file.is_file()
        assert "حدث تجريبي في السجل الدوار" in log_file.read_text(encoding="utf-8")

        with TestClient(main_mod.app) as client:
            r_txt = client.get("/logs/export")
            assert r_txt.status_code == 200
            assert "text/plain" in r_txt.headers.get("content-type", "").lower()
            assert "حدث تجريبي في السجل الدوار" in r_txt.text

            r_zip = client.get("/logs/export", params={"format": "zip"})
            assert r_zip.status_code == 200
            assert "application/zip" in r_zip.headers.get("content-type", "").lower()
            with zipfile.ZipFile(io.BytesIO(r_zip.content), "r") as zf:
                assert "soony.log" in zf.namelist()
                assert "خطأ تجريبي للفحص" in zf.read("soony.log").decode("utf-8")
    finally:
        test_db.close()
        test_hub.close()


def test_backup_export_and_import_roundtrip_and_corrupt_rejection(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    main_mod, test_mgr, test_hub, test_db = _setup_isolated_main(monkeypatch, tmp_path)
    try:
        test_mgr.update({"user_name": "الباشمهندس محمد"})
        sess = test_db.create_session("نسخة احتياطية")
        test_db.add_message(sess["id"], "user", "احفظي هذه الرسالة في النسخة الاحتياطية")

        with TestClient(main_mod.app) as client:
            exp = client.get("/backup/export")
            assert exp.status_code == 200
            assert "application/zip" in exp.headers.get("content-type", "").lower()
            backup_bytes = exp.content

            with zipfile.ZipFile(io.BytesIO(backup_bytes), "r") as zf:
                names = set(zf.namelist())
                assert {"soony.db", "settings.json", "manifest.json"}.issubset(names)

            # Corrupt zip -> 400
            bad_zip = client.post(
                "/backup/import",
                files={"file": ("corrupt.zip", b"not-a-zip-file", "application/zip")},
            )
            assert bad_zip.status_code == 400

            # Zip missing soony.db -> 400
            no_db_buf = io.BytesIO()
            with zipfile.ZipFile(no_db_buf, "w") as zf:
                zf.writestr("settings.json", "{}")
            assert (
                client.post(
                    "/backup/import",
                    files={"file": ("no_db.zip", no_db_buf.getvalue(), "application/zip")},
                ).status_code
                == 400
            )

            # Zip with non-SQLite soony.db -> 400
            bad_sqlite_buf = io.BytesIO()
            with zipfile.ZipFile(bad_sqlite_buf, "w") as zf:
                zf.writestr("soony.db", b"garbage-bytes-not-sqlite")
            assert (
                client.post(
                    "/backup/import",
                    files={"file": ("bad_db.zip", bad_sqlite_buf.getvalue(), "application/zip")},
                ).status_code
                == 400
            )

            # Zip with empty SQLite DB missing Soony schema tables -> 400
            empty_db_path = tmp_path / "empty_schema.db"
            sqlite3.connect(str(empty_db_path)).close()
            empty_schema_buf = io.BytesIO()
            with zipfile.ZipFile(empty_schema_buf, "w") as zf:
                zf.write(empty_db_path, arcname="soony.db")
            assert (
                client.post(
                    "/backup/import",
                    files={"file": ("missing_tables.zip", empty_schema_buf.getvalue(), "application/zip")},
                ).status_code
                == 400
            )

            # Mutate live DB & settings, then restore exported backup cleanly
            test_db.delete_session(sess["id"])
            test_mgr.update({"user_name": "اسم مؤقت"})
            assert test_db.list_sessions() == []

            rest = client.post(
                "/backup/import",
                files={"file": ("soony_backup.zip", backup_bytes, "application/zip")},
            )
            assert rest.status_code == 200
            r_json = rest.json()
            assert r_json["ok"] is True and r_json["restored_settings"] is True
            assert test_mgr.current.user_name == "الباشمهندس محمد"
            restored_msgs = test_db.get_messages(sess["id"])
            assert any("احفظي هذه الرسالة" in m["content"] for m in restored_msgs)
    finally:
        test_db.close()
        test_hub.close()


def test_self_trainer_daily_budget_cap_and_pause_resume_routes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import agent.self_trainer as st_mod

    monkeypatch.setattr(st_mod, "_TRAINER_INSTANCE", None)
    main_mod, test_mgr, test_hub, test_db = _setup_isolated_main(monkeypatch, tmp_path)
    try:
        trainer = st_mod.SelfTrainer(
            db=test_db,
            settings_mgr=test_mgr,
            hub=test_hub,
            max_daily_requests=2,
            max_daily_tokens=500,
        )
        st1 = trainer.record_usage(requests=1, tokens=100)
        assert st1["paused"] is False and st1["daily_requests"] == 1

        st2 = trainer.record_usage(requests=1, tokens=100)
        assert st2["paused"] is True and st2["paused_reason"] == "budget_cap"

        denied = asyncio.run(trainer.start_daily_session(force=True))
        assert denied["ok"] is False and denied["paused_reason"] == "budget_cap"

        # Test HTTP 429 rate-limit pause & /learning/pause + /learning/resume API
        monkeypatch.setattr(st_mod, "_TRAINER_INSTANCE", trainer)
        with TestClient(main_mod.app) as client:
            res_res = client.post("/learning/resume", json={"reset_counters": True})
            assert res_res.status_code == 200
            assert res_res.json()["paused"] is False
            assert res_res.json()["daily_requests"] == 0

            st_429 = trainer.record_usage(requests=1, tokens=10, status_code=429)
            assert st_429["paused"] is True and st_429["paused_reason"] == "rate_limit"

            res_res2 = client.post("/learning/resume", json={"reset_counters": True})
            assert res_res2.status_code == 200 and res_res2.json()["paused"] is False

            pause_r = client.post("/learning/pause", json={"reason": "user_test"})
            assert pause_r.status_code == 200
            assert pause_r.json()["paused"] is True
            assert pause_r.json()["paused_reason"] == "user_test"
    finally:
        monkeypatch.setattr(st_mod, "_TRAINER_INSTANCE", None)
        test_db.close()
        test_hub.close()


def test_dynamic_config_helpers_and_zero_runtime_hardcoded_paths() -> None:
    from config import (
        get_app_version,
        get_assets_dir,
        get_data_dir,
        get_ollama_models_dir,
        get_outputs_dir,
        get_project_root,
        get_repo_root,
    )

    repo_root = get_repo_root()
    expected_ver = (repo_root / "VERSION").read_text(encoding="utf-8").strip()
    assert get_app_version() == expected_ver
    assert get_project_root().is_dir()
    assert repo_root.is_dir()
    assert get_assets_dir().is_dir()
    data_dir = get_data_dir()
    out_dir = get_outputs_dir()
    models_dir = get_ollama_models_dir()
    assert data_dir.is_dir() and out_dir.is_dir()
    assert out_dir.parent == data_dir
    assert models_dir.parent == data_dir
    bad_hits: list[str] = []
    pattern = re.compile(r"D:[\\/]+Soony", re.IGNORECASE)
    skip_dirs = {".venv", "build", "dist", "__pycache__", ".pytest_cache", "tests", "node_modules"}

    for base_dir in (repo_root / "backend", repo_root / "scripts"):
        if not base_dir.is_dir():
            continue
        for fp in base_dir.rglob("*"):
            if not fp.is_file() or any(part in skip_dirs for part in fp.parts):
                continue
            ext = fp.suffix.lower()
            if ext not in {".py", ".ps1", ".spec"}:
                continue
            raw = fp.read_text(encoding="utf-8-sig", errors="replace")
            if ext in {".py", ".spec"}:
                try:
                    for tok in tokenize.generate_tokens(io.StringIO(raw).readline):
                        if tok.type == tokenize.COMMENT:
                            continue
                        if pattern.search(tok.string):
                            bad_hits.append(f"{fp}:{tok.start[0]}:{tok.string}")
                except tokenize.TokenError:
                    for idx, line in enumerate(raw.splitlines(), 1):
                        code_part = line.split("#", 1)[0]
                        if pattern.search(code_part):
                            bad_hits.append(f"{fp}:{idx}:{line.strip()}")
            else:
                for idx, line in enumerate(raw.splitlines(), 1):
                    code_part = line.split("#", 1)[0]
                    if pattern.search(code_part):
                        bad_hits.append(f"{fp}:{idx}:{line.strip()}")

    for root_file in (repo_root / "start-soony.bat",):
        if root_file.is_file():
            raw_bat = root_file.read_text(encoding="utf-8-sig", errors="replace")
            if pattern.search(raw_bat):
                bad_hits.append(f"{root_file}: {raw_bat.strip()}")

    assert not (repo_root / "scripts" / "sync_github_release.ps1").exists()
    assert not (repo_root / "scripts" / "github_release_helper.py").exists()
    assert (repo_root / "scripts" / "release.py").is_file()
    assert bad_hits == [], f"Found hardcoded runtime D:\\Soony references: {bad_hits}"


def test_release_source_zip_preserves_nested_init_paths(tmp_path: Path) -> None:
    from config import get_repo_root

    repo_root = get_repo_root()
    scripts_dir = str(repo_root / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import release as release_mod

    out_zip = tmp_path / "soony-src-v1.4.8.zip"
    built_path, file_count, entries = release_mod.build_source_zip(repo_root, "v1.4.8", out_zip)
    assert built_path.is_file() and file_count >= 50
    assert all(e.startswith("soony-v1.4.8/") for e in entries)

    with zipfile.ZipFile(built_path, "r") as zf:
        names = zf.namelist()
    init_paths = sorted(n for n in names if n.startswith("soony-v1.4.8/backend/") and n.endswith("/__init__.py"))
    assert len(init_paths) == 6, f"Expected 6 nested backend __init__.py entries, got {init_paths}"
    assert len(set(init_paths)) == 6
    assert {
        "soony-v1.4.8/backend/agent/__init__.py",
        "soony-v1.4.8/backend/audio/__init__.py",
        "soony-v1.4.8/backend/router/__init__.py",
        "soony-v1.4.8/backend/storage/__init__.py",
        "soony-v1.4.8/backend/vision/__init__.py",
        "soony-v1.4.8/backend/workspace/__init__.py",
    }.issubset(set(init_paths))


def test_chat_stream_early_tts_pipelining_and_exec_goal_guard(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    main_mod, test_mgr, test_hub, test_db = _setup_isolated_main(monkeypatch, tmp_path)
    test_mgr.update({"gemini_api_key": "AIzaDummyKey", "voice_reply_enabled": True})

    spoken_batches: list[str] = []

    async def fake_stream_sentences(sentence_iter, _settings):
        async for s in sentence_iter:
            spoken_batches.append(s)
        return True

    async def fake_speak(text: str, _settings):
        spoken_batches.append(text)
        return True

    async def fake_gen_stream(**_kwargs):
        async def _iter():
            for chunk in (
                "أهلاً يا محمد دي أول جملة كاملة. ",
                "ودي الجملة التانية السريعة! ",
                '<<EXEC_GOAL>>{"goal": "open notepad"}<</EXEC_GOAL>>',
            ):
                yield SimpleNamespace(text=chunk)

        return _iter()

    class _FakeClient:
        aio = SimpleNamespace(models=SimpleNamespace(generate_content_stream=fake_gen_stream))

    monkeypatch.setattr(main_mod.router, "_get_gemini_client", lambda _k: _FakeClient())
    monkeypatch.setattr(main_mod.voice_mgr.tts, "speak_streaming_sentences", fake_stream_sentences)
    monkeypatch.setattr(main_mod.voice_mgr.tts, "speak", fake_speak)

    try:
        with TestClient(main_mod.app) as client:
            with client.stream(
                "POST",
                "/chat/stream",
                json={"prompt": "ازيك يا سوني احكيلي جملتين سراع", "disable_screen": True, "speak_reply": True},
            ) as resp:
                assert resp.status_code == 200
                list(resp.iter_lines())

        joined = " ".join(spoken_batches)
        assert "أول جملة كاملة" in joined
        assert "التانية السريعة" in joined
        assert "EXEC_GOAL" not in joined
        assert len(spoken_batches) == 2
    finally:
        test_db.close()
        test_hub.close()

