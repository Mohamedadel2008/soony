from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from storage.db import SoonyDB
from workspace.memory_engine import (
    build_memory_graph,
    extract_explicit_memory_from_prompt,
    import_lore_text,
)
from workspace.outputs_gen import extract_attachment_text, generate_artifact_file
from workspace.scheduler import categorize_process, parse_natural_due_at


def test_natural_reminder_parser_and_categories() -> None:
    base = datetime(2026, 11, 27, 10, 0, 0, tzinfo=timezone.utc)
    due10 = datetime.fromisoformat(parse_natural_due_at("بعد 10 دقائق", now=base))
    assert int((due10 - base).total_seconds()) == 600

    due2h = datetime.fromisoformat(parse_natural_due_at("بعد ساعتين", now=base))
    assert int((due2h - base).total_seconds()) == 7200

    assert categorize_process("Code.exe", "main.py") == "coding"
    assert categorize_process("WINWORD.EXE", "Doc1") == "work"
    assert categorize_process("chrome.exe", "YouTube Lecture - Chrome") == "study"


def test_real_office_pdf_generation_and_extraction(tmp_path: Path) -> None:
    content = "## ملخص التجربة\n- بند أول\n\n| البند | القيمة |\n| --- | --- |\n| الرام | 570 MB |"
    for kind in ("docx", "xlsx", "pptx", "pdf", "note"):
        fpath, _ = generate_artifact_file("تقرير سوني", kind, content, tmp_path)
        p = Path(fpath)
        assert p.exists() and p.stat().st_size > 100
        if kind in {"docx", "xlsx", "note"}:
            txt = extract_attachment_text(p.name, p.read_bytes())
            assert "تقرير سوني" in txt or "الرام" in txt


def test_memory_graph_lore_import_and_db_search(tmp_path: Path) -> None:
    db = SoonyDB(tmp_path / "p2.db")
    imported = import_lore_text(
        "- اسمي مهندس محمد وأفضل الرد بالعامية\n- شغال على مشروع Soony حالياً\n- استخدم VS Code",
        db,
    )
    assert len(imported) == 3

    graph = build_memory_graph(db.list_memories())
    assert any(n["id"] == "root-soony" for n in graph["nodes"])
    assert len(graph["nodes"]) == 4

    assert extract_explicit_memory_from_prompt("افتكري إني بحب القهوة السادة") == "بحب القهوة السادة"

    db.create_task("مراجعة الكود", priority="high")
    db.create_output("ملخص اليوم", "note", "محتوى مهم للمراجعة")
    res = db.search_all("مراجعة")
    assert len(res["tasks"]) == 1
    assert len(res["outputs"]) == 1

    db.record_activity("WINWORD.EXE", "Report.docx", "work", duration_sec=60)
    act = db.get_activity_summary(days=1)
    assert act["total_minutes"] == 1.0
    db.clear_activity()
    assert db.get_activity_summary(days=1)["total_minutes"] == 0.0
    db.close()


def test_phase2_api_endpoints(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SOONY_DATA_DIR", str(tmp_path))
    import main as main_mod
    from config import SettingsManager
    from logging_hub import EventHub

    test_mgr = SettingsManager(data_dir=tmp_path)
    test_mgr.update({"outputs_dir": str(tmp_path / "outputs")})
    test_hub = EventHub(log_dir=tmp_path / "logs")
    test_db = SoonyDB(tmp_path / "api_p2.db")

    monkeypatch.setattr(main_mod, "settings_mgr", test_mgr)
    monkeypatch.setattr(main_mod, "hub", test_hub)
    monkeypatch.setattr(main_mod, "db", test_db)
    monkeypatch.setattr(main_mod.voice_mgr, "start", lambda loop: None)
    monkeypatch.setattr(main_mod.voice_mgr, "stop", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "start", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "stop", lambda: None)

    with TestClient(main_mod.app) as client:
        t = client.post("/tasks", json={"title": "تجهيز العرض", "priority": "high"}).json()
        assert t["title"] == "تجهيز العرض"

        r = client.post("/reminders", json={"title": "شرب مياه", "due_text": "بعد 10 دقائق"}).json()
        assert r["status"] == "pending"

        out = client.post(
            "/outputs",
            json={"title": "خطة", "kind": "xlsx", "content": "| اليوم | المهمة |\n| --- | --- |\n| السبت | برمجة |"},
        ).json()
        assert Path(out["file_path"]).exists()

        ov = client.get("/overview").json()
        assert ov["tasks_total"] == 1
        assert ov["outputs_count"] == 1
        assert len(ov["routines"]) >= 4

        br = client.post("/briefing").json()
        assert br["open_tasks"] == 1

        st = client.get("/db/stats").json()
        assert st.get("fts5_enabled") is True and "installed_apps" in st.get("counts", {})
        sr = client.get("/db/search", params={"q": "تجهيز العرض"}).json()
        assert isinstance(sr, dict)
        ap = client.get("/apps", params={"limit": 10}).json()
        assert "apps" in ap
    test_db.close()


def test_db_fts5_knowledge_graph_media_artifacts_and_backup(tmp_path: Path) -> None:
    from storage.db import SoonyDB

    db = SoonyDB(tmp_path / "strong.db")
    try:
        sid = db.create_session("مشروع سوني الذكي")["id"]
        db.add_message(sid, "user", "ملف واردات مصر جاهز للتحليل")
        db.add_memory("long_term", "preference", "المستخدم يفضل الخط رقم 12 في الأبحاث", app_context="word")
        db.upsert_installed_app(
            "adobe.photoshop",
            "Adobe Photoshop 2025",
            category="creative",
            exe_path=r"C:\Program Files\Adobe\Photoshop.exe",
            aliases=["فوتوشوب"],
        )
        art = db.upsert_media_artifact("video", str(tmp_path / "demo.mp4"), prompt="فيديو تعليمي ذكي")
        assert art["kind"] == "video"
        assert db.get_latest_media_artifact("video")["path"].endswith("demo.mp4")

        db.upsert_knowledge_entity("M.A.M", entity_type="team", summary="الفريق المطور لسوني")
        db.add_knowledge_relation("Soony", "created_by", "M.A.M", metadata={"note": "صممها فريق M.A.M"})
        kg = db.query_knowledge_graph("M.A.M")
        assert len(kg["entities"]) >= 1 and len(kg["relations"]) >= 1

        hits = db.search_all_fts("فوتوشوب")
        assert len(hits["apps"]) >= 1 and hits["fts5_used"] is True
        assert len(db.search_all_fts("واردات مصر")["messages"]) >= 1

        ic = db.integrity_check()
        assert ic["ok"] is True and ic["stats"]["journal_mode"].lower() == "wal"
        bk = db.backup_db()
        assert bk["ok"] is True and Path(bk["path"]).exists() and bk["size_bytes"] > 0
    finally:
        db.close()
