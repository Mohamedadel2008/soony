from __future__ import annotations

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from agent.cua import ComputerUseAgent
from agent.safety import SafetyGate
from audio.manager import VoiceManager
from router.llm_router import LLMReply, LLMRouter
from storage.db import SoonyDB


def test_chat_memory_search_and_sqlite_integration(monkeypatch, tmp_path: Path) -> None:
    """Integration: POST /chat -> SQLite session + auto memory extraction -> /memories/graph -> /search -> cascade DELETE."""
    monkeypatch.setenv("SOONY_DATA_DIR", str(tmp_path))
    import main as main_mod
    from config import SettingsManager
    from logging_hub import EventHub

    test_mgr = SettingsManager(data_dir=tmp_path)
    test_hub = EventHub(log_dir=tmp_path / "logs")
    test_db = SoonyDB(tmp_path / "integ_chat.db")

    monkeypatch.setattr(main_mod, "settings_mgr", test_mgr)
    monkeypatch.setattr(main_mod, "hub", test_hub)
    monkeypatch.setattr(main_mod, "db", test_db)
    monkeypatch.setattr(main_mod.voice_mgr, "start", lambda loop: None)
    monkeypatch.setattr(main_mod.voice_mgr, "stop", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "start", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "stop", lambda: None)

    async def fake_generate(*args, **kwargs):
        return LLMReply(
            text="حفظت إنك بتحب القهوة السادة يا باشمهندس.",
            provider="gemini",
            model_used="gemini-3.5-flash-lite",
            speed_tier="fast",
            latency_ms=88.0,
        )

    monkeypatch.setattr(main_mod.router, "generate", fake_generate)

    with TestClient(main_mod.app) as client:
        res = client.post(
            "/chat",
            json={"prompt": "افتكري إني بحب القهوة السادة", "disable_screen": True},
        )
        assert res.status_code == 200
        sid = res.json()["session_id"]

        graph = client.get("/memories/graph").json()
        assert any("القهوة السادة" in n["label"] for n in graph["nodes"])

        search = client.get("/search", params={"q": "القهوة"}).json()
        assert len(search["memories"]) >= 1
        assert len(search["sessions"]) >= 1

        del_res = client.delete(f"/sessions/{sid}").json()
        assert del_res["ok"] is True
        assert client.get(f"/sessions/{sid}/messages").json() == []
    test_db.close()


def test_workspace_outputs_routines_and_briefing_integration(monkeypatch, tmp_path: Path) -> None:
    """Integration: tasks + snoozed reminders + docx/pdf exports + routines + merged Gmail briefing."""
    monkeypatch.setenv("SOONY_DATA_DIR", str(tmp_path))
    import main as main_mod
    from config import SettingsManager
    from logging_hub import EventHub

    test_mgr = SettingsManager(data_dir=tmp_path)
    test_mgr.update({"outputs_dir": str(tmp_path / "outputs"), "gmail_enabled": True})
    test_hub = EventHub(log_dir=tmp_path / "logs")
    test_db = SoonyDB(tmp_path / "integ_ws.db")

    monkeypatch.setattr(main_mod, "settings_mgr", test_mgr)
    monkeypatch.setattr(main_mod, "hub", test_hub)
    monkeypatch.setattr(main_mod, "db", test_db)
    monkeypatch.setattr(main_mod.voice_mgr, "start", lambda loop: None)
    monkeypatch.setattr(main_mod.voice_mgr, "stop", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "start", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "stop", lambda: None)
    monkeypatch.setattr(
        main_mod,
        "fetch_important_gmail_metadata",
        lambda cfg, limit=5: {
            "enabled": True,
            "items": [{"sender": "hr@corp.com", "subject": "ميعاد الاجتماع", "date": "today"}],
            "note": "ok",
        },
    )

    with TestClient(main_mod.app) as client:
        t_done = client.post("/tasks", json={"title": "بند قديم", "priority": "low"}).json()
        client.patch(f"/tasks/{t_done['id']}", json={"status": "done"})
        client.post("/tasks", json={"title": "تسليم النسخة", "priority": "high"})

        rem = client.post("/reminders", json={"title": "كوب قهوة", "due_text": "بعد 15 دقيقة"}).json()
        snoozed = client.patch(f"/reminders/{rem['id']}", json={"snooze_minutes": 20}).json()
        assert snoozed["status"] == "pending"

        docx_out = client.post("/outputs", json={"title": "تقرير", "kind": "docx", "content": "## ملخص\n- تم البناء"}).json()
        pdf_out = client.post("/outputs", json={"title": "خطة", "kind": "pdf", "content": "اختبار التكامل العربي"}).json()
        assert Path(docx_out["file_path"]).exists()
        assert Path(pdf_out["file_path"]).exists()

        ov = client.get("/overview").json()
        assert ov["tasks_total"] == 2
        assert ov["tasks_done"] == 1
        assert ov["outputs_count"] == 2

        briefing = client.post("/briefing").json()
        assert briefing["gmail_count"] == 1
        assert "تسليم النسخة" in briefing["summary"]
        assert "ميعاد الاجتماع" in briefing["summary"]
    test_db.close()


