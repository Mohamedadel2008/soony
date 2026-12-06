from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient


def test_api_health_settings_chat_and_logs(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SOONY_DATA_DIR", str(tmp_path))

    # Import fresh or patch main components cleanly
    import main as main_mod
    from config import SettingsManager
    from logging_hub import EventHub
    from storage.db import SoonyDB

    test_mgr = SettingsManager(data_dir=tmp_path)
    test_hub = EventHub(log_dir=tmp_path / "logs")
    test_db = SoonyDB(tmp_path / "test_soony.db")

    monkeypatch.setattr(main_mod, "settings_mgr", test_mgr)
    monkeypatch.setattr(main_mod, "hub", test_hub)
    monkeypatch.setattr(main_mod, "db", test_db)
    monkeypatch.setattr(main_mod.voice_mgr, "db", test_db)
    monkeypatch.setattr(main_mod.voice_mgr, "settings_mgr", test_mgr)
    monkeypatch.setattr(main_mod.voice_mgr, "start", lambda loop: None)
    monkeypatch.setattr(main_mod.voice_mgr, "stop", lambda: None)

    async def fake_generate(*args, **kwargs):
        return SimpleNamespace(
            text="أهلاً بيك يا باشمهندس! كله تمام.",
            provider="gemini",
            model_used="gemini-2.5-flash-lite",
            speed_tier="fast",
            latency_ms=112.5,
            used_fallback=False,
        )

    async def fake_execute_goal(goal: str, cfg) -> dict[str, object]:
        return {"ok": True, "steps": [f"تم فتح التطبيق بنجاح: {goal}"]}

    monkeypatch.setattr(main_mod.router, "generate", fake_generate)
    monkeypatch.setattr(main_mod.cua_agent, "execute_goal", fake_execute_goal)

    with TestClient(main_mod.app) as client:
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["ram_budget_mb"] == 1024
        assert "disk_free_gb" in h.json()
        assert isinstance(h.json()["disk_budget_ok"], bool)

        tel = client.post("/telemetry/electron", json={"electron_rss_mb": 210.5})
        assert tel.status_code == 200
        assert tel.json()["electron_ram_mb"] == 210.5
        assert tel.json()["within_budget"] is True

        chat = client.post("/chat", json={"prompt": "ازيك يا سوني", "disable_screen": True})
        assert chat.status_code == 200
        data = chat.json()
        assert "أهلاً" in data["message"]["content"]
        assert data["message"]["speed_tier"] == "fast"

        cmd_chat = client.post(
            "/chat",
            json={"session_id": data["session_id"], "prompt": "تعرف تفتح لي word", "disable_screen": True},
        )
        assert cmd_chat.status_code == 200
        cmd_data = cmd_chat.json()
        assert cmd_data["message"]["provider"] == "soony-agent"
        assert "word" in cmd_data["message"]["content"].lower()

        sessions = client.get("/sessions").json()
        assert len(sessions) == 1

        logs = client.get("/logs").json()
        assert len(logs) >= 1
    test_db.close()
