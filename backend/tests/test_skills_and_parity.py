from __future__ import annotations

import asyncio
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from agent.cua import ComputerUseAgent
from agent.safety import DESTRUCTIVE_SKILLS, SafetyGate, requires_confirmation
from agent.skills import SkillRegistry
from config import SoonySettings
from logging_hub import EventHub
from router.llm_router import LLMRouter


def test_skill_registry_catalog_and_natural_matching() -> None:
    reg = SkillRegistry()
    assert reg.count == 173
    catalog = reg.list_catalog({"system.specs": 3})
    assert len(catalog) == 173
    specs_entry = next(item for item in catalog if item["id"] == "system.specs")
    assert specs_entry["runs"] == 3
    for entry in catalog:
        assert entry["id"] and entry["family"] and entry["title_ar"] and entry["description_ar"]

    assert reg.match_natural_goal("مواصفات جهازي") == ("system.specs", {})
    assert reg.match_natural_goal("البرامج المثبتة") == ("system.installed_apps", {})
    assert reg.match_natural_goal("خدمات الويندوز") == ("system.services_status", {})
    assert reg.match_natural_goal("البطارية كام") == ("system.battery", {})
    assert reg.match_natural_goal("مدة تشغيل الجهاز") == ("system.uptime", {})
    assert reg.match_natural_goal("اقفل الشاشة") == ("system.lock_screen", {})
    assert reg.match_natural_goal("النت شغال؟") == ("network.internet_check", {})
    assert reg.match_natural_goal("البورتات المفتوحة") == ("network.open_ports", {})
    assert reg.match_natural_goal("خلي الصوت 65") == ("volume.set", {"level": 65})
    assert reg.match_natural_goal("شغل الميديا") == ("media.play_pause", {})
    assert reg.match_natural_goal("رتب النوافذ") == ("window.arrange", {})
    assert reg.match_natural_goal("إيه النوافذ المفتوحة") == ("window.list_open", {})
    assert reg.match_natural_goal("ثبت النافذة يمين") == ("window.snap", {"side": "right"})
    assert reg.match_natural_goal("امسح الحافظة") == ("clipboard.clear", {})
    assert reg.match_natural_goal("أكتر برامج واخدة رام") == ("process.top_resources", {})
    assert reg.match_natural_goal("احسب 1500 * 1.14") == ("calc.evaluate", {"expr": "1500 * 1.14"})
    assert reg.match_natural_goal("الساعة العالمية") == ("tools.world_clock", {})
    assert reg.match_natural_goal("اعمل uuid") == ("tools.uuid_gen", {})
    assert reg.match_natural_goal("حول 100 km to mi") == ("tools.convert_units", {"expr": "100 km to mi"})
    assert reg.match_natural_goal("الفرق بين تاريخين 2026-01-01 2026-01-31") == ("tools.date_diff", {"date1": "2026-01-01", "date2": "2026-01-31"})
    assert reg.match_natural_goal("ابحث في يوتيوب عن قران") == ("web.youtube_search", {"query": "قران"})
    assert reg.match_natural_goal("كملي على اخر بحث")[0] == "document.continue"
    assert reg.match_natural_goal("كمل على ملف")[0] == "document.continue"
    assert reg.match_natural_goal("زودي صفحات على البحث")[0] == "document.continue"
    assert reg.match_natural_goal("continue research")[0] == "document.continue"
    assert reg.match_natural_goal("extend file")[0] == "document.continue"