def test_cua_safety_gate_pending_and_websocket_integration(monkeypatch, tmp_path: Path) -> None:
    """Integration: WebSocket + SafetyGate pending queue + CUA file/dir actions end-to-end."""
    monkeypatch.setenv("SOONY_DATA_DIR", str(tmp_path))
    import main as main_mod
    from config import SettingsManager
    from logging_hub import EventHub

    test_mgr = SettingsManager(data_dir=tmp_path)
    test_mgr.update({"agent_confirm_mode": "ask_important", "allowed_directories": [str(tmp_path)]})
    test_hub = EventHub(log_dir=tmp_path / "logs")
    test_db = SoonyDB(tmp_path / "integ_cua.db")
    test_gate = SafetyGate(test_hub)
    test_agent = ComputerUseAgent(hub=test_hub, router=main_mod.router, safety=test_gate)

    monkeypatch.setattr(main_mod, "settings_mgr", test_mgr)
    monkeypatch.setattr(main_mod, "hub", test_hub)
    monkeypatch.setattr(main_mod, "db", test_db)
    monkeypatch.setattr(main_mod, "safety_gate", test_gate)
    monkeypatch.setattr(main_mod, "cua_agent", test_agent)
    monkeypatch.setattr(main_mod.voice_mgr, "start", lambda loop: None)
    monkeypatch.setattr(main_mod.voice_mgr, "stop", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "start", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "stop", lambda: None)

    safe_file = tmp_path / "keep.txt"
    safe_file.write_text("soony integration ok", encoding="utf-8")

    async def fake_plan(goal, settings):
        return [
            {"action": "list_dir", "params": {"path": str(tmp_path)}, "description": "استعراض المجلد"},
            {"action": "read_file", "params": {"path": str(safe_file)}, "description": "قراءة الملف"},
            {"action": "delete_file", "params": {"path": str(safe_file)}, "description": "حذف الملف"},
        ]

    monkeypatch.setattr(test_agent, "_plan_steps", fake_plan)

    with TestClient(main_mod.app) as client:
        with client.websocket_connect("/ws") as ws:
            hello1 = ws.receive_json()
            hello2 = ws.receive_json()
            assert hello1["type"] == "health"
            assert hello2["type"] == "phase"

            start_res = client.post("/agent/run", json={"goal": "اختبار ملفات المجلد"})
            assert start_res.json()["started"] is True

            pending = []
            for _ in range(20):
                pending = client.get("/safety/pending").json()
                if pending:
                    break
                time.sleep(0.05)

            assert len(pending) == 1
            assert pending[0]["action_type"] == "delete_file"

            # Deny delete -> file stays intact!
            res_deny = client.post("/safety/resolve", json={"id": pending[0]["id"], "approved": False})
            assert res_deny.json()["ok"] is True

            # Wait until agent completes
            for _ in range(25):
                if not test_agent.is_running:
                    break
                time.sleep(0.05)

            assert safe_file.exists()
            assert client.get("/safety/pending").json() == []
    test_db.close()


@pytest.mark.asyncio
async def test_voice_turn_end_to_end_pipeline_integration(monkeypatch, tmp_path: Path) -> None:
    """Integration: synthetic speech -> AGC -> 1-Call Voice -> DB storage -> WS broadcast -> TTS speak."""
    from config import SettingsManager
    from logging_hub import EventHub

    mgr = SettingsManager(data_dir=tmp_path)
    mgr.update({"gemini_api_key": "fake-key", "voice_reply_enabled": True, "barge_in_enabled": False})
    hub = EventHub(log_dir=tmp_path / "logs")
    db = SoonyDB(tmp_path / "integ_voice.db")
    router = LLMRouter(hub)
    vm = VoiceManager(mgr, hub, db, router)

    spoken_texts: list[str] = []

    async def fake_one_call(**kwargs):
        return (
            "الساعة كام دلوقتي يا سوني",
            LLMReply(
                text="الساعة أربعة العصر يا باشمهندس.",
                provider="gemini",
                model_used="gemini-3.5-flash-lite",
                speed_tier="fast",
                latency_ms=420.0,
            ),
        )

    async def fake_speak(txt: str, settings):
        spoken_texts.append(txt)
        return True

    monkeypatch.setattr(router, "generate_from_voice_clip", fake_one_call)
    monkeypatch.setattr(vm.tts, "speak", fake_speak)
    monkeypatch.setattr("audio.manager.check_screen_privacy", lambda settings: SimpleNamespace(allowed=False, reason="ok", active_process="", window_title=""))

    t = np.linspace(0, 0.6, int(16000 * 0.6), endpoint=False)
    clip = (0.015 * np.sin(2 * np.pi * 260 * t)).astype(np.float32)

    cont = await vm._process_voice_turn_async(clip, is_retry_hint=True)
    assert cont is True
    assert spoken_texts == ["الساعة أربعة العصر يا باشمهندس."]
    sessions = db.list_sessions()
    assert len(sessions) == 1
    msgs = db.get_messages(sessions[0]["id"])
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    db.close()