def test_skill_execution_and_safety_gates(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from PIL import Image
    import pyperclip

    cfg = SoonySettings(outputs_dir=str(tmp_path), allowed_directories=[str(tmp_path)])
    reg = SkillRegistry()

    for sid in (
        "system.specs",
        "system.cpu",
        "system.memory",
        "system.time",
        "system.uptime",
        "process.top_resources",
        "network.internet_check",
    ):
        res = reg.execute(sid, {}, cfg)
        assert res["ok"] is True and res["text"]

    # Mock clipboard read & clear deterministically
    monkeypatch.setattr(pyperclip, "paste", lambda: "soony clipboard demo")
    monkeypatch.setattr(pyperclip, "copy", lambda _v: None)
    clip_res = reg.execute("clipboard.read", {}, cfg)
    assert clip_res["ok"] is True and "soony clipboard demo" in clip_res["text"]
    assert reg.execute("clipboard.clear", {}, cfg)["ok"] is True

    # Test files.create + files.info + files.overwrite + files.list in allowed tmp_path
    target = tmp_path / "hello.txt"
    create_res = reg.execute("files.create", {"path": str(target), "content": "hi"}, cfg)
    assert create_res["ok"] is True and target.read_text(encoding="utf-8") == "hi"
    assert reg.execute("files.info", {"path": str(target)}, cfg)["ok"] is True
    ov_res = reg.execute("files.overwrite", {"path": str(target), "content": "updated"}, cfg)
    assert ov_res["ok"] is True and target.read_text(encoding="utf-8") == "updated"
    list_res = reg.execute("files.list", {"path": str(tmp_path)}, cfg)
    assert list_res["ok"] is True and "hello.txt" in list_res["text"]

    # Test real Word document build + extract_text
    doc_res = reg.execute("document.build_docx", {"title": "تقرير تجريبي", "content": "مرحبا سوني"}, cfg)
    assert doc_res["ok"] is True and Path(doc_res["path"]).exists()
    ext_res = reg.execute("document.extract_text", {"path": doc_res["path"]}, cfg)
    assert ext_res["ok"] is True and "مرحبا سوني" in ext_res["text"]

    # Test image.fit + image.convert + image.compress
    src_img = tmp_path / "sample.png"
    Image.new("RGB", (200, 100), (10, 120, 220)).save(src_img)
    fit_res = reg.execute("image.fit", {"path": str(src_img), "size": "64x64"}, cfg)
    assert fit_res["ok"] is True and Path(fit_res["path"]).exists()
    conv_res = reg.execute("image.convert", {"path": str(src_img), "format": "webp"}, cfg)
    assert conv_res["ok"] is True and Path(conv_res["path"]).exists()
    comp_res = reg.execute("image.compress", {"path": str(src_img), "input": f"{src_img}|70"}, cfg)
    assert comp_res["ok"] is True and Path(comp_res["path"]).exists()

    # Window actions mocked cleanly without touching desktop windows
    monkeypatch.setattr("agent.skills._user32_window_action", lambda mode, q="": {"ok": True, "text": f"mock {mode}:{q}"})
    assert "mock minimize" in reg.execute("window.minimize", {}, cfg)["text"]
    assert "mock list_open" in reg.execute("window.list_open", {}, cfg)["text"]
    assert "mock snap:right" in reg.execute("window.snap", {"side": "right"}, cfg)["text"]

    # Smart developer tools & AST safety
    calc_ok = reg.execute("calc.evaluate", {"expr": "(100 + 50) * 2"}, cfg)
    assert calc_ok["ok"] is True and calc_ok["value"] == 300.0
    calc_bad = reg.execute("calc.evaluate", {"expr": "__import__('os').system('calc')"}, cfg)
    assert calc_bad["ok"] is False
    wc = reg.execute("text.word_count", {"text": "hello soony world"}, cfg)
    assert wc["ok"] is True and "3" in wc["text"]
    jf = reg.execute("text.json_format", {"text": '{"ok":true,"n":2}'}, cfg)
    assert jf["ok"] is True and '"n": 2' in jf["text"]
    h256 = reg.execute("text.hash_sha256", {"text": "soony"}, cfg)
    assert h256["ok"] is True and len(h256["hash"]) == 64
    pw = reg.execute("security.password_gen", {"length": 20}, cfg)
    assert pw["ok"] is True
    assert reg.execute("system.env_var", {"name": "MY_SECRET_API_KEY"}, cfg)["ok"] is False
    assert reg.execute("network.open_ports", {}, cfg)["ok"] is True
    assert reg.execute("files.recent_outputs", {}, cfg)["ok"] is True

    # Wave 10 tools & file zip/checksum skills
    assert reg.execute("tools.convert_units", {"expr": "100 km to mi"}, cfg)["value"] == pytest.approx(62.1371, rel=1e-3)
    assert reg.execute("tools.world_clock", {}, cfg)["ok"] is True
    b64_enc = reg.execute("tools.base64_codec", {"input": "encode|soony"}, cfg)
    assert b64_enc["ok"] and reg.execute("tools.base64_codec", {"input": f"decode|{b64_enc['text']}"}, cfg)["text"] == "soony"
    rx = reg.execute("tools.regex_test", {"input": r"\d+|a12b34"}, cfg)
    assert rx["ok"] and rx["matches"] == ["12", "34"]
    assert reg.execute("tools.uuid_gen", {}, cfg)["ok"] is True
    col = reg.execute("tools.color_convert", {"color": "#38bdf8"}, cfg)
    assert col["ok"] and "rgb(56, 189, 248)" in col["text"]
    zp = reg.execute("files.zip_folder", {"path": str(target)}, cfg)
    assert zp["ok"] and Path(zp["path"]).exists()
    target2 = tmp_path / "hello2.txt"
    target2.write_text("updated", encoding="utf-8")
    cmp_res = reg.execute("files.checksum_compare", {"file1": str(target), "file2": str(target2)}, cfg)
    assert cmp_res["ok"] and cmp_res["matched"] is True

    # Wave 11 skills (90 -> 100)
    assert reg.execute("system.installed_apps", {"query": "python"}, cfg)["ok"] is True
    assert reg.execute("system.services_status", {"query": ""}, cfg)["ok"] is True
    grep_res = reg.execute("files.search_inside", {"path": str(tmp_path), "query": "updated"}, cfg)
    assert grep_res["ok"] and grep_res["count"] >= 2
    csv_fp = tmp_path / "sample.csv"
    csv_fp.write_text("name,score\nAli,95\nSara,\n", encoding="utf-8")
    csv_res = reg.execute("files.csv_summary", {"path": str(csv_fp)}, cfg)
    assert csv_res["ok"] and csv_res["rows"] == 2 and csv_res["columns"] == ["name", "score"]
    dup_res = reg.execute("files.duplicate_finder", {"path": str(tmp_path)}, cfg)
    assert dup_res["ok"] and dup_res["duplicates"] >= 1
    dd = reg.execute("tools.date_diff", {"date1": "2026-01-01", "date2": "2026-01-15"}, cfg)
    assert dd["ok"] and dd["diff_days"] == 14
    ts_res = reg.execute("tools.timestamp_convert", {"value": "1700000000"}, cfg)
    assert ts_res["ok"] and ts_res["epoch"] == 1700000000
    import base64 as _b64
    hdr_b = _b64.urlsafe_b64encode(b'{"alg":"HS256"}').decode("ascii").rstrip("=")
    pay_b = _b64.urlsafe_b64encode(b'{"sub":"mohamed","role":"admin"}').decode("ascii").rstrip("=")
    jwt_res = reg.execute("tools.jwt_decode", {"token": f"{hdr_b}.{pay_b}.sig"}, cfg)
    assert jwt_res["ok"] and jwt_res["payload"]["sub"] == "mohamed"
    url_enc = reg.execute("tools.url_codec", {"input": "encode|مرحبا سوني"}, cfg)
    assert url_enc["ok"] and "%D9%85" in url_enc["text"]
    assert reg.execute("tools.url_codec", {"input": f"decode|{url_enc['text']}"}, cfg)["text"] == "مرحبا سوني"
    img_info = reg.execute("image.info", {"path": str(src_img)}, cfg)
    assert img_info["ok"] and img_info["width"] == 200 and img_info["height"] == 100

    # Safety gates for destructive skills
    for dsid in DESTRUCTIVE_SKILLS:
        need, _ = requires_confirmation("run_skill", {"skill_id": dsid, "args": {}}, cfg)
        assert need is True
    safe_need, _ = requires_confirmation("run_skill", {"skill_id": "system.specs", "args": {}}, cfg)
    assert safe_need is False


@pytest.mark.asyncio
async def test_cua_skill_denial_and_usage_callback(monkeypatch: pytest.MonkeyPatch) -> None:
    hub = EventHub()
    router = LLMRouter(hub)
    gate = SafetyGate(hub)
    recorded: list[str] = []
    agent = ComputerUseAgent(hub=hub, router=router, safety=gate, on_skill_used=recorded.append)
    cfg = SoonySettings()

    async def deny(*_a, **_kw) -> bool:
        return False

    monkeypatch.setattr(gate, "request_confirmation", deny)
    denied = await agent.execute_skill("system.shutdown", {"mode": "sleep"}, cfg)
    assert denied["ok"] is False and "رفض" in denied["text"]
    assert recorded == []

    allowed = await agent.execute_skill("system.specs", {}, cfg)
    assert allowed["ok"] is True
    assert recorded == ["system.specs"]


def test_parity_api_routes_and_mode_briefing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SOONY_DATA_DIR", str(tmp_path))
    import main as main_mod
    from config import SettingsManager
    from storage.db import SoonyDB

    test_mgr = SettingsManager(data_dir=tmp_path)
    test_hub = EventHub(log_dir=tmp_path / "logs")
    test_db = SoonyDB(tmp_path / "parity.db")

    monkeypatch.setattr(main_mod, "settings_mgr", test_mgr)
    monkeypatch.setattr(main_mod, "hub", test_hub)
    monkeypatch.setattr(main_mod, "db", test_db)
    monkeypatch.setattr(main_mod.cua_agent, "_on_skill_used", test_db.record_skill_usage)
    monkeypatch.setattr(main_mod.voice_mgr, "start", lambda loop: None)
    monkeypatch.setattr(main_mod.voice_mgr, "stop", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "start", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "stop", lambda: None)

    async def fake_gen(prompt: str, **_kw):
        return SimpleNamespace(text=f"RESULT:{prompt[:24]}")

    monkeypatch.setattr(main_mod.router, "generate", fake_gen)
    monkeypatch.setattr(main_mod, "get_active_window_info", lambda: ("chrome.exe", "Soony Repo - GitHub"))

    import pyperclip
    monkeypatch.setattr(pyperclip, "copy", lambda _v: None)

    with TestClient(main_mod.app) as client:
        sk = client.get("/skills?family=system&q=uptime").json()
        assert sk["total"] == 173
        assert any(s["id"] == "system.uptime" for s in sk["skills"])

        run_res = client.post("/skills/run", json={"skill_id": "system.specs", "args": {}}).json()
        assert run_res["ok"] is True
        assert test_db.get_skill_usage().get("system.specs", 0) >= 1

        # Analytics & Multi-Skill Workflows
        ana = client.get("/skills/analytics").json()
        assert ana["total_skills"] == 173 and ana["total_runs"] >= 1
        wfs = client.get("/workflows").json()
        assert len(wfs) >= 3
        wf_created = client.post(
            "/workflows",
            json={"name": "فحص سريع", "description": "تجربة", "steps": [{"skill_id": "system.time"}, {"skill_id": "tools.world_clock"}]},
        ).json()
        wf_run = client.post(f"/workflows/{wf_created['id']}/run").json()
        assert wf_run["ok"] is True and wf_run["count"] == 2
        adhoc = client.post("/skills/workflow", json={"steps": [{"skill_id": "calc.evaluate", "args": {"expr": "2+3"}}]}).json()
        assert adhoc["ok"] is True and adhoc["results"][0]["value"] == 5.0

        # Command Palette search includes workflows
        srch = client.get("/search?q=فحص").json()
        assert any(w["id"] == wf_created["id"] for w in srch["workflows"])

        # Smart Clipboard History CRUD & secret guard
        blocked = client.post("/clipboard/history", json={"content": "sk-proj-supersecret12345"}).json()
        assert blocked["blocked"] is True
        c1 = client.post("/clipboard/history", json={"content": "https://soony.local/docs", "source_app": "chrome.exe"}).json()
        assert c1["kind"] == "url"
        assert client.post(f"/clipboard/history/{c1['id']}/pin").json()["pinned"] == 1
        assert client.post(f"/clipboard/history/{c1['id']}/copy").json()["ok"] is True
        assert len(client.get("/clipboard/history?kind=url").json()) == 1
        client.delete("/clipboard/history?keep_pinned=true")
        assert len(client.get("/clipboard/history").json()) == 1

        assert client.post("/text/transform", json={"text": "   "}).status_code == 422
        tr = client.post("/text/transform", json={"text": "hello world", "action": "translate_ar"}).json()
        assert tr["result"].startswith("RESULT:")

        aff_post = client.post("/affordances", json={"process_name": "winword.exe"}).json()
        assert any("مستند" in s for s in aff_post["suggestions"])

        cur = client.get("/affordances/current").json()
        assert cur["is_browser"] is True
        assert any("PR" in s or "المشروع" in s for s in cur["suggestions"])

        test_mgr.update({"incognito": True})
        cur_inc = client.get("/affordances/current").json()
        assert cur_inc["incognito"] is True
        test_mgr.update({"incognito": False})

        # Routine mode briefing
        routines = client.get("/routines").json()
        rid = next(r["id"] for r in routines if "المذاكرة" in r["name"])
        test_db.create_task(title="مراجعة ملف الاختبارات", priority="high")
        act = client.post(f"/routines/{rid}/activate").json()
        assert act["ok"] is True
        assert act["briefing"]["routine_name"] == "وضع المذاكرة"
        assert act["briefing"]["open_tasks_count"] >= 1
    test_db.close()


def test_github_30_mega_skills_and_connected_accounts_hub(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import json
    import sqlite3
    from unittest.mock import MagicMock

    monkeypatch.setenv("SOONY_DATA_DIR", str(tmp_path))
    out_dir = tmp_path / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg = SoonySettings(
        outputs_dir=str(out_dir),
        allowed_directories=[str(tmp_path)],
        full_pc_control=False,
    )
    reg = SkillRegistry()
    assert reg.count == 173
    mega_specs = [s for s in reg._specs if s.id.startswith(("github_pack.", "accounts."))]
    assert len(mega_specs) == 33

    # Natural matching triggers for new mega-skills
    assert reg.match_natural_goal("ابحث في جيت هاب عن browser-use") == ("github_pack.github_search", {"query": "browser-use"})
    assert reg.match_natural_goal("arxiv search agentic rag") == ("github_pack.arxiv_search", {"query": "agentic rag"})
    assert reg.match_natural_goal("env doctor") == ("github_pack.env_doctor", {})
    assert reg.match_natural_goal("احفظ في الذاكرة باحب القهوة") == ("github_pack.mem0_save", {"input": "باحب القهوة"})

    # Destructive confirmation gates apply to external-write & code sandbox skills
    for risky_sid in ("accounts.gmail_send", "accounts.github_create_issue", "github_pack.python_sandbox", "github_pack.git_clone"):
        assert risky_sid in DESTRUCTIVE_SKILLS
        need, _ = requires_confirmation("run_skill", {"skill_id": risky_sid, "args": {}}, cfg)
        assert need is True

    # 1) MarkItDown CSV conversion + Code Metrics + Secret Scanner + Local RAG + SQLite + JSON->Excel + HTML Report + Prompt Architect + Env Doctor + Python Sandbox + Mem0
    proj = tmp_path / "proj"
    proj.mkdir()
    csv_f = proj / "table.csv"
    csv_f.write_text("name,score\nAli,95\nSara,98\n", encoding="utf-8")
    (proj / "app.py").write_text("def hello():\n    return 'soony-rag-match-token'\n", encoding="utf-8")
    (proj / "leak.env").write_text("OPENAI_KEY=sk-proj-abc12345678901234567890\n", encoding="utf-8")
    db_file = proj / "sample.db"
    c_db = sqlite3.connect(str(db_file))
    c_db.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, label TEXT)")
    c_db.execute("INSERT INTO items (label) VALUES ('soony_item')")
    c_db.commit()
    c_db.close()

    r_md = reg.execute("github_pack.markitdown_convert", {"path": str(csv_f)}, cfg)
    assert r_md["ok"] and "| name | score |" in r_md["text"] and Path(r_md["path"]).exists()

    r_met = reg.execute("github_pack.code_metrics", {"path": str(proj)}, cfg)
    assert r_met["ok"] and r_met["files"] >= 3 and r_met["loc"] >= 2

    r_sec = reg.execute("github_pack.secret_scanner", {"path": str(proj)}, cfg)
    assert r_sec["ok"] and r_sec["count"] >= 1
    assert "abc12345678901234567890" not in r_sec["text"]  # must be masked!

    r_rag = reg.execute("github_pack.local_rag_qa", {"input": f"{proj}|soony-rag-match-token"}, cfg)
    assert r_rag["ok"] and r_rag["count"] >= 1 and "app.py" in r_rag["text"]

    r_sql = reg.execute("github_pack.sqlite_query", {"input": f"{db_file}|SELECT label FROM items"}, cfg)
    assert r_sql["ok"] and "soony_item" in r_sql["text"]
    r_sql_bad = reg.execute("github_pack.sqlite_query", {"input": f"{db_file}|DROP TABLE items"}, cfg)
    assert r_sql_bad["ok"] is False

    r_xlsx = reg.execute("github_pack.json_to_csv_excel", {"input": json.dumps([{"city": "Cairo", "temp": 24}])}, cfg)
    assert r_xlsx["ok"] and Path(r_xlsx["path"]).suffix == ".xlsx" and Path(r_xlsx["path"]).exists()

    r_html = reg.execute("github_pack.interactive_html_report", {"input": "تقرير الأداء|كل شيء ممتاز"}, cfg)
    assert r_html["ok"] and Path(r_html["path"]).exists() and "تقرير الأداء" in Path(r_html["path"]).read_text(encoding="utf-8")

    r_prompt = reg.execute("github_pack.prompt_architect", {"goal": "بناء وكيل بحث"}, cfg)
    assert r_prompt["ok"] and "SYSTEM & TASK ARCHITECT PROMPT" in r_prompt["text"]

    r_doc = reg.execute("github_pack.env_doctor", {}, cfg)
    assert r_doc["ok"] and "python:" in r_doc["text"]

    r_py = reg.execute("github_pack.python_sandbox", {"code": "print(6 * 7)"}, cfg)
    assert r_py["ok"] and "42" in r_py["text"]

    r_ms = reg.execute("github_pack.mem0_save", {"input": "prefs|يفضل الشاي بالنعناع"}, cfg)
    assert r_ms["ok"]
    r_mr = reg.execute("github_pack.mem0_recall", {"query": "بالنعناع"}, cfg)
    assert r_mr["ok"] and "بالنعناع" in r_mr["text"]

    # 2) Mocked Web / GitHub / arXiv / Wikipedia / YouTube skills
    import agent.github_skills as gh_mod

    def fake_get(url: str, **kwargs):
        resp = MagicMock()
        resp.url = url
        resp.status_code = 200
        resp.raise_for_status = lambda: None
        if "r.jina.ai" in url:
            resp.text = "# Clean Page\n" + ("Extracted Jina content line. " * 5)
        elif "export.arxiv.org" in url:
            resp.content = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Agentic RAG</title><id>http://arxiv.org/abs/1</id><summary>Fast paper summary</summary><author><name>Doe</name></author></entry></feed>'
        elif "wikipedia.org" in url:
            resp.json = lambda: {"title": "Cairo", "extract": "Capital of Egypt", "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Cairo"}}}
        elif "api.github.com/search" in url:
            resp.json = lambda: {"items": [{"full_name": "microsoft/markitdown", "stargazers_count": 50000, "language": "Python", "description": "Convert docs to md", "html_url": "https://github.com/microsoft/markitdown"}]}
        elif "raw.githubusercontent.com" in url:
            resp.text = "# MarkItDown\nPython tool to convert files."
        elif "pypi.org" in url:
            resp.json = lambda: {"info": {"name": "fastapi", "version": "0.115.0", "summary": "FastAPI framework", "requires_python": ">=3.8", "home_page": "https://fastapi.tiangolo.com"}}
        elif "hnrss.org" in url or "rss" in url:
            resp.content = b"<rss><channel><item><title>AI News</title><link>https://example.com/1</link></item></channel></rss>"
        elif "youtube.com/oembed" in url:
            resp.json = lambda: {"title": "Soony Demo", "author_name": "SoonyDev"}
        elif "youtube.com/watch" in url:
            resp.text = '<html>"captionTracks":[{"baseUrl":"https://caption.local/tr"}]</html>'
        elif "caption.local" in url:
            resp.content = b"<transcript><text>Hello from transcript</text></transcript>"
        else:
            resp.text = '<html><body><h1>Site</h1><a href="/docs">Docs</a></body></html>'
        resp.content = getattr(resp, "content", resp.text.encode("utf-8"))
        return resp

    def fake_request(method: str, url: str, **_kw):
        resp = MagicMock()
        resp.status_code = 200
        resp.content = b'{"status":"ok"}'
        resp.text = '{"status":"ok"}'
        return resp

    monkeypatch.setattr(gh_mod.httpx, "get", fake_get)
    monkeypatch.setattr(gh_mod.httpx, "request", fake_request)

    assert "Clean Page" in reg.execute("github_pack.jina_read_url", {"url": "https://example.com"}, cfg)["text"]
    assert "Docs" in reg.execute("github_pack.web_sitemap_links", {"url": "https://example.com"}, cfg)["text"]
    assert "AI News" in reg.execute("github_pack.rss_feed_digest", {"url": "https://hnrss.org/frontpage"}, cfg)["text"]
    assert "Agentic RAG" in reg.execute("github_pack.arxiv_search", {"query": "rag"}, cfg)["text"]
    assert "Capital of Egypt" in reg.execute("github_pack.wiki_summary", {"topic": "Cairo"}, cfg)["text"]
    assert "microsoft/markitdown" in reg.execute("github_pack.github_search", {"query": "markitdown"}, cfg)["text"]
    assert "Convert docs" in reg.execute("github_pack.github_readme", {"repo": "microsoft/markitdown"}, cfg)["text"] or "MarkItDown" in reg.execute("github_pack.github_readme", {"repo": "microsoft/markitdown"}, cfg)["text"]
    assert "fastapi" in reg.execute("github_pack.pypi_npm_lookup", {"package": "fastapi"}, cfg)["text"]
    assert "HTTP 200" in reg.execute("github_pack.http_fetch", {"input": "GET|https://api.example.com/health"}, cfg)["text"]
    yt_res = reg.execute("github_pack.youtube_transcript", {"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}, cfg)
    assert yt_res["ok"] and "Soony Demo" in yt_res["text"] and "Hello from transcript" in yt_res["text"]

    # 3) Connected Accounts Hub: DPAPI encryption, API CRUD, browser session Chrome launch, prompt binding, & voice test
    import main as main_mod
    from config import SettingsManager
    from storage.db import SoonyDB
    from workspace.accounts_hub import decrypt_creds_dict, encrypt_creds_dict

    blob = encrypt_creds_dict({"token": "ghp_superSecret12345"})
    assert blob.startswith(("dpapi:", "b64:")) and "superSecret" not in blob
    assert decrypt_creds_dict(blob)["token"] == "ghp_superSecret12345"

    test_mgr = SettingsManager(data_dir=tmp_path)
    test_hub = EventHub(log_dir=tmp_path / "logs2")
    test_db = SoonyDB(tmp_path / "accts.db")

    monkeypatch.setattr(main_mod, "settings_mgr", test_mgr)
    monkeypatch.setattr(main_mod, "hub", test_hub)
    monkeypatch.setattr(main_mod, "db", test_db)
    monkeypatch.setattr(main_mod.voice_mgr, "start", lambda loop: None)
    monkeypatch.setattr(main_mod.voice_mgr, "stop", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "start", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "stop", lambda: None)

    spawned_chrome: list[list[str]] = []
    import workspace.accounts_hub as ah_mod

    monkeypatch.setattr(ah_mod.subprocess, "Popen", lambda cmd, **_kw: spawned_chrome.append(cmd))
    monkeypatch.setattr(ah_mod.os.path, "exists", lambda p: "chrome.exe" in p)
    monkeypatch.setattr(ah_mod.webbrowser, "open", lambda _u: None)

    spoken_calls: list[tuple[str, SoonySettings]] = []
    speak_result = True

    async def fake_speak(text: str, s: SoonySettings) -> bool:
        spoken_calls.append((text, s))
        if speak_result:
            main_mod.voice_mgr.tts.last_used_engine = "edge"
            main_mod.voice_mgr.tts.last_used_model = "ar-EG-SalmaNeural"
        else:
            main_mod.voice_mgr.tts.last_used_engine = ""
            main_mod.voice_mgr.tts.last_used_model = ""
        return bool(text) and speak_result

    monkeypatch.setattr(main_mod.voice_mgr.tts, "speak", fake_speak)

    with TestClient(main_mod.app) as client:
        cat = client.get("/accounts").json()
        assert cat["total"] == 16

        conn_res = client.post(
            "/accounts/connect",
            json={"provider": "github", "creds": {"username": "adel", "token": "ghp_secretToken9988"}},
        ).json()
        assert conn_res["ok"] is True

        cat2 = client.get("/accounts").json()
        gh_row = next(a for a in cat2["accounts"] if a["provider"] == "github")
        assert gh_row["connected"] is True
        assert "ghp_secretToken9988" not in json.dumps(cat2)
        assert gh_row["masked_fields"]["token"] == "ghp_...9988"

        # Router prompt sees connected account label without leaking token
        summary = main_mod._format_connected_accounts_summary()
        assert "GitHub" in summary and "ghp_secretToken9988" not in summary

        # 1-Click Browser session launches dedicated persistent Chrome profile
        b_res = client.post("/accounts/youtube/open-login").json()
        assert b_res["ok"] is True
        assert spawned_chrome and any("chrome_agent_profile" in arg for arg in spawned_chrome[0])

        # Live Voice Test endpoint
        tv = client.post("/audio/test-voice", json={"text": "أهلاً يا محمد!"}).json()
        assert (
            tv["ok"] is True
            and tv["voice"] == "Leda"
            and tv["style"] == "soft-lively"
            and tv["rate"] == "+6%"
            and tv["pitch"] == "+2Hz"
            and tv["engine_used"] == "edge"
            and tv["model_used"] == "ar-EG-SalmaNeural"
            and tv["text"] == "أهلاً يا محمد!"
        )
        tv2 = client.post("/audio/test-voice", json={"voice_style": "enthusiastic"}).json()
        assert (
            tv2["ok"] is True
            and tv2["style"] == "enthusiastic"
            and "..." not in tv2["text"]
            and "معاك وبسمعك وبفهمك" in tv2["text"]
            and tv2["text"].endswith("؟")
        )
        tv3 = client.post(
            "/audio/test-voice",
            json={"tts_rate": -5, "tts_pitch": "-4Hz", "gemini_tts_voice": "Sulafat"},
        ).json()
        assert (
            tv3["ok"] is True
            and tv3["voice"] == "Sulafat"
            and tv3["rate"] == "-5%"
            and tv3["pitch"] == "-4Hz"
            and spoken_calls[-1][1].tts_rate == "-5%"
            and spoken_calls[-1][1].tts_pitch == "-4Hz"
            and spoken_calls[-1][1].gemini_tts_voice == "Sulafat"
            and test_mgr.current.tts_rate == "+6%"
        )
        test_mgr.update({"user_name": "Mohamed"})
        tv_en = client.post("/audio/test-voice", json={}).json()
        assert "Mohamed" not in tv_en["text"] and "أهلاً يا محمد، أنا سوني!" in tv_en["text"]
        test_mgr.update({"user_name": "User"})
        tv_user = client.post("/audio/test-voice", json={}).json()
        assert "User" not in tv_user["text"] and "أهلاً يا صديقي، أنا سوني!" in tv_user["text"]
        speak_result = False
        tv_fail = client.post("/audio/test-voice", json={}).json()
        assert tv_fail["ok"] is False and tv_fail["engine_used"] == "" and tv_fail["model_used"] == ""
        speak_result = True
        test_mgr.update({"user_name": "باشمهندس محمد"})

        # Gender toggle pairing on PATCH /settings and /audio/test-voice (Leda <-> Achird, preserving explicit Puck)
        patched_male = client.patch("/settings", json={"voice_gender": "male"}).json()
        assert patched_male["voice_gender"] == "male"
        assert patched_male["gemini_tts_voice"] == "Achird"
        assert patched_male["tts_voice"] == "ar-EG-ShakirNeural"
        assert patched_male["piper_voice_id"] == "arabic-kareem"

        tv_male = client.post("/audio/test-voice", json={"voice_gender": "male"}).json()
        assert tv_male["ok"] is True and tv_male["voice"] == "Achird"
        assert "جاهز معاك وبسمعك وبفهمك" in tv_male["text"]

        patched_puck = client.patch("/settings", json={"voice_gender": "male", "gemini_tts_voice": "Puck"}).json()
        assert patched_puck["gemini_tts_voice"] == "Puck"
        tv_puck = client.post("/audio/test-voice", json={"voice_gender": "male", "gemini_tts_voice": "Puck"}).json()
        assert tv_puck["ok"] is True and tv_puck["voice"] == "Puck"

        patched_female = client.patch("/settings", json={"voice_gender": "female"}).json()
        assert patched_female["voice_gender"] == "female"
        assert patched_female["gemini_tts_voice"] == "Leda"
        assert patched_female["tts_voice"] == "ar-EG-SalmaNeural"
        assert patched_female["piper_voice_id"] == "arabic-female"
        tv_female = client.post("/audio/test-voice", json={"voice_gender": "female"}).json()
        assert tv_female["ok"] is True and tv_female["voice"] == "Leda"
        assert "أنا سوني! معاك وبسمعك وبفهمك" in tv_female["text"] and "جاهز معاك" not in tv_female["text"]

        # speech_pause_grace_sec PATCH /settings clamp [0.5, 4.5] & invalid rejection
        assert client.patch("/settings", json={"speech_pause_grace_sec": 0.1}).json()["speech_pause_grace_sec"] == 0.5
        assert client.patch("/settings", json={"speech_pause_grace_sec": 9.0}).json()["speech_pause_grace_sec"] == 4.5
        assert client.patch("/settings", json={"speech_pause_grace_sec": 2.6}).json()["speech_pause_grace_sec"] == 2.6
        assert client.patch("/settings", json={"speech_pause_grace_sec": True}).json()["speech_pause_grace_sec"] == 2.6
        assert client.patch("/settings", json={"speech_pause_grace_sec": "bad"}).json()["speech_pause_grace_sec"] == 2.6

        del_res = client.delete("/accounts/github").json()
        assert del_res["ok"] is True

        cam_devs = client.get("/camera/devices").json()
        assert "has_camera" in cam_devs and "devices" in cam_devs
    test_db.close()


def test_ai_image_code_and_game_control_skills(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("SOONY_DATA_DIR", str(tmp_path))
    out_dir = tmp_path / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg = SoonySettings(
        gemini_api_key="",
        outputs_dir=str(out_dir),
        allowed_directories=[str(tmp_path)],
        full_pc_control=False,
    )
    reg = SkillRegistry()
    assert reg.match_natural_goal("اعملي صورة لمدينة مستقبلية") == (
        "creative.generate_image",
        {"prompt": "لمدينة مستقبلية", "visible": True},
    )

    # AI Image generation offline procedural poster fallback writes rich (>30KB) PNG; strict mode rejects offline stub
    import agent.creative as creative_mod
    from agent.creative import _verify_image_file, generate_image_file
    from PIL import Image

    monkeypatch.setattr(creative_mod, "_fetch_gemini_image_bytes", lambda *_a, **_kw: asyncio.sleep(0, result=(None, "", "offline")))
    monkeypatch.setattr(creative_mod, "_fetch_pollinations_image_bytes", lambda *_a, **_kw: asyncio.sleep(0, result=(None, "offline")))
    monkeypatch.setattr(creative_mod, "_fetch_aihorde_image_bytes", lambda *_a, **_kw: asyncio.sleep(0, result=(None, "offline")))

    img_res = reg.execute("creative.generate_image", {"prompt": "Neon orange orb", "visible": False}, cfg)
    assert img_res["ok"] is True and Path(img_res["path"]).exists() and len(img_res["base64_png"]) > 100
    assert Path(img_res["path"]).stat().st_size > 30000
    assert _verify_image_file(Path(img_res["path"]), min_bytes=25000, min_dim=256) is True

    blank_png = tmp_path / "blank_stub.png"
    Image.new("RGB", (512, 512), (10, 10, 10)).save(blank_png)
    assert _verify_image_file(blank_png, min_bytes=25000, min_dim=256) is False

    # Offline strict mode (allow_local_fallback=False) must NOT fake ok=True
    strict_res = asyncio.run(
        generate_image_file(
            "Cyberpunk Cairo",
            cfg,
            open_visible=False,
            allow_local_fallback=False,
        )
    )
    assert strict_res["ok"] is False and strict_res["ai_generated"] is False and strict_res["path"] == ""

    # Code inspect + patch + search_repo + multi_edit + agent self-learning skills
    code_f = tmp_path / "demo_script.py"
    r_write = reg.execute("code.patch_file", {"input": f"write|{code_f}|def greet():\n    return 'hi'\n"}, cfg)
    assert r_write["ok"] is True and code_f.exists()
    r_insp = reg.execute("code.inspect_file", {"path": str(code_f)}, cfg)
    assert r_insp["ok"] is True and "def greet()" in r_insp["text"] and r_insp["symbols"] == 1
    r_patch = reg.execute("code.patch_file", {"input": f"{code_f}|'hi'|'hello team M.A.M'"}, cfg)
    assert r_patch["ok"] is True and "hello team M.A.M" in code_f.read_text(encoding="utf-8")

    r_srch = reg.execute("code.search_repo", {"path": str(tmp_path), "query": "hello team M.A.M"}, cfg)
    assert r_srch["ok"] is True and r_srch["count"] >= 1
    r_me = reg.execute(
        "code.multi_edit",
        {"edits": [{"path": str(code_f), "old": "hello team M.A.M", "new": "hello M.A.M v2"}]},
        cfg,
    )
    assert r_me["ok"] is True and "hello M.A.M v2" in code_f.read_text(encoding="utf-8")

    ls_res = reg.execute(
        "agent.learn_skill",
        {
            "name": "ساعة النظام السريعة",
            "kind": "workflow",
            "trigger_patterns": ["وقت سريع"],
            "definition": [{"skill_id": "system.time", "args": {}}],
        },
        cfg,
    )
    assert ls_res["ok"] is True
    assert reg.execute("agent.list_learned_skills", {}, cfg)["ok"] is True
    assert reg.execute("agent.run_learned_skill", {"skill_id": ls_res["skill_id"]}, cfg)["ok"] is True
    assert reg.execute("agent.self_reflect", {"goal": "test reflection", "succeeded": True}, cfg)["ok"] is True

    # DirectInput Game / System controls (mocked hardware input calls)
    import agent.cua as cua_mod

    monkeypatch.setattr(cua_mod, "sendinput_key_hold_sync", lambda k, d: k == "w" and d > 0)
    monkeypatch.setattr(cua_mod, "sendinput_mouse_rel_sync", lambda dx, dy: dx == 120 and dy == -20)
    assert reg.execute("system.game_control", {"input": "hold|w|0.5"}, cfg)["ok"] is True
    assert reg.execute("system.game_control", {"input": "move|120|-20"}, cfg)["ok"] is True

    # Round 3 natural triggers & DB/System skills
    assert reg.match_natural_goal("وطي الصوت خليه 20%") == ("volume.set", {"level": 20})
    ram_match = reg.match_natural_goal("ايه اللي شغال وبيسحب من الرامات دلوقتي")
    assert ram_match and ram_match[0] == "system.ram_processes"
    w_match = reg.match_natural_goal("درجة الحرارة النهارده كام في الاسكندرية")
    assert w_match and w_match[0] == "system.weather"

    assert reg.execute("db.health_check", {}, cfg)["ok"] is True
    assert reg.execute("db.backup", {}, cfg)["ok"] is True
    assert reg.execute("db.search", {"query": "وقت سريع"}, cfg)["ok"] is True
    ram_res = reg.execute("system.ram_processes", {}, cfg)
    assert ram_res["ok"] is True and len(ram_res.get("top_processes", [])) >= 1


def test_round4_tts_human_media_cloud_learning_and_routes(tmp_path: Path, monkeypatch) -> None:
    """Verifies Round 4 fixes: zero spoken AI instructions, Fitts mouse simulation, Arabic/multi-clause image+video routing, unified DB sync_outbox, >=60m daily GitHub self-trainer, and /media/file."""
    from fastapi.testclient import TestClient

    import agent.human_input as hi
    import audio.tts as tts_mod
    import main as main_mod
    from agent.cua import ComputerUseAgent
    from agent.reasoning import decompose_detailed_goal
    from agent.self_trainer import SelfTrainer
    from audio.tts import _strip_ai_instructions_for_speech, clean_text_for_tts
    from config import SoonySettings
    from logging_hub import EventHub
    from router.llm_router import LLMRouter, strip_leaked_ai_instructions
    from storage.cloud_sync import CloudSyncManager
    from storage.db import SoonyDB

    # 1. Zero AI instructions ever spoken aloud or returned
    leaked_sample = (
        "[ACTIVE TURN LOCK] (HIGHEST PRIORITY): رسالة تستوجب العربية.\n"
        "CRITICAL VOICE RULES:\n"
        "1. Read aloud ONLY the exact Arabic text verbatim.\n"
        "Audio performance direction (Arabic): warm gentle whisper.\n"
        "أهلاً يا محمد، خلصتلك الصورة! <<EXEC_GOAL>>{\"goal\": \"open img\"}<</EXEC_GOAL>>"
    )
    cleaned_tts = clean_text_for_tts(leaked_sample)
    assert "CRITICAL VOICE RULES" not in cleaned_tts
    assert "ACTIVE TURN LOCK" not in cleaned_tts
    assert "Audio performance direction" not in cleaned_tts
    assert "EXEC_GOAL" not in cleaned_tts
    assert "أهلاً يا محمد" in cleaned_tts
    assert _strip_ai_instructions_for_speech("[System Override]\nVOICE CARD: Arabic woman") == ""
    assert "CRITICAL VOICE RULES" not in strip_leaked_ai_instructions(leaked_sample, strip_exec_tags=True)

    # Verify Arabic TTS puts dedicated Gemini TTS models FIRST (gemini-3.8-flash-lite-tts #1 ~2.3s)
    # and falls back to Gemini Live Native Audio (with acting system_instruction + leak guard)
    src_tts = Path(tts_mod.__file__).read_text(encoding="utf-8")
    idx_live = src_tts.index("_speak_streamed_live_gemini(")
    idx_gem = src_tts.index("_speak_streamed_gemini(")
    assert idx_gem < idx_live
    assert "_detect_spoken_instruction_leak" in src_tts

    # 2. Human-like Fitts's Law / Bezier mouse & drag/scroll simulation
    pts = hi.bezier_mouse_path(100, 100, 600, 420, steps=24, seed=42)
    assert len(pts) >= 20 and pts[-1] == (600, 420)
    assert any(abs(p[0] - 100) > 10 and abs(p[1] - 100) > 10 for p in pts[1:-1])

    # 3. Arabic & multi-clause image/video detection & planning
    det_vid = decompose_detailed_goal("اعملي فيديو عن الفضاء وبعدين افتحه")
    assert det_vid["is_video_gen"] is True and det_vid["is_multi_clause"] is True
    det_img = decompose_detailed_goal("عايز صورة لقطة بتلعب في حديقة")
    assert det_img["is_image_gen"] is True

    reg = SkillRegistry()
    assert reg.match_natural_goal("اعمليلي صورة عن الاهرامات")[0] == "creative.generate_image"
    vid_m = reg.match_natural_goal("اعملي فيديو عن الفضاء وافتحه")
    assert vid_m is not None and vid_m[0] == "creative.generate_video" and vid_m[1]["visible"] is True

    # Ensure CUA no longer blocks multi-clause video generation
    agent_plan_vid = ComputerUseAgent._synthesize_deterministic_multi_clause_plan(
        None, "اعملي فيديو عن الفضاء وبعدين افتحه", det_vid
    )
    assert agent_plan_vid and agent_plan_vid[0]["action"] == "generate_video"
    agent_plan_img = ComputerUseAgent._synthesize_deterministic_multi_clause_plan(
        None, "عايز صورة لقطة في الفضاء", det_img
    )
    assert agent_plan_img and agent_plan_img[0]["action"] == "generate_image"

    # 4. Unified DB sync_outbox + self_directives + learned_repos + >=60m daily study session
    db_a = SoonyDB(tmp_path / "instance_a.db")
    db_b = SoonyDB(tmp_path / "instance_b.db")
    try:
        db_a.add_message("s1", "user", "اهلا يا سوني")
        db_a.upsert_user_preference("favorite_editor", "vscode", category="tools")
        db_a.add_self_directive(
            "تحقق من المخرجات",
            "تأكد دائماً من وجود الملف الفعلي قبل تأكيد الإنشاء للمستخدم.",
            source_repo="soony/core",
        )
        db_a.upsert_learned_repo("browser-use/browser-use", "https://github.com/browser-use/browser-use", stars=50000)
        sess = db_a.get_or_create_daily_study_session()
        assert float(sess["target_seconds"]) >= 3600.0
        stats = db_a.get_sync_stats()
        assert stats["pending_count"] >= 4 and stats["device_id"]

        snap_a = db_a.export_sync_snapshot()
        merge_res = db_b.apply_remote_snapshot(snap_a)
        assert merge_res["applied"] >= 2
        assert any("soony/core" in d.get("source_repo", "") for d in db_b.list_self_directives())

        # Unconfigured CloudSyncManager must NEVER fake remote success
        cfg_local = SoonySettings(outputs_dir=str(tmp_path / "outputs"), allowed_directories=[str(tmp_path)])
        cs = CloudSyncManager(db=db_a, settings=cfg_local)
        sync_out = asyncio.run(cs.sync_pending())
        assert sync_out["ok"] is False and sync_out["configured"] is False
        assert sync_out["status"] == "queued_locally_needs_online_config"

        # 5. Autonomous GitHub self-trainer cycle with mocked GitHub API + safe zip/readme
        import agent.self_trainer as st_mod

        monkeypatch.setattr(
            st_mod,
            "search_github_repositories",
            lambda _q, **_kw: asyncio.sleep(0, result=[
                {
                    "full_name": "demo-org/soony-agent-patterns",
                    "url": "https://github.com/demo-org/soony-agent-patterns",
                    "description": "Autonomous python agent workflow toolkit",
                    "stars": 4200,
                    "language": "Python",
                    "default_branch": "main",
                    "topics": ["agent", "python"],
                    "size_kb": 120,
                }
            ]),
        )
        monkeypatch.setattr(
            st_mod,
            "fetch_repo_readme_and_meta",
            lambda _fn, **_kw: asyncio.sleep(0, result="# Agent Patterns\nDivide complex tasks into verifiable steps."),
        )
        monkeypatch.setattr(
            st_mod,
            "download_repo_safely",
            lambda fn, root, **_kw: asyncio.sleep(0, result={"ok": True, "local_path": str(Path(root) / fn.replace("/", "__"))}),
        )
        trainer = SelfTrainer(db=db_a, settings_mgr=type("SM", (), {"current": cfg_local})(), hub=EventHub())
        rep = asyncio.run(trainer.run_study_cycle(topic="autonomous python agents", max_seconds=10.0, min_study_credit_sec=2.5))
        assert rep["ok"] is True and rep["repos_downloaded"] == 1 and rep["directives_added"] >= 1
        assert trainer.status()["target_minutes"] >= 60

        # Router injects self_directives cleanly
        rtr = LLMRouter(EventHub())
        rtr.bind_self_directives_provider(lambda: "- قاعدة ذاتية مخصصة لاختبار التوجيه")
        assert "قاعدة ذاتية مخصصة" in rtr._get_self_directives_text()
    finally:
        db_a.close()
        db_b.close()


def test_instabox_account_catalog_verification_and_skills(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import workspace.accounts_hub as ah
    from agent.skills import SkillRegistry
    from config import SoonySettings
    from storage.db import SoonyDB

    db = SoonyDB(tmp_path / "instabox_test.db")
    try:
        catalog = ah.list_accounts_public(db)
        ib = next(item for item in catalog if item["provider"] == "instabox")
        assert ib["display_name"] == "InstaBox"
        assert ib["category"] == "developer"
        assert ib["connected"] is False

        ah.connect_account("instabox", {"api_key": "ibk_dummy_test_123456"}, db)

        class _FakeResp:
            def __init__(self, status_code: int, payload: dict) -> None:
                self.status_code = status_code
                self._payload = payload
                self.content = b"{}"
                self.text = "{}"

            def json(self) -> dict:
                return self._payload

        class _FakeAsyncClient:
            def __init__(self, **_kw) -> None:
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_a):
                return False

            async def get(self, url: str, headers: dict | None = None):
                assert headers and headers.get("X-API-Key") == "ibk_dummy_test_123456"
                return _FakeResp(
                    200,
                    {
                        "machines": [
                            {
                                "id": "m_test123",
                                "name": "box-test",
                                "state": "running",
                                "spec": {"vcpus": 4, "memMiB": 8192},
                            }
                        ]
                    },
                )

            async def post(self, url: str, headers: dict | None = None, json: dict | None = None):
                assert headers and headers.get("X-API-Key") == "ibk_dummy_test_123456"
                if url.endswith("/exec"):
                    assert json and json.get("cmd") == "echo ok"
                    return _FakeResp(200, {"stdout": "ok\n", "stderr": "", "exitCode": 0})
                return _FakeResp(201, {"machine": {"id": "m_new", "name": "soony-box"}})

        monkeypatch.setattr(ah.httpx, "AsyncClient", _FakeAsyncClient)

        cfg = SoonySettings(outputs_dir=str(tmp_path), allowed_directories=[str(tmp_path)])
        monkeypatch.setenv("SOONY_DATA_DIR", str(tmp_path))

        ver = asyncio.run(ah.verify_connected_account("instabox", db, cfg))
        assert ver["ok"] is True and "1 صندوق" in ver["detail"]

        boxes = asyncio.run(ah.execute_account_action("instabox", "list_boxes", {}, db, cfg))
        assert boxes["ok"] is True and "box-test" in boxes["text"] and "4 vCPU" in boxes["text"]

        ex = asyncio.run(ah.execute_account_action("instabox", "exec", {"box": "box-test", "cmd": "echo ok"}, db, cfg))
        assert ex["ok"] is True and "ok" in ex["stdout"]

        reg = SkillRegistry()
        assert reg.match_natural_goal("هات صناديق انستابوكس")[0] == "accounts.instabox_boxes"
        assert reg.match_natural_goal("شغل على انستابوكس pytest -q") == ("accounts.instabox_exec", {"cmd": "pytest -q"})
    finally:
        db.close()


def test_round5_license_lock_religious_knowledge_and_updates(tmp_path: Path, monkeypatch) -> None:
    import main as main_mod
    from agent.religious_knowledge import get_religious_seed_entries, lookup_religious_knowledge
    from agent.skills import SkillRegistry
    from storage.db import SoonyDB

    # 1. 100-code license seeding (50 standard + 50 cloud_online), 1-IP binding & cross-instance sync
    db_a = SoonyDB(tmp_path / "lic_a.db")
    db_b = SoonyDB(tmp_path / "lic_b.db")
    try:
        db_a.ensure_license_codes_seeded(100)
        codes_a = db_a.list_license_codes(include_codes=True)
        assert len(codes_a) == 100
        code_strs = [str(c.get("code") or "") for c in codes_a]
        assert len(set(code_strs)) == 100
        assert all(re.fullmatch(r"[A-Z0-9]{8}", c) for c in code_strs)
        assert sum(1 for c in codes_a if c.get("tier") == "standard") == 0
        assert sum(1 for c in codes_a if c.get("tier") == "cloud_online") == 100
        assert codes_a[0].get("tier") == "cloud_online"
        assert codes_a[-1].get("tier") == "cloud_online"

        code0 = code_strs[0]
        res_ok = db_a.activate_license_code(code0, client_ip="192.168.1.10", current_version="1.4.17")
        assert res_ok["ok"] is True and res_ok["activated"] is True and res_ok["bound_ip"] == "192.168.1.10"

        # Same IP verification succeeds idempotently and survives version upgrade seamlessly
        res_same = db_a.activate_license_code(code0, client_ip="192.168.1.10", current_version=main_mod.SOONY_APP_VERSION)
        assert res_same["ok"] is True and res_same["activated"] is True
        st_upgraded = db_a.get_license_status(current_version=main_mod.SOONY_APP_VERSION, client_ip="192.168.1.10")
        assert st_upgraded["activated"] is True and st_upgraded["activated_version"] == main_mod.SOONY_APP_VERSION
        assert st_upgraded["total_codes"] == 100 and st_upgraded["standard_codes"] == 0 and st_upgraded["online_codes"] == 100

        # Cross-instance sync transfers bound_ip enforcement to peer instance db_b
        snap = db_a.export_sync_snapshot()
        db_b.apply_remote_snapshot(snap)

        # 2. Safe 3-strike IP mismatch escalation on db_b (Attempt 1 -> 2 -> 3 app-only lock)
        att1 = db_b.activate_license_code(code0, client_ip="10.0.0.99", current_version=main_mod.SOONY_APP_VERSION)
        assert att1["ok"] is False and att1["error_code"] == "ip_mismatch" and att1["attempt"] == 1 and att1["locked"] is False
        assert "IP تاني" in att1["message"]

        att2 = db_b.activate_license_code(code0, client_ip="10.0.0.99", current_version=main_mod.SOONY_APP_VERSION)
        assert att2["ok"] is False and att2["error_code"] == "contact_author" and att2["attempt"] == 2
        assert att2.get("whatsapp") == "@mo7amed3dl" and "@mo7amed3dl" in att2["message"] and att2["locked"] is False

        att3 = db_b.activate_license_code(code0, client_ip="10.0.0.99", current_version=main_mod.SOONY_APP_VERSION)
        assert att3["ok"] is False and att3["error_code"] == "app_locked_violation" and att3["attempt"] >= 3
        assert att3["locked"] is True and att3["app_locked"] is True and att3.get("whatsapp") == "@mo7amed3dl"
        assert "قفل وإيقاف تطبيق سوني" in att3["message"]
        assert db_b.is_app_locked() is True

        # 3. Verified expanded Islamic knowledge corpus (>=80 entries) + Egyptian colloquial queries
        assert len(get_religious_seed_entries()) >= 80
        q_quran = lookup_religious_knowledge("ما تفسير وفضل آية الكرسي")
        assert q_quran["matched"] is True and "quran" in q_quran["categories"]
        q_azkar = lookup_religious_knowledge("اذكار الصباح كاملة")
        assert q_azkar["matched"] is True and "azkar" in q_azkar["categories"]
        q_hadith = lookup_religious_knowledge("حديث عن بر الوالدين")
        assert q_hadith["matched"] is True and "hadith" in q_hadith["categories"]
        q_fiqh = lookup_religious_knowledge("شروط وفروض الوضوء")
        assert q_fiqh["matched"] is True and "fiqh" in q_fiqh["categories"]
        q_seerah = lookup_religious_knowledge("غزوة بدر والسيرة النبوية")
        assert q_seerah["matched"] is True and "seerah" in q_seerah["categories"]
        for eg_q in (
            "إزاي أصلي استخارة",
            "إيه اللي بيفسد الصيام",
            "عايز دعاء للهم والضيق",
            "كام نصاب زكاة الدهب",
            "إيه نواقض الوضوء",
            "فضل قراءة سورة الكهف يوم الجمعة",
        ):
            eg_res = lookup_religious_knowledge(eg_q)
            assert eg_res["matched"] is True and eg_res["items"], f"Failed religious query: {eg_q}"
        q_non_rel = lookup_religious_knowledge("اكتب سكريبت بايثون لفرز الملفات")
        assert q_non_rel["matched"] is False

        # 4. Seeded religious memories use tier="archive" and never crowd non-religious /chat prompts
        seeded_cnt = db_a.seed_religious_memories_once()
        assert seeded_cnt >= 80
        assert db_a.seed_religious_memories_once() == 0
        arch_mems = db_a.list_memories(tier="archive", limit=200)
        assert len(arch_mems) >= 80 and all(m["tier"] == "archive" and m["category"] == "religion" for m in arch_mems)

        db_a.add_memory("يفضل المستخدم لغة Python دائماً", tier="core", category="explicit")
        captured_mem_kwargs: list[list[dict[str, Any]]] = []

        class _StubReply:
            text = "إليك شرح async في Python."
            model_used = "stub-fast"
            provider = "stub"
            speed_tier = "fast"
            latency_ms = 12.0

        async def _fake_generate(*_args, **kwargs):
            captured_mem_kwargs.append(list(kwargs.get("memories") or []))
            return _StubReply()

        monkeypatch.setattr(main_mod, "db", db_a)
        monkeypatch.setattr(main_mod, "_export_license_codes_to_file", lambda _codes=None: tmp_path / "license_codes_100.txt")
        monkeypatch.setattr(main_mod.settings_mgr.current, "auto_memory_extraction", False)
        monkeypatch.setattr(main_mod.router, "generate", _fake_generate)

        # 5. Skills 173 & Round 5 FastAPI routes + mocked /app/check-updates
        cfg_r5 = SoonySettings(outputs_dir=str(tmp_path / "outputs"), allowed_directories=[str(tmp_path)])
        reg = SkillRegistry()
        assert reg.count == 173
        assert reg.match_natural_goal("ما فضل آية الكرسي")[0] == "religion.ask"
        assert reg.match_natural_goal("اذكار الصباح")[0] == "religion.azkar"
        assert reg.match_natural_goal("حالة التفعيل")[0] == "license.status"
        assert reg.match_natural_goal("هات صناديق انستابوكس")[0] == "accounts.instabox_boxes"
        assert reg.match_natural_goal("شغل على انستابوكس echo hi") == ("accounts.instabox_exec", {"cmd": "echo hi"})

        assert reg.execute("religion.ask", {"query": "آية الكرسي"}, cfg_r5)["ok"] is True
        assert reg.execute("religion.azkar", {"topic": "الصباح"}, cfg_r5)["ok"] is True
        assert reg.execute("license.status", {}, cfg_r5)["ok"] is True

        class _FakeResp:
            status_code = 200

            @staticmethod
            def json():
                return {
                    "tag_name": f"v{main_mod.SOONY_APP_VERSION}",
                    "html_url": f"https://github.com/Mohamedadel2008/soony/releases/tag/v{main_mod.SOONY_APP_VERSION}",
                }

        class _FakeAsyncClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def get(self, *_args, **_kwargs):
                return _FakeResp()

        monkeypatch.setattr(main_mod.httpx, "AsyncClient", _FakeAsyncClient)

        with TestClient(main_mod.app) as client:
            chat_r = client.post("/chat", json={"prompt": "اشرحلي async في بايثون", "disable_screen": True})
            assert chat_r.status_code == 200
            assert captured_mem_kwargs
            injected = captured_mem_kwargs[-1]
            assert any("Python" in str(m.get("content") or "") for m in injected)
            assert all(m.get("tier") != "archive" and m.get("category") != "religion" for m in injected)

            lic_st = client.get("/license/status", params={"client_ip": "192.168.1.10"})
            assert lic_st.status_code == 200
            lic_j = lic_st.json()
            assert lic_j["total_codes"] == 100 and lic_j["standard_codes"] == 0 and lic_j["online_codes"] == 100
            assert lic_j["activated"] is True

            lic_codes = client.get("/license/codes", params={"export": True})
            assert lic_codes.status_code == 200 and lic_codes.json()["total"] == 100

            rel_s = client.get("/religion/search", params={"q": "آية الكرسي"})
            assert rel_s.status_code == 200 and rel_s.json()["matched"] is True

            rel_a = client.post("/religion/ask", json={"q": "أذكار الصباح"})
            assert rel_a.status_code == 200 and rel_a.json()["ok"] is True and rel_a.json()["matched"] is True
            assert rel_a.json()["answer"].strip() != ""

            upd_r = client.get("/app/check-updates")
            assert upd_r.status_code == 200
            upd_j = upd_r.json()
            assert upd_j["current_version"] == main_mod.SOONY_APP_VERSION
            assert upd_j["update_available"] is False and "releases" in upd_j["release_url"]

            # Locked app blocks /chat and /agent/run cleanly with HTTP 403
            monkeypatch.setattr(main_mod, "db", db_b)
            locked_chat = client.post("/chat", json={"prompt": "اهلا", "disable_screen": True})
            assert locked_chat.status_code == 403
            assert locked_chat.json()["detail"]["error"] == "app_locked"
            assert locked_chat.json()["detail"]["locked"] is True
            assert locked_chat.json()["detail"]["whatsapp"] == "@mo7amed3dl"

            locked_agent = client.post("/agent/run", json={"goal": "افتح النوتباد", "confirm": True})
            assert locked_agent.status_code == 403
            assert locked_agent.json()["detail"]["error"] == "app_locked"
    finally:
        db_a.close()
        db_b.close()


def test_v1415_online_cloud_code_binding_and_gitignore_safety(tmp_path: Path, monkeypatch) -> None:
    import subprocess
    from config import get_repo_root
    from storage import cloud_sync as cs_mod
    from storage.db import SoonyDB

    db = SoonyDB(tmp_path / "cloud_lic.db")
    try:
        codes = db.list_license_codes(include_codes=True)
        online_codes = [c for c in codes if c.get("tier") == "cloud_online"]
        assert len(online_codes) == 100
        cloud_code = str(online_codes[0]["code"])

        # Remote online binding already claimed by another IP blocks activation on attempt 1
        monkeypatch.setattr(
            cs_mod,
            "remote_license_binding_lookup",
            lambda code, settings=None: {"code": code, "bound_ip": "203.0.113.5", "bound_device_id": "other-dev", "status": "bound"},
        )
        pushed: list[dict[str, Any]] = []
        monkeypatch.setattr(cs_mod, "remote_license_binding_push", lambda payload, settings=None: pushed.append(payload) or True)

        blocked = db.activate_license_code(cloud_code, client_ip="192.168.1.50", current_version="1.4.15")
        assert blocked["ok"] is False and blocked["attempt"] == 1 and blocked["error_code"] == "ip_mismatch"
        assert pushed == []

        # Free remote binding activates locally and pushes binding payload to online DB helper
        free_code = str(online_codes[1]["code"])
        monkeypatch.setattr(cs_mod, "remote_license_binding_lookup", lambda code, settings=None: {})
        ok_res = db.activate_license_code(free_code, client_ip="192.168.1.50", current_version="1.4.15")
        assert ok_res["ok"] is True and ok_res["tier"] == "cloud_online" and ok_res["bound_ip"] == "192.168.1.50"
        assert len(pushed) == 1 and pushed[0]["code"] == free_code and pushed[0]["bound_ip"] == "192.168.1.50"
    finally:
        db.close()

    # Plaintext license exports must NEVER be staged or tracked in git
    repo_root = get_repo_root()
    if (repo_root / ".git").exists():
        tracked = subprocess.run(
            ["git", "-C", str(repo_root), "ls-files", "--cached", "data/license_codes_*.txt"],
            capture_output=True,
            text=True,
        )
        assert tracked.stdout.strip() == ""
        codes_file = repo_root / "data" / "license_codes_100.txt"
        if codes_file.is_file():
            found = re.findall(r"\b[A-Z0-9]{8}\b", codes_file.read_text(encoding="utf-8"))
            assert len(set(found)) == 100


@pytest.mark.no_auto_auth
def test_v1416_document_continue_skill_and_outputs_api(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import docx
    import main as main_mod
    from config import SettingsManager
    from storage.db import SoonyDB

    monkeypatch.setenv("SOONY_DATA_DIR", str(tmp_path))
    out_dir = tmp_path / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)

    # Create sample generated documents (.md, .txt, .docx)
    md_file = out_dir / "ai_egypt_2026.md"
    md_file.write_text(
        "# الذكاء الاصطناعي في مصر\n\n"
        "## الفصل 1: الإطار العام\n\n"
        "محتوى أصلي متماسك حول البنية التحتية الرقمية.\n\n"
        "## الخاتمة\n\n"
        "خلاصة الدراسة.\n",
        encoding="utf-8",
    )
    txt_file = out_dir / "notes_brief.txt"
    txt_file.write_text("ملخص تنفيذي قصير.\n", encoding="utf-8")

    docx_file = out_dir / "clean_energy_study.docx"
    d = docx.Document()
    d.add_heading("دراسة الطاقة المتجددة", level=0)
    d.add_heading("الفصل 1: الطاقة الشمسية", level=1)
    d.add_paragraph("تحليل قدرات المحطات الشمسية في بنبان.")
    d.save(str(docx_file))

    test_mgr = SettingsManager(data_dir=tmp_path)
    test_mgr.update({"outputs_dir": str(out_dir), "allowed_directories": [str(tmp_path)]})
    test_hub = EventHub(log_dir=tmp_path / "logs")
    test_db = SoonyDB(tmp_path / "outputs_api.db")

    monkeypatch.setattr(main_mod, "settings_mgr", test_mgr)
    monkeypatch.setattr(main_mod, "hub", test_hub)
    monkeypatch.setattr(main_mod, "db", test_db)
    monkeypatch.setattr(main_mod.voice_mgr, "db", test_db)
    monkeypatch.setattr(main_mod.voice_mgr, "settings_mgr", test_mgr)
    monkeypatch.setattr(main_mod.voice_mgr, "start", lambda loop: None)
    monkeypatch.setattr(main_mod.voice_mgr, "stop", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "start", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "stop", lambda: None)

    recorded_goals: list[str] = []

    async def fake_execute_goal(goal: str, _cfg) -> dict[str, Any]:
        recorded_goals.append(goal)
        return {"ok": True, "output_path": str(md_file), "message": "تم الاستكمال"}

    monkeypatch.setattr(main_mod.cua_agent, "execute_goal", fake_execute_goal)
    token = str(getattr(main_mod.app.state, "api_token", "") or "")
    assert len(token) >= 32

    try:
        with TestClient(main_mod.app) as client:
            # 1. Auth enforcement on /outputs/documents & /outputs/continue
            unauth = client.get("/outputs/documents")
            assert unauth.status_code == 401
            unauth_post = client.post("/outputs/continue", json={"path": str(md_file), "extend_pages": 25})
            assert unauth_post.status_code == 401

            hdrs = {"X-Soony-Token": token}
            docs_resp = client.get("/outputs/documents", headers=hdrs)
            assert docs_resp.status_code == 200
            docs_data = docs_resp.json()
            assert docs_data["ok"] is True and docs_data["total"] == 3
            by_name = {item["name"]: item for item in docs_data["documents"]}
            assert set(by_name) == {"ai_egypt_2026.md", "notes_brief.txt", "clean_energy_study.docx"}
            for item in by_name.values():
                for key in ("name", "path", "ext", "size_kb", "estimated_pages", "mtime"):
                    assert key in item
                assert item["estimated_pages"] >= 1
                assert item["size_kb"] > 0

            docx_only = client.get("/outputs/documents?ext=docx", headers=hdrs).json()
            assert docx_only["total"] == 1 and docx_only["documents"][0]["ext"] == ".docx"

            cont_resp = client.post(
                "/outputs/continue",
                headers=hdrs,
                json={"path": str(docx_file), "extend_pages": 30, "instruction": "أضيفي فصل الاقتصاد الدائري"},
            )
            assert cont_resp.status_code == 200
            cj = cont_resp.json()
            assert cj["ok"] is True and cj["started"] is True and cj["extend_pages"] == 30
            assert "30 صفحة" in cj["goal"] and str(docx_file.resolve()) in cj["goal"]
            assert any("أضيفي فصل الاقتصاد الدائري" in g for g in recorded_goals)

            # Locked app blocks /outputs/continue cleanly with HTTP 403
            test_db._set_app_meta("license_app_locked", "true")
            locked_cont = client.post(
                "/outputs/continue",
                headers=hdrs,
                json={"path": str(docx_file), "extend_pages": 10},
            )
            assert locked_cont.status_code == 403
            assert locked_cont.json()["detail"]["error"] == "app_locked"

        # 2. Direct SkillRegistry.execute("document.continue", ...) on existing .md file
        cfg_sk = SoonySettings(outputs_dir=str(out_dir), allowed_directories=[str(tmp_path)], gemini_api_key="")
        reg = SkillRegistry()
        assert reg.count == 173
        sk_res = reg.execute(
            "document.continue",
            {
                "path": str(md_file),
                "extend_pages": 2,
                "instruction": "الفصل 2: تطبيقات الرعاية الصحية الذكية",
            },
            cfg_sk,
        )
        assert sk_res["ok"] is True
        updated_md = md_file.read_text(encoding="utf-8")
        assert "محتوى أصلي متماسك حول البنية التحتية الرقمية" in updated_md
        assert "تطبيقات الرعاية الصحية الذكية" in updated_md
        assert updated_md.index("تطبيقات الرعاية الصحية الذكية") < updated_md.index("## الخاتمة")
    finally:
        test_db.close()
        test_hub.close()


def test_v1418_license_100_cohort_migration_and_admin_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import hashlib
    import hmac
    import json
    import main as main_mod
    from config import SettingsManager
    from storage import cloud_sync as cs_mod
    from storage import db as db_mod
    from storage.db import SoonyDB

    # 1. Legacy 150-code v1 migration -> purges all old codes, revokes old activation, blocks snapshot revival, purges cloud
    legacy_salt = b"soony-v1.4.7-license-batch-master"
    legacy_codes: list[str] = []
    seen_leg: set[str] = set()
    for idx in range(1, 151):
        nonce = 0
        while True:
            dig = hmac.new(legacy_salt, f"soony-batch-{idx}-{nonce}".encode("utf-8"), hashlib.sha256).digest()
            cand = "".join(db_mod._LICENSE_ALPHABET[b % len(db_mod._LICENSE_ALPHABET)] for b in dig[:8])
            if cand not in seen_leg:
                break
            nonce += 1
        seen_leg.add(cand)
        legacy_codes.append(cand)
    assert len(legacy_codes) == 150

    mig_db = SoonyDB(tmp_path / "legacy_v1.db")
    try:
        with mig_db._lock:
            mig_db._conn.execute("DELETE FROM license_codes")
            for idx, lc in enumerate(legacy_codes, start=1):
                tier = "cloud_online" if idx > 100 else "standard"
                mig_db._conn.execute(
                    "INSERT INTO license_codes (code, batch_index, tier, code_hash, status, bound_ip, updated_at) "
                    "VALUES (?, ?, ?, ?, 'unused', '', '2026-01-01T00:00:00Z')",
                    (lc, idx, tier, db_mod.license_code_hash(lc)),
                )
            old_active = legacy_codes[0]
            mig_db._conn.execute(
                "UPDATE license_codes SET status='bound', bound_ip='192.168.1.10' WHERE code=?",
                (old_active,),
            )
            for mk, mv in (
                ("license_cohort_version", "v1-1.4.17"),
                ("license_activated_code", old_active),
                ("license_bound_ip", "192.168.1.10"),
                ("license_device_fingerprint", db_mod.get_device_fingerprint()),
                ("license_activated_version", "1.4.17"),
            ):
                mig_db._conn.execute(
                    "INSERT OR REPLACE INTO app_meta (meta_key, meta_value, updated_at) VALUES (?, ?, '2026-01-01T00:00:00Z')",
                    (mk, mv),
                )
            mig_db._conn.execute(
                "INSERT INTO sync_outbox (id, device_id, entity_type, entity_id, payload_json, status, created_at, updated_at) "
                "VALUES ('ob-leg-1', 'dev1', 'license_code', ?, ?, 'pending', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
                (old_active, json.dumps({"code": old_active, "status": "bound"})),
            )
            mig_db._conn.commit()

        mig_db.ensure_license_codes_seeded(100)
        migrated_rows = mig_db.list_license_codes(include_codes=True)
        assert len(migrated_rows) == 100
        assert sum(1 for r in migrated_rows if r.get("tier") == "standard") == 0
        assert sum(1 for r in migrated_rows if r.get("tier") == "cloud_online") == 100
        new_code_set = {str(r["code"]) for r in migrated_rows}
        assert new_code_set.isdisjoint(seen_leg)
        assert mig_db.is_license_cloud_purge_pending() is True
        assert mig_db._get_app_meta("license_cohort_version") == db_mod.LICENSE_COHORT_VERSION

        st_mig = mig_db.get_license_status(current_version="1.4.18", client_ip="192.168.1.10")
        assert st_mig["activated"] is False
        assert st_mig["needs_activation"] is True
        assert st_mig["activated_code"] == ""
        assert st_mig["bound_ip"] == ""
        assert st_mig["total_codes"] == 100 and st_mig["standard_codes"] == 0 and st_mig["online_codes"] == 100

        with mig_db._lock:
            stale_ob = mig_db._conn.execute("SELECT id FROM sync_outbox WHERE id='ob-leg-1'").fetchone()
        assert stale_ob is None

        old_act_res = mig_db.activate_license_code(old_active, client_ip="192.168.1.10", current_version="1.4.18")
        assert old_act_res["ok"] is False and old_act_res["error_code"] == "unknown_code"
        assert "100 كود" in old_act_res["message"]

        snap_res = mig_db.apply_remote_snapshot(
            {
                "device_id": "remote-legacy",
                "license_codes": [
                    {
                        "code": legacy_codes[1],
                        "batch_index": 2,
                        "status": "bound",
                        "bound_ip": "10.0.0.55",
                        "bound_device_id": "remote-dev",
                    }
                ],
            }
        )
        assert snap_res["applied"] == 0
        assert all(r["code"] != legacy_codes[1] for r in mig_db.list_license_codes(include_codes=True))

        # Cloud sync purges legacy remote codes and remote lookup ignores revoked v1 codes
        cfg_cloud = SoonySettings(
            outputs_dir=str(tmp_path / "outputs"),
            cloud_db_provider="supabase",
            cloud_db_url="https://example.supabase.co",
            cloud_db_key="sb-test-key",
        )
        assert cs_mod.remote_license_binding_lookup(old_active, settings=cfg_cloud) == {}

        deleted_urls: list[str] = []

        class _FakeCloudResp:
            def __init__(self, status_code: int = 200, payload: Any = None):
                self.status_code = status_code
                self._payload = payload if payload is not None else []
                self.text = "ok"

            def json(self):
                return self._payload

        class _FakeCloudClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def post(self, *args, **kwargs):
                return _FakeCloudResp(201, [])

            async def get(self, *args, **kwargs):
                return _FakeCloudResp(200, [])

            async def delete(self, url: str, *args, **kwargs):
                deleted_urls.append(url)
                return _FakeCloudResp(200, [])

        monkeypatch.setattr(cs_mod.httpx, "AsyncClient", _FakeCloudClient)
        mgr = cs_mod.CloudSyncManager(mig_db, cfg_cloud)
        sync_res = asyncio.run(mgr.sync_pending())
        assert sync_res["ok"] is True
        assert any("soony_license_codes?code=not.in.(" in u for u in deleted_urls)
        assert mig_db.is_license_cloud_purge_pending() is False
    finally:
        mig_db.close()

    # 2. Admin code activation, IP independence, lock bypass, zero plaintext persistence, manual clear & 1h idle expiry
    assert db_mod.ADMIN_IDLE_TIMEOUT_SEC == 3600
    test_admin_secret = "AdmTest/9988!?"
    test_admin_digest = hashlib.sha256(db_mod._ADMIN_CODE_SALT + test_admin_secret.encode("utf-8")).hexdigest()
    monkeypatch.setattr(db_mod, "_ADMIN_CODE_DIGEST", test_admin_digest)

    assert db_mod.is_admin_license_code(test_admin_secret) is True
    assert db_mod.is_admin_license_code(test_admin_secret.upper()) is False
    assert db_mod.is_admin_license_code("AdmTest9988") is False

    cur_now = [1_700_000_000.0]
    monkeypatch.setattr(db_mod.time, "time", lambda: cur_now[0])

    test_mgr = SettingsManager(data_dir=tmp_path)
    test_mgr.update({"outputs_dir": str(tmp_path / "outputs"), "allowed_directories": [str(tmp_path)], "incognito": False})
    test_hub = EventHub(log_dir=tmp_path / "logs")
    admin_db = SoonyDB(tmp_path / "admin_lic.db")

    # Write stale license export files to ensure _export_license_codes_to_file cleans them up
    (tmp_path / "license_codes_50.txt").write_text("stale50\n", encoding="utf-8")
    (tmp_path / "license_codes_150.txt").write_text("stale150\n", encoding="utf-8")

    llm_prompts: list[str] = []
    agent_goals: list[str] = []

    class _StubReply:
        text = "رد من النموذج"
        model_used = "stub-fast"
        provider = "stub"
        speed_tier = "fast"
        latency_ms = 5.0

    async def _fake_generate(*_args, **kwargs):
        llm_prompts.append(str(kwargs.get("prompt") or ""))
        return _StubReply()

    async def _fake_execute_goal(goal: str, _cfg):
        agent_goals.append(goal)
        return {"ok": True, "message": "تم"}

    monkeypatch.setattr(main_mod, "settings_mgr", test_mgr)
    monkeypatch.setattr(main_mod, "hub", test_hub)
    monkeypatch.setattr(main_mod, "db", admin_db)
    monkeypatch.setattr(main_mod.voice_mgr, "db", admin_db)
    monkeypatch.setattr(main_mod.voice_mgr, "settings_mgr", test_mgr)
    monkeypatch.setattr(main_mod.voice_mgr, "start", lambda loop: None)
    monkeypatch.setattr(main_mod.voice_mgr, "stop", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "start", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "stop", lambda: None)
    monkeypatch.setattr(main_mod.router, "generate", _fake_generate)
    monkeypatch.setattr(main_mod.cua_agent, "execute_goal", _fake_execute_goal)

    try:
        # Lock device first (app_locked=True)
        admin_db.ensure_license_codes_seeded(100)
        admin_db._set_app_meta("license_app_locked", "true")
        admin_db._set_app_meta("license_mismatch_attempts", "3")
        assert admin_db.is_app_locked() is True

        with TestClient(main_mod.app) as client:
            # Blocked when locked
            assert client.post("/chat", json={"prompt": "مرحبا", "disable_screen": True}).status_code == 403

            # Activate admin code from arbitrary IP even while app_locked=True
            act_r = client.post("/license/activate", json={"code": test_admin_secret, "client_ip": "203.0.113.88"})
            assert act_r.status_code == 200
            act_j = act_r.json()
            assert act_j["ok"] is True and act_j["activated"] is True and act_j["admin_active"] is True
            assert act_j["tier"] == "admin" and act_j["code"] == "ADMIN"
            assert act_j["app_locked"] is False and act_j["admin_idle_timeout_sec"] == 3600

            # Stale files cleaned & new 100-code file created without any admin code
            assert not (tmp_path / "license_codes_50.txt").exists()
            assert not (tmp_path / "license_codes_150.txt").exists()
            exported_100 = tmp_path / "license_codes_100.txt"
            assert exported_100.is_file()
            exported_txt = exported_100.read_text(encoding="utf-8")
            assert test_admin_secret not in exported_txt and "ADMIN" not in exported_txt

            # Different IP still shows active & unlocked (never IP-bound)
            st_other_ip = client.get("/license/status", params={"client_ip": "198.51.100.77"}).json()
            assert st_other_ip["activated"] is True and st_other_ip["admin_active"] is True
            assert st_other_ip["bound_ip"] == "" and st_other_ip["app_locked"] is False

            # Real command passes while admin is active
            chat_ok = client.post("/chat", json={"prompt": "قولي أهلا", "disable_screen": True})
            assert chat_ok.status_code == 200
            assert len(llm_prompts) == 1

            # Manual clear via POST /license/admin/clear restores prior lock state
            clr_r = client.post("/license/admin/clear")
            assert clr_r.status_code == 200
            clr_j = clr_r.json()
            assert clr_j["admin_active"] is False and clr_j["app_locked"] is True and clr_j["needs_activation"] is True
            assert client.post("/chat", json={"prompt": "اختبار بعد المسح", "disable_screen": True}).status_code == 403

            # Activate inline via POST /chat while locked -> zero LLM call, zero DB persistence
            before_llm = len(llm_prompts)
            in_chat = client.post("/chat", json={"prompt": f"/admin {test_admin_secret}", "disable_screen": True})
            assert in_chat.status_code == 200
            in_j = in_chat.json()
            assert in_j["admin_command"] is True and in_j["license_updated"] is True
            assert in_j["message"]["model_used"] == "admin-session"
            assert len(llm_prompts) == before_llm
            assert admin_db.is_app_locked() is False

            # Clear via DELETE /license/admin -> locked again
            del_r = client.delete("/license/admin")
            assert del_r.status_code == 200 and del_r.json()["admin_active"] is False
            assert admin_db.is_app_locked() is True

            # Activate inline via POST /agent/run while locked, then clear via chat command
            ag_act = client.post("/agent/run", json={"goal": test_admin_secret, "confirm": True})
            assert ag_act.status_code == 200 and ag_act.json()["admin_command"] is True
            assert agent_goals == []
            assert admin_db.is_app_locked() is False

            ag_clr = client.post("/agent/run", json={"goal": "/clear-admin", "confirm": True})
            assert ag_clr.status_code == 200 and ag_clr.json()["action"] == "clear"
            assert admin_db.is_app_locked() is True

            # Unlock app without any client code -> test /chat/stream activation + chat clear -> needs_activation=True
            admin_db.reset_license_test_state()
            stream_r = client.post("/chat/stream", json={"prompt": test_admin_secret, "disable_screen": True})
            assert stream_r.status_code == 200
            assert "admin-session" in stream_r.text
            assert test_admin_secret not in stream_r.text
            assert admin_db.get_license_status()["admin_active"] is True

            clr_chat = client.post("/chat", json={"prompt": "امسح كود الادمن", "disable_screen": True})
            assert clr_chat.status_code == 200 and clr_chat.json()["action"] == "clear"
            st_after_clr = admin_db.get_license_status()
            assert st_after_clr["admin_active"] is False
            assert st_after_clr["needs_activation"] is True
            assert st_after_clr["app_locked"] is False

            # 3. 1-hour idle timeout (3600s): status checks do NOT renew timer, real user orders DO renew timer
            cur_now[0] = 1_700_000_000.0
            client.post("/license/activate", json={"code": test_admin_secret, "client_ip": "127.0.0.1"})
            assert admin_db._get_app_meta("license_admin_last_order_ts").startswith("1700000000")

            # After 1800s, calling GET /license/status must NOT refresh last_order_ts
            cur_now[0] = 1_700_001_800.0
            st_mid = client.get("/license/status").json()
            assert st_mid["admin_active"] is True and st_mid["admin_remaining_sec"] == 1800
            assert admin_db._get_app_meta("license_admin_last_order_ts").startswith("1700000000")

            # At +2000s, send a real user command -> renews idle timer to 1_700_002_000.0
            cur_now[0] = 1_700_002_000.0
            res_cmd = client.post("/skills/run", json={"skill_id": "system.time", "args": {}})
            assert res_cmd.status_code == 200
            assert admin_db._get_app_meta("license_admin_last_order_ts").startswith("1700002000")

            # At +5599s (3599s after last order, > 3600s from initial activation), STILL active!
            cur_now[0] = 1_700_005_599.0
            st_almost = client.get("/license/status").json()
            assert st_almost["admin_active"] is True and st_almost["admin_remaining_sec"] == 1

            # Calling /license/status at +5599s did NOT renew timer -> at +5600s (3600s idle) it expires automatically!
            cur_now[0] = 1_700_005_600.0
            st_expired = client.get("/license/status").json()
            assert st_expired["admin_active"] is False
            assert st_expired["admin_expired_reason"] == "idle_1h"
            assert st_expired["needs_activation"] is True
            assert st_expired["activated"] is False

            # Verify test_admin_secret NEVER leaked anywhere in SQLite tables
            with admin_db._lock:
                meta_dump = str(admin_db._conn.execute("SELECT meta_key, meta_value FROM app_meta").fetchall())
                msg_dump = str(admin_db._conn.execute("SELECT content FROM messages").fetchall())
                sess_dump = str(admin_db._conn.execute("SELECT title FROM sessions").fetchall())
                lic_dump = str(admin_db._conn.execute("SELECT code FROM license_codes").fetchall())
                outbox_dump = str(admin_db._conn.execute("SELECT entity_id, payload_json FROM sync_outbox").fetchall())
            for dump in (meta_dump, msg_dump, sess_dump, lic_dump, outbox_dump):
                assert test_admin_secret not in dump

            # 4. Prior valid client code survives admin activation + clear cleanly
            valid_client_code = str(admin_db.list_license_codes(include_codes=True)[0]["code"])
            local_ip = admin_db.get_local_primary_ip()
            assert admin_db.activate_license_code(valid_client_code, client_ip=local_ip, current_version="1.4.18")["activated"] is True
            assert admin_db.activate_license_code(test_admin_secret, client_ip="10.0.0.1", current_version="1.4.18")["admin_active"] is True
            st_restored = admin_db.clear_admin_session("manual")
            assert st_restored["admin_active"] is False
            assert st_restored["activated"] is True
            assert st_restored["activated_code"] == valid_client_code
    finally:
        admin_db.close()
        test_hub.close()


@pytest.mark.asyncio
async def test_v1419_multilang_search_query_and_winget_downloads(tmp_path: Path) -> None:
    from agent.downloader import POPULAR_WINGET_APPS, resolve_popular_winget_app
    from agent.safety import requires_confirmation
    from agent.skills import SkillRegistry
    from agent.web_search import analyze_and_craft_search_query
    from config import SoonySettings
    from router.llm_router import resolve_reply_language

    # 1. Strict per-turn language resolution + explicit continuation override
    lang_en, ov_en = resolve_reply_language("What is the weather in Cairo today?", [])
    assert lang_en == "en" and ov_en is False

    history_en = [
        {"role": "user", "content": "Explain quantum entanglement"},
        {"role": "assistant", "content": "Quantum entanglement links two particles."},
    ]
    lang_back_ar, ov_ar = resolve_reply_language("طيب اشرحلي بقى بالعربي ببساطة", history_en)
    assert lang_back_ar == "ar"

    lang_keep_en, ov_keep = resolve_reply_language("كملي بالإنجليزي لو سمحتي", history_en)
    assert lang_keep_en == "en" and ov_keep is True

    # 2. analyze_and_craft_search_query cleans conversational filler into a focused query
    cfg_offline = SoonySettings(gemini_api_key="", groq_api_key="", openrouter_api_key="", ollama_enabled=False)
    crafted_ar = await analyze_and_craft_search_query(
        "لو سمحتي يا سوني ابحثيلي عن سعر الدولار اليوم في مصر",
        settings=cfg_offline,
        router=None,
    )
    assert crafted_ar["search_query"]
    assert "يا سوني" not in crafted_ar["search_query"]
    assert "سعر الدولار" in crafted_ar["search_query"]

    crafted_en = await analyze_and_craft_search_query(
        "Hey Soony, please search Google for Python 3.13 release date",
        settings=cfg_offline,
        router=None,
    )
    assert crafted_en["search_query"]
    assert "Hey Soony" not in crafted_en["search_query"]
    assert "Python 3.13" in crafted_en["search_query"]

    # 3. POPULAR_WINGET_APPS, app.install alias & multilingual matching, and non-blocking safety.py
    assert len(POPULAR_WINGET_APPS) >= 35
    resolved_vlc = resolve_popular_winget_app("vlc")
    assert resolved_vlc is not None and resolved_vlc[0] == "VideoLAN.VLC"
    resolved_chrome_ar = resolve_popular_winget_app("جوجل كروم")
    assert resolved_chrome_ar is not None and resolved_chrome_ar[0] == "Google.Chrome"

    reg = SkillRegistry()
    assert reg.count == 173
    m_ar = reg.match_natural_goal("نزّل برنامج VLC")
    m_en = reg.match_natural_goal("install Discord")
    assert m_ar is not None and m_ar[0] in ("apps.install_package", "app.install")
    assert m_en is not None and m_en[0] in ("apps.install_package", "app.install")

    cfg_default = SoonySettings(autonomy_mode="full_with_destructive_confirm")
    assert requires_confirmation("install_app", {"app": "vlc"}, cfg_default)[0] is False
    assert requires_confirmation("download_file", {"url": "https://example.com/report.pdf"}, cfg_default)[0] is False
    # Destructive actions remain guarded
    assert requires_confirmation("delete_file", {"path": "C:\\important.txt"}, cfg_default)[0] is True



