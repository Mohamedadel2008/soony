from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from agent.creative import (
    _build_photoshop_jsx,
    _extract_word_style_prefs,
    _markdown_to_word_doc_data,
    design_on_photoshop,
    design_powerpoint_deck,
    format_document_studio,
    write_word_document,
)
from agent.cua import ComputerUseAgent, _detect_format_goal, _detect_simple_app_open, _resolve_screen_xy, find_installed_app
from agent.deep_research import _extract_target_site_hints, _requested_sources_count, run_deep_research
from agent.safety import SafetyGate, requires_confirmation
from audio.manager import should_trigger_voice_agent
from config import SoonySettings
from logging_hub import EventHub
from router.llm_router import LLMRouter, LLMReply, build_system_prompt
from vision.capture import ScreenSnapshot, capture_cursor_focus, capture_region, capture_swept_region
from workspace.gmail_bridge import fetch_important_gmail_metadata


def test_safety_rules_for_sensitive_and_destructive_actions() -> None:
    cfg_ask = SoonySettings(agent_confirm_mode="ask_important", allowed_directories=[r"D:\Workspace"])
    cfg_full = SoonySettings(agent_confirm_mode="full_with_destructive_confirm", allowed_directories=[r"D:\Workspace"])

    ok, _ = requires_confirmation("read_file", {"path": r"C:\Users\Mohamed\.ssh\id_rsa"}, cfg_full)
    assert ok is True

    # Strictly inside allowed_directories -> allowed without prompt; outside -> requires confirmation!
    ok_safe_read, _ = requires_confirmation("read_file", {"path": r"D:\Workspace\notes.txt"}, cfg_ask)
    ok_outside_read, _ = requires_confirmation("read_file", {"path": r"C:\Users\Other\secret_notes.txt"}, cfg_ask)
    assert ok_safe_read is False
    assert ok_outside_read is True

    ok_sens_dir, _ = requires_confirmation("list_dir", {"path": r"C:\Users\Mohamed\.ssh"}, cfg_ask)
    ok_safe_dir, _ = requires_confirmation("list_dir", {"path": r"D:\Workspace"}, cfg_ask)
    assert ok_sens_dir is True
    assert ok_safe_dir is False

    ok_move, _ = requires_confirmation("mouse_move_click", {"x": 100, "y": 200}, cfg_ask)
    assert ok_move is True

    ok_del, _ = requires_confirmation("delete_file", {"path": r"D:\temp.txt"}, cfg_full)
    assert ok_del is True

    ok_ps, _ = requires_confirmation("run_powershell", {"command": "dir"}, cfg_full)
    assert ok_ps is True

    ok_type_ask, _ = requires_confirmation("type_text", {"text": "hello"}, cfg_ask)
    ok_type_full, _ = requires_confirmation("type_text", {"text": "hello"}, cfg_full)
    assert ok_type_ask is True
    assert ok_type_full is False


@pytest.mark.asyncio
async def test_safety_gate_async_allow_and_deny() -> None:
    hub = EventHub()
    gate = SafetyGate(hub)

    async def resolver(approve: bool) -> None:
        await asyncio.sleep(0.05)
        cid = next(iter(gate._pending.keys()))
        gate.resolve(cid, approve)

    t1 = asyncio.create_task(resolver(True))
    res1 = await gate.request_confirmation("delete_file", "حذف ملف؟")
    await t1
    assert res1 is True

    t2 = asyncio.create_task(resolver(False))
    res2 = await gate.request_confirmation("run_powershell", "تشغيل أمر؟")
    await t2
    assert res2 is False


@pytest.mark.asyncio
async def test_missing_app_falls_back_to_google_sheets(monkeypatch: pytest.MonkeyPatch) -> None:
    hub = EventHub()
    router = LLMRouter(hub)
    gate = SafetyGate(hub)
    agent = ComputerUseAgent(hub=hub, router=router, safety=gate)
    cfg = SoonySettings(agent_confirm_mode="full_with_destructive_confirm")

    decisions = iter([False, True])  # Deny install LibreOffice -> Allow Google Sheets web fallback

    async def fake_confirm(*args, **kwargs) -> bool:
        return next(decisions)

    opened_urls: list[str] = []
    monkeypatch.setattr(gate, "request_confirmation", fake_confirm)
    monkeypatch.setattr("agent.cua.find_installed_app", lambda k: None)
    monkeypatch.setattr("agent.cua.webbrowser.open", lambda url: opened_urls.append(url) or True)

    out = await agent._run_single_step("open_or_fallback_app", {"app": "libreoffice"}, cfg)
    assert "https://sheets.new" in opened_urls
    assert "sheets.new" in out


def test_region_and_cursor_capture_and_office_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    from PIL import Image

    assert find_installed_app("word") is not None
    assert find_installed_app("excel") is not None

    # Test real JPEG encoding path deterministically + safe fallback when desktop GDI is locked
    monkeypatch.setattr(
        "vision.capture._grab_box_with_fallback",
        lambda region: Image.new("RGB", (region["width"], region["height"]), (30, 160, 240)),
    )
    snap_reg = capture_region(10, 10, 160, 120)
    assert snap_reg is not None and snap_reg.width == 160 and len(snap_reg.jpeg_bytes) > 100
    snap_zoom = capture_region(10, 10, 160, 120, zoom=2.0)
    assert snap_zoom is not None and snap_zoom.width == 320 and snap_zoom.height == 240
    snap_cur = capture_cursor_focus(200, 140)
    assert snap_cur is not None and len(snap_cur.jpeg_bytes) > 100
    snap_swept = capture_swept_region([(100, 100), (420, 260)], scale_factor=1.2)
    assert snap_swept is not None and snap_swept.width >= 320 and len(snap_swept.jpeg_bytes) > 100

    cfg_ayo = SoonySettings(theme="frutiger-aero", persona="lazy-sleepy")
    assert cfg_ayo.theme == "frutiger-aero" and cfg_ayo.persona == "lazy-sleepy"

    # Verify graceful None when desktop GDI capture fails (lockscreen/UAC)
    monkeypatch.setattr("vision.capture._grab_box_with_fallback", lambda region: None)
    assert capture_region(10, 10, 160, 120) is None

    gmail = fetch_important_gmail_metadata(SoonySettings(gmail_enabled=False))
    assert gmail["enabled"] is False


def test_phase3_api_routes(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SOONY_DATA_DIR", str(tmp_path))
    import main as main_mod
    from config import SettingsManager
    from storage.db import SoonyDB

    test_mgr = SettingsManager(data_dir=tmp_path)
    test_hub = EventHub(log_dir=tmp_path / "logs")
    test_db = SoonyDB(tmp_path / "p3.db")

    monkeypatch.setattr(main_mod, "settings_mgr", test_mgr)
    monkeypatch.setattr(main_mod, "hub", test_hub)
    monkeypatch.setattr(main_mod, "db", test_db)
    monkeypatch.setattr(main_mod.voice_mgr, "start", lambda loop: None)
    monkeypatch.setattr(main_mod.voice_mgr, "stop", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "start", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "stop", lambda: None)

    with TestClient(main_mod.app) as client:
        assert client.get("/gmail/inbox").status_code == 200
        assert client.get("/safety/pending").json() == []
        assert client.post("/agent/cancel").json()["ok"] is True
        assert client.post("/safety/resolve", json={"id": "missing", "approved": False}).json()["ok"] is False
        assert client.post("/briefing").status_code == 200

        # Test Gmail briefing merge
        test_mgr.update({"gmail_enabled": True, "gmail_email": "m@gmail.com", "gmail_app_password": "app"})
        monkeypatch.setattr(
            main_mod,
            "fetch_important_gmail_metadata",
            lambda cfg, limit=5: {
                "enabled": True,
                "items": [{"sender": "Boss", "subject": "Urgent Contract Review", "date": "today"}],
                "note": "ok",
            },
        )
        br = client.post("/briefing").json()
        assert br["gmail_count"] == 1
        assert "Urgent Contract Review" in br["summary"]

        # Test CUA list_dir, read_file, write_file and move_file (file organization) on tmp_path
        sample = tmp_path / "demo.txt"
        organized = tmp_path / "sorted" / "demo_moved.txt"
        w_res = asyncio.run(
            main_mod.cua_agent._run_single_step(
                "write_file",
                {"path": str(sample), "content": "hello soony"},
                test_mgr.current,
            )
        )
        cua_res_dir = asyncio.run(main_mod.cua_agent._run_single_step("list_dir", {"path": str(tmp_path)}, test_mgr.current))
        cua_res_file = asyncio.run(main_mod.cua_agent._run_single_step("read_file", {"path": str(sample)}, test_mgr.current))
        m_res = asyncio.run(
            main_mod.cua_agent._run_single_step(
                "move_file",
                {"src": str(sample), "dst": str(organized)},
                test_mgr.current,
            )
        )
        assert "تمت كتابة" in w_res
        assert "demo.txt" in cua_res_dir
        assert "hello soony" in cua_res_file
        assert "تم نقل" in m_res and organized.exists() and not sample.exists()
    test_db.close()


@pytest.mark.asyncio
async def test_compound_chrome_search_to_word_plan_and_powershell(monkeypatch: pytest.MonkeyPatch) -> None:
    hub = EventHub()
    router = LLMRouter(hub)
    gate = SafetyGate(hub)
    agent = ComputerUseAgent(hub=hub, router=router, safety=gate)
    cfg = SoonySettings(gemini_api_key="")

    # PowerShell must be discoverable in APP_CATALOG / simple open
    assert find_installed_app("powershell") is not None
    ps_steps = await agent._plan_steps("افتح الباورشيل", cfg)
    assert len(ps_steps) == 1
    assert ps_steps[0]["action"] == "open_or_fallback_app"
    assert ps_steps[0]["params"]["app"] == "powershell"

    # Compound Chrome search + Word drafting must synthesize search -> word -> type {{LAST_RESEARCH}}
    steps = await agent._plan_steps("ادخل جوجل كروم وابحث عن تاريخ الذكاء الاصطناعي واكتبه في word", cfg)
    actions = [s["action"] for s in steps]
    assert "chrome_google_search" in actions
    assert "open_or_fallback_app" in actions
    assert "type_text" in actions
    assert actions.index("chrome_google_search") < actions.index("type_text")

    # Verify agent_plan event is broadcast before step execution
    events: list[tuple[str, object]] = []
    orig_broadcast = hub.broadcast
    monkeypatch.setattr(hub, "broadcast", lambda etype, payload: (events.append((etype, payload)), orig_broadcast(etype, payload)))

    async def fake_run_step(action: str, params: dict, s: SoonySettings) -> str:
        return f"done:{action}"

    monkeypatch.setattr(agent, "_plan_steps", lambda g, s: asyncio.sleep(0, result=[{"action": "open_or_fallback_app", "params": {"app": "powershell"}, "description": "فتح PowerShell"}]))
    monkeypatch.setattr(agent, "_run_single_step", fake_run_step)
    res = await agent.execute_goal("افتح الباورشيل", cfg)
    assert res["ok"] is True
    assert any(et == "agent_plan" for et, _ in events)


@pytest.mark.asyncio
async def test_ui_auto_and_chrome_cdp_helpers(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from agent.chrome_cdp import _find_chrome_exe, chrome_visible_google_search
    from vision.ui_auto import find_control_center, get_ui_context_summary

    assert _find_chrome_exe() is None or _find_chrome_exe().lower().endswith("chrome.exe")

    # Mock foreground controls for deterministic UI automation test
    monkeypatch.setattr(
        "vision.ui_auto._sync_inspect_controls",
        lambda limit=24: [
            {"name": "Blank document", "type": "Button", "x": 320, "y": 240},
            {"name": "Search Google", "type": "Edit", "x": 500, "y": 120},
        ],
    )
    pos = await find_control_center(["مستند فارغ", "blank document"])
    assert pos == (320, 240)
    summary = await get_ui_context_summary()
    assert "Blank document" in summary

    # Chrome CDP graceful offline check when no port active and Chrome exe blocked
    monkeypatch.setattr("agent.chrome_cdp._find_chrome_exe", lambda: None)
    res = await chrome_visible_google_search("الذكاء الاصطناعي", data_dir=tmp_path)
    assert res["ok"] is False
    assert res["results"] == []


@pytest.mark.asyncio
async def test_webcam_powershell_universal_open_and_download(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import main as main_mod
    from agent.cua import _detect_download_or_install_goal, _detect_generic_open_goal
    from agent.downloader import download_file_from_url, needs_download_confirmation
    from agent.launcher import open_anything_on_device
    from config import SettingsManager
    from PIL import Image
    from powershell import run_powershell_capture
    from storage.db import SoonyDB
    from vision.camera import WebcamSnapshot

    # PowerShell UTF-8 capture (including Arabic output)
    ps = run_powershell_capture('Write-Output "سوني جاهزة 123"')
    assert ps["ok"] is True
    assert "سوني جاهزة 123" in ps["stdout"]

    # Universal launcher & downloader pattern detection
    assert _detect_generic_open_goal("افتحي واتساب") == "واتساب"
    assert _detect_download_or_install_goal("نزلي برنامج VLC") == ("install_app", "VLC")
    assert _detect_download_or_install_goal("نزلي https://example.com/file.pdf") == (
        "download_file",
        "https://example.com/file.pdf",
    )
    assert needs_download_confirmation("https://example.com/setup.exe") is True
    assert needs_download_confirmation("https://example.com/notes.pdf") is False

    # Test launcher opens files inside extra_roots cleanly without GUI popups
    launched: list[tuple[str, str]] = []
    monkeypatch.setattr("agent.launcher._launch_target", lambda t, k: launched.append((t, k)))
    sample_file = tmp_path / "quarterly_notes.txt"
    sample_file.write_text("hello", encoding="utf-8")
    open_res = open_anything_on_device("افتح ملف quarterly_notes", extra_roots=[str(tmp_path)])
    assert open_res["ok"] is True and launched[0][0] == str(sample_file)

    # Test streaming HTTP file download into tmp_path
    class _FakeResp:
        url = "https://example.com/guide.txt"
        headers = {"content-disposition": 'attachment; filename="soony_guide.txt"'}

        def raise_for_status(self) -> None:
            return None

        async def aiter_bytes(self, chunk_size: int = 65536):
            yield b"Hello from Soony download test!"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return None

    class _FakeClient:
        def stream(self, *_a, **_kw):
            return _FakeResp()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return None

    monkeypatch.setattr("agent.downloader.httpx.AsyncClient", lambda **_kw: _FakeClient())
    dl = await download_file_from_url("https://example.com/guide.txt", dest_dir=tmp_path)
    assert dl["ok"] is True and Path(dl["path"]).read_text(encoding="utf-8") == "Hello from Soony download test!"

    # Test /camera/*, /powershell/execute (with SafetyGate), /system/open API endpoints
    test_mgr = SettingsManager(data_dir=tmp_path)
    test_hub = EventHub(log_dir=tmp_path / "logs")
    test_db = SoonyDB(tmp_path / "p4_cam.db")
    test_gate = SafetyGate(test_hub)

    monkeypatch.setattr(main_mod, "settings_mgr", test_mgr)
    monkeypatch.setattr(main_mod, "hub", test_hub)
    monkeypatch.setattr(main_mod, "db", test_db)
    monkeypatch.setattr(main_mod, "safety_gate", test_gate)
    monkeypatch.setattr(main_mod.voice_mgr, "start", lambda loop: None)
    monkeypatch.setattr(main_mod.voice_mgr, "stop", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "start", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "stop", lambda: None)

    fake_snap = WebcamSnapshot(
        jpeg_bytes=b"\xff\xd8\xff\xe0",
        base64_jpeg="/9j/4AA=",
        width=640,
        height=480,
        device_name="HP HD Camera",
    )
    monkeypatch.setattr(main_mod, "list_cameras", lambda: [{"name": "HP HD Camera", "virtual": "false"}])
    monkeypatch.setattr(main_mod, "capture_webcam_frame", lambda **_kw: fake_snap)
    monkeypatch.setattr(
        main_mod,
        "open_anything_on_device",
        lambda tgt, extra_roots=None: {"ok": True, "kind": "exe", "target": tgt, "text": f"opened {tgt}"},
    )

    with TestClient(main_mod.app) as client:
        assert client.get("/camera/devices").json()["devices"][0]["name"] == "HP HD Camera"
        cam_cap = client.post("/camera/capture", json={"save": False}).json()
        assert cam_cap["ok"] is True and cam_cap["device"] == "HP HD Camera"

        test_mgr.update({"incognito": True})
        cam_inc = client.post("/camera/capture", json={}).json()
        assert cam_inc["ok"] is False
        test_mgr.update({"incognito": False})

        sys_open = client.post("/system/open", json={"target": "WhatsApp"}).json()
        assert sys_open["ok"] is True and "WhatsApp" in sys_open["text"]
    test_db.close()


@pytest.mark.asyncio
async def test_creative_studio_and_visual_mouse_keyboard_agent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from PIL import Image
    from agent.creative import _build_photoshop_jsx, design_on_photoshop, design_powerpoint_deck, write_word_document
    from agent.cua import _resolve_screen_xy
    from audio.manager import should_trigger_voice_agent
    from router.llm_router import LLMReply
    from vision.capture import ScreenSnapshot

    hub = EventHub(log_dir=tmp_path / "logs")
    router = LLMRouter(hub)
    gate = SafetyGate(hub)
    agent = ComputerUseAgent(hub=hub, router=router, safety=gate)
    cfg = SoonySettings(gemini_api_key="", outputs_dir=str(tmp_path), allowed_directories=[str(tmp_path)])

    # 1) Voice triggers for Photoshop, PowerPoint, Word, and mouse/keyboard commands
    assert should_trigger_voice_agent("صممي بوستر قهوة على فوتوشوب") is True
    assert should_trigger_voice_agent("اعملي عرض باوربوينت عن الذكاء الاصطناعي") is True
    assert should_trigger_voice_agent("حركي الماوس واضغطي هنا") is True
    assert should_trigger_voice_agent("تعرف تعمل ايه أنت؟") is False

    # 2) Creative planning fast-paths in CUA
    ps_plan = await agent._plan_steps("صممي بوستر إعلان قهوة على فوتوشوب", cfg)
    assert ps_plan[0]["action"] == "photoshop_design"
    pp_plan = await agent._plan_steps("اعملي عرض باوربوينت 6 شرائح عن التكنولوجيا", cfg)
    assert [s["action"] for s in pp_plan] == ["deep_research", "powerpoint_design"]
    wd_plan = await agent._plan_steps("اعملي مستند word احترافي عن التسويق", cfg)
    assert wd_plan[0]["action"] == "word_design"

    # 3) Photoshop JSX script generation + headless Pillow high-DPI PNG studio fallback
    jsx = _build_photoshop_jsx(
        {"width": 1080, "height": 1080, "title": "عرض القهوة", "subtitle": "طعم مصري أصيل", "badge": "NEW"},
        tmp_path / "out.psd",
        tmp_path / "out.png",
        None,
    )
    assert "LayerKind.TEXT" in jsx and "PhotoshopSaveOptions" in jsx

    monkeypatch.setattr("agent.creative._run_photoshop_jsx_sync", lambda _p: (False, "mock offline"))
    ps_res = await design_on_photoshop("تصميم بوستر قهوة", settings=cfg, outputs_dir=tmp_path, open_visible=False)
    assert ps_res["ok"] is True and Path(ps_res["png_path"]).exists()

    # 4) Styled PowerPoint deck & RTL Word document generation (no GUI open during tests)
    pp_res = await design_powerpoint_deck(
        "الذكاء الاصطناعي في العمل", slides_count=4, settings=cfg, outputs_dir=tmp_path, open_visible=False
    )
    assert pp_res["ok"] is True and Path(pp_res["path"]).exists() and pp_res["slides_count"] >= 4

    wd_res = await write_word_document(
        "تقرير خطة التطوير", research_text="ملخص تنفيذي باللغة العربية.", settings=cfg, outputs_dir=tmp_path, open_visible=False
    )
    assert wd_res["ok"] is True and Path(wd_res["path"]).exists()

    # 5) Screen norm1000 coordinate resolution & Alt+F4 Safety confirmation
    monkeypatch.setattr("agent.cua.get_active_monitor_bounds", lambda: (0, 0, 1920, 1080))
    px, py = _resolve_screen_xy(500, 250, "norm1000")
    assert 958 <= px <= 961 and 268 <= py <= 271
    need_alt_f4, _ = requires_confirmation("press_keys", {"keys": ["alt", "f4"]}, cfg)
    assert need_alt_f4 is True

    # 6) Iterative See->Think->Act->Verify loop execution with mocked screenshot, router & mouse/keyboard actions
    actions_log: list[tuple[str, dict]] = []
    fake_snap = ScreenSnapshot(
        jpeg_bytes=b"\xff\xd8\xff\xe0",
        base64_jpeg="/9j/4AA=",
        width=1024,
        height=576,
        monitor_index=1,
        active_process="Code.exe",
        window_title="Visual Studio Code",
    )
    monkeypatch.setattr("agent.cua.capture_active_screen", lambda *_a, **_kw: fake_snap)
    monkeypatch.setattr("agent.cua.get_ui_context_summary", lambda _lim=18: asyncio.sleep(0, result="File(MenuItem@30,12)"))

    vision_turns = iter([
        LLMReply(text='[{"action": "visual_loop", "params": {"goal": "حرك الماوس واسحب الرسمة ثم احفظ"}, "description": "بدء وكيل الرؤية الحية"}]', provider="gemini", model_used="g3", speed_tier="deep", latency_ms=10.0),
        LLMReply(text='{"action": "mouse_click", "params": {"x": 500, "y": 500, "coord_space": "norm1000"}, "description": "نقر داخل النافذة"}', provider="gemini", model_used="g3", speed_tier="balanced", latency_ms=10.0),
        LLMReply(text='{"action": "mouse_drag", "params": {"x1": 100, "y1": 200, "x2": 600, "y2": 400, "coord_space": "norm1000"}, "description": "سحب الماوس"}', provider="gemini", model_used="g3", speed_tier="balanced", latency_ms=10.0),
        LLMReply(text='{"action": "press_keys", "params": {"keys": ["ctrl", "s"]}, "description": "حفظ الملف"}', provider="gemini", model_used="g3", speed_tier="balanced", latency_ms=10.0),
        LLMReply(text='{"action": "done", "params": {"summary": "تم تنفيذ المهمة بنجاح على الشاشة"}, "description": "انتهى"}', provider="gemini", model_used="g3", speed_tier="balanced", latency_ms=10.0),
    ])
    monkeypatch.setattr(router, "generate", lambda *_a, **_kw: asyncio.sleep(0, result=next(vision_turns)))

    async def mock_step(action: str, params: dict, _s: SoonySettings) -> str:
        actions_log.append((action, dict(params)))
        return f"executed:{action}"

    monkeypatch.setattr(agent, "_run_single_step", mock_step)
    cfg_online = SoonySettings(gemini_api_key="dummy-key", outputs_dir=str(tmp_path), allowed_directories=[str(tmp_path)])
    loop_res = await agent.execute_goal("حرك الماوس واسحب الرسمة ثم احفظ", cfg_online)
    assert loop_res["ok"] is True
    assert [a for a, _ in actions_log] == ["mouse_click", "mouse_drag", "press_keys"]


@pytest.mark.asyncio
async def test_deep_research_word_formatting_and_truthful_status(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import docx

    hub = EventHub()
    router = LLMRouter(hub)
    gate = SafetyGate(hub)
    agent = ComputerUseAgent(hub=hub, router=router, safety=gate)
    router.bind_agent_status_provider(agent.format_status_for_prompt)
    cfg = SoonySettings(gemini_api_key="", outputs_dir=str(tmp_path), allowed_directories=[str(tmp_path)])

    # 1) Deep research + Word & document formatting triggers + planning
    assert should_trigger_voice_agent("اعملي لي صفحة وورد عايز تلت مصادر تدوري فيهم عن آثار التدخين لحد 2030") is True
    assert should_trigger_voice_agent("نسقي الوورد وخليه فونت 12") is True
    assert _detect_format_goal("نسق المستند الحالي وخليه فونت 14") is True
    assert _requested_sources_count("عايز تلت مصادر عن آثار التدخين") == 3

    dr_word_plan = await agent._plan_steps("اعملي صفحة وورد وعايز تلت مصادر تدوري فيهم عن آثار التدخين لحد 2030", cfg)
    assert [s["action"] for s in dr_word_plan] == ["deep_research", "word_design"]

    direct_word_plan = await agent._plan_steps("افتحلي وورد واكتب لي آثار التدخين السلبية لحد 2030 على فونت 12 وخليها شكلها حلو", cfg)
    assert [s["action"] for s in direct_word_plan] == ["word_design"]

    fmt_plan = await agent._plan_steps("نسق المستند الحالي بفونت 14", cfg)
    assert [s["action"] for s in fmt_plan] == ["format_document"]

    # 2) Multi-source Deep Research reads multiple distinct domains + opens preview tabs + synthesizes cited report
    async def fake_ddg(query: str, max_results: int = 6):
        return [
            {"title": "تقرير منظمة الصحة العالمية عن التدخين", "url": "https://who.int/tobacco-2030", "snippet": "مختصر الصحة العالمية"},
            {"title": "إحصائيات السكان والتبغ", "url": "https://cdc.gov/smoking-trends", "snippet": "تقرير مكافحة الأمراض"},
            {"title": "موسوعة الصحة", "url": "https://mayoclinic.org/smoking-effects", "snippet": "مقال طبي"},
        ]

    async def fake_wiki(_client, _q: str):
        return [{"title": "تدخين التبغ - ويكيبيديا", "url": "https://ar.wikipedia.org/wiki/Smoking", "snippet": "نظرة شاملة"}]

    async def fake_fetch(_client, url: str):
        body = (
            f"محتوى علمي موثق من {url} يوضح الآثار الصحية والاقتصادية للتدخين وتوقعات عام 2030 "
            "مع تراجع نسبي في بعض الدول وارتفاع أعباء الرعاية الصحية بأكثر من مائة وثلاثين كلمة للتحليل التفصيلي."
            * 3
        )
        return (f"عنوان {url.split('//')[-1]}", body)

    visited_urls: list[str] = []

    async def fake_chrome_visit(urls: list[str], **_kw):
        visited_urls.extend(urls)
        return {"ok": True, "visited": urls}

    async def fake_synth(prompt: str, **_kw):
        return LLMReply(
            text=(
                "# الآثار السلبية للتدخين وتوقعات 2030\n\n"
                "## الآثار الصحية طويلة المدى\n"
                "يزيد التدخين مخاطر أمراض القلب والجهاز التنفسي وفق بيانات موثقة [1].\n\n"
                "- زيادة أمراض الرئة المزمنة [2]\n"
                "- ارتفاع العبء الاقتصادي بحلول 2030 [3]\n\n"
                "| المؤشر | الاتجاه المتوقع 2030 |\n"
                "| --- | --- |\n"
                "| استهلاك التبغ | انخفاض تدريجي في عدة أقاليم |\n\n"
                "## المصادر والمراجع\n"
                "- [1] منظمة الصحة العالمية — https://who.int/tobacco-2030"
            ),
            provider="mock",
            model_used="mock",
            speed_tier="deep",
            latency_ms=10.0,
        )

    assert _requested_sources_count("ابحث عن الذكاء الاصطناعي") == 8
    hints = _extract_target_site_hints("دور في wikipedia و who.int")
    assert "wikipedia" in hints and "who.int" in hints

    async def fake_chrome_journey(*_args, **_kwargs):
        return {"ok": False, "docs": [], "visited_urls": []}

    monkeypatch.setattr("agent.deep_research._duckduckgo_search", fake_ddg)
    monkeypatch.setattr("agent.deep_research._fetch_wikipedia_fallback", fake_wiki)
    monkeypatch.setattr("agent.deep_research._fetch_page_content", fake_fetch)
    monkeypatch.setattr("agent.deep_research.chrome_human_research_journey", fake_chrome_journey)
    monkeypatch.setattr("agent.deep_research.chrome_visit_urls_preview", fake_chrome_visit)
    monkeypatch.setattr(router, "generate", fake_synth)

    dr_res = await run_deep_research(
        "عايز تلت مصادر تدوري فيهم عن آثار التدخين لحد 2030",
        settings=cfg,
        router=router,
        hub=hub,
        visible_chrome=True,
    )
    assert dr_res["ok"] is True
    assert dr_res["sources_count"] >= 3
    assert len({s["domain"] for s in dr_res["sources"]}) >= 3
    assert len(visited_urls) >= 3
    assert len(visited_urls) == 3
    assert "## المصادر والمراجع" in dr_res["report"]

    # 3) Word typography extraction + Markdown->Word + Font 12 + Table + Formatting Studio on .docx
    font_sz, _font_name = _extract_word_style_prefs("اكتب لي آثار التدخين على فونت 12 وخليها شكلها حلو")
    assert font_sz == 12.0
    parsed_doc = _markdown_to_word_doc_data("آثار التدخين 2030", dr_res["report"])
    assert len(parsed_doc["sections"]) >= 2
    assert any(sec.get("tables") for sec in parsed_doc["sections"])

    wd_res = await write_word_document(
        "آثار التدخين السلبية لحد 2030 على فونت 12",
        research_text=dr_res["report"],
        settings=cfg,
        router=router,
        hub=hub,
        outputs_dir=tmp_path,
        open_visible=False,
    )
    assert wd_res["ok"] is True
    docx_path = Path(wd_res["path"])
    assert docx_path.exists()
    doc_loaded = docx.Document(str(docx_path))
    assert any(r.font.size and round(r.font.size.pt) == 12 for p in doc_loaded.paragraphs for r in p.runs)
    assert len(doc_loaded.tables) >= 1

    fmt_res = await format_document_studio("فونت 14", file_path=str(docx_path), settings=cfg, hub=hub)
    assert fmt_res["ok"] is True
    doc_reloaded = docx.Document(str(docx_path))
    assert any(r.font.size and round(r.font.size.pt) == 14 for p in doc_reloaded.paragraphs for r in p.runs)

    # 4) Agent honest execution status & anti-hallucination prompt injection
    async def failing_step(_a: str, _p: dict, _s: SoonySettings) -> str:
        raise RuntimeError("فشل الاتصال بملف وورد")

    monkeypatch.setattr(agent, "_plan_steps", lambda _g, _s: asyncio.sleep(0, result=[{"action": "word_design", "params": {"topic": "تجربة"}, "description": "كتابة في Word"}]))
    monkeypatch.setattr(agent, "_run_single_step", failing_step)
    fail_out = await agent.execute_goal("اعملي ملف وورد", cfg)
    assert fail_out["ok"] is False
    st = agent.get_status_summary()
    assert st["state"] == "failed" and "فشل الاتصال بملف وورد" in st["error"]

    sys_prompt = build_system_prompt(cfg, is_voice=False, has_screen=False, agent_status=router._get_agent_status_text())
    assert "قاعدة الصدق والتنفيذ الحقيقي الصارمة" in sys_prompt
    assert "فشلت / متوقفة" in sys_prompt
    assert "فشل الاتصال بملف وورد" in sys_prompt


def test_simple_app_open_and_voice_agent_triggers() -> None:
    assert _detect_simple_app_open("افتح كروم") == "chrome"
    assert _detect_simple_app_open("افتح كروم وابحث عن اسعار اللابتوبات") is None
    assert _detect_simple_app_open("افتح وورد واكتب تقرير") is None

    assert should_trigger_voice_agent("دور في مواقع كتير عن الذكاء الاصطناعي") is True
    assert should_trigger_voice_agent("عايزك ترتبلي الفولدر ده") is True
    assert should_trigger_voice_agent("افتح جوجل كروم وابحث عن اسعار الموبايلات في مصر") is True
    assert should_trigger_voice_agent("تعرف تعمل ايه أنت؟") is False


@pytest.mark.asyncio
async def test_visual_agent_loop_honest_failure_on_timeout_and_premature_done(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from vision.privacy import PrivacyCheckResult

    hub = EventHub()
    cfg = SoonySettings(
        llm_provider="gemini",
        gemini_api_key="test-key",
        workspace_root=str(tmp_path),
        allowed_directories=[str(tmp_path)],
        screen_awareness=True,
    )
    router = LLMRouter(hub)
    gate = SafetyGate(hub)
    agent = ComputerUseAgent(hub=hub, router=router, safety=gate)

    monkeypatch.setattr(
        "agent.cua.check_screen_privacy",
        lambda *_a, **_kw: PrivacyCheckResult(
            allowed=True, reason="", active_process="notepad.exe", window_title="Untitled"
        ),
    )
    monkeypatch.setattr(
        "agent.cua.capture_active_screen",
        lambda **_kw: ScreenSnapshot(
            jpeg_bytes=b"jpeg",
            base64_jpeg="abc",
            width=1280,
            height=720,
            monitor_index=0,
            active_process="notepad.exe",
            window_title="Untitled",
        ),
    )
    monkeypatch.setattr("agent.cua.list_visible_windows", lambda _n=8: ["Untitled - Notepad"])
    monkeypatch.setattr("agent.cua.get_active_monitor_bounds", lambda: (0, 0, 1280, 720))

    async def fake_ui_ctx(_n: int = 20) -> str:
        return "Button: Save @ (120, 80)"

    monkeypatch.setattr("agent.cua.get_ui_context_summary", fake_ui_ctx)

    real_sleep = asyncio.sleep

    async def fast_sleep(_sec: float) -> None:
        await real_sleep(0)

    monkeypatch.setattr(asyncio, "sleep", fast_sleep)

    turns = {"n": 0}

    async def fake_vision_step(_prompt: str, **_kw) -> LLMReply:
        turns["n"] += 1
        if turns["n"] == 1:
            # Should NOT stop on turn 1 when done is unverified & nothing ran yet
            txt = '{"thought": "لسه معملتش حاجه", "action": "done", "params": {"summary": "تم"}, "description": "إنهاء مبكر"}'
        else:
            txt = '{"thought": "لسه بنتظر الصفحة تحمل", "action": "wait", "params": {"seconds": 0.01}, "description": "انتظار"}'
        return LLMReply(text=txt, provider="mock", model_used="mock", speed_tier="balanced", latency_ms=5.0)

    monkeypatch.setattr(router, "generate", fake_vision_step)

    res = await agent._run_visual_agent_loop("نفذ مهمة في النوتباد", cfg, max_steps=2)
    assert res["ok"] is False
    assert "خلصت خطوات المحاولة" in res["message"]
    assert turns["n"] == 2


@pytest.mark.asyncio
async def test_chrome_human_research_journey_engine_fallback_and_list_selection(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import websockets
    from agent.chrome_cdp import chrome_human_research_journey

    async def fake_ws_url(*_a, **_kw) -> str:
        return "ws://127.0.0.1:9225/devtools/page/fake"

    class _DummyWS:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

    monkeypatch.setattr("agent.chrome_cdp._ensure_chrome_cdp_ws", fake_ws_url)
    monkeypatch.setattr(websockets, "connect", lambda *_a, **_kw: _DummyWS())

    real_sleep = asyncio.sleep

    async def fast_sleep(_sec: float) -> None:
        await real_sleep(0)

    monkeypatch.setattr(asyncio, "sleep", fast_sleep)

    async def fake_cdp_call(*_a, **_kw) -> dict:
        return {}

    async def fake_human_type(*_a, **_kw) -> None:
        return None

    async def fake_human_scroll(*_a, **_kw) -> None:
        return None

    glide_calls: list[tuple[int, int]] = []
    eval_stage = {"search_evals": 0}

    async def fake_cdp_eval(_ws, _mid_box, expr: str):
        if "scrollIntoView" in expr and "box.value" in expr:
            return {"cx": 420.0, "cy": 210.0}
        if "const items = []" in expr:
            eval_stage["search_evals"] += 1
            if eval_stage["search_evals"] == 1:
                # Google simulates bot/unusual traffic gate -> must switch engine rather than bypass
                return {"blocked": True, "items": []}
            if eval_stage["search_evals"] == 2:
                return {
                    "blocked": False,
                    "items": [
                        {
                            "title": "WHO Report 2030",
                            "url": "https://who.int/report-2030",
                            "snippet": "Comprehensive official health statistics and forecasts up to 2030.",
                            "cx": 300.0,
                            "cy": 380.0,
                            "idx": 0,
                        }
                    ],
                }
            return {
                "blocked": False,
                "items": [
                    {
                        "title": "NIH Clinical Review",
                        "url": "https://nih.gov/clinical-2030",
                        "snippet": "Peer-reviewed study with long-term clinical metrics and analysis.",
                        "cx": 310.0,
                        "cy": 410.0,
                        "idx": 0,
                    }
                ],
            }
        if "a.href ===" in expr:
            return {"cx": 305.0, "cy": 395.0}
        return {}

    async def fake_viewport_to_screen(_ws, _mid_box, vx: float, vy: float) -> tuple[int, int]:
        return int(vx + 100), int(vy + 80)

    def fake_glide(x: int, y: int, **_kw) -> None:
        glide_calls.append((x, y))

    async def fake_extract_article(_ws, _mid_box, **_kw) -> tuple[str, str]:
        return (
            "Verified Research Source",
            "Comprehensive official analysis covering public health, global epidemiology, and economic metrics through 2030. "
            * 3,
        )

    async def fake_focus_win(*_a, **_kw):
        return None

    monkeypatch.setattr("vision.ui_auto.focus_window", fake_focus_win)
    monkeypatch.setattr("agent.chrome_cdp._cdp_call", fake_cdp_call)
    monkeypatch.setattr("agent.chrome_cdp._cdp_eval", fake_cdp_eval)
    monkeypatch.setattr("agent.chrome_cdp._human_type_cdp", fake_human_type)
    monkeypatch.setattr("agent.chrome_cdp._human_scroll_page", fake_human_scroll)
    monkeypatch.setattr("agent.chrome_cdp._viewport_point_to_screen", fake_viewport_to_screen)
    monkeypatch.setattr("agent.chrome_cdp._glide_os_mouse_sync", fake_glide)
    monkeypatch.setattr("agent.chrome_cdp._extract_open_page_article", fake_extract_article)

    res = await chrome_human_research_journey(
        ["آثار التدخين 2030", "tobacco health effects 2030"],
        target_count=2,
        data_dir=tmp_path,
        move_os_mouse=True,
    )
    assert res["ok"] is True
    assert len(res["docs"]) == 2
    assert "google" in res["engines_used"]
    assert "bing" in res["engines_used"]
    assert len(res["queries_tried"]) >= 2
    assert len(glide_calls) >= 2


@pytest.mark.asyncio
async def test_research_5_pages_triggers_agent_plans_research_and_word_and_truth_rule(
    tmp_path: Path,
) -> None:
    hub = EventHub()
    cfg = SoonySettings(outputs_dir=str(tmp_path), allowed_directories=[str(tmp_path)])
    router = LLMRouter(hub)
    agent = ComputerUseAgent(hub=hub, router=router, safety=SafetyGate(hub))

    goal = "اعملي لي بحث كامل من 5 صفحات عن مبادئ الإدارة 2030"
    assert should_trigger_voice_agent(goal) is True
    assert should_trigger_voice_agent("اعملي بحث عن التسويق") is True
    assert should_trigger_voice_agent("فين اللي إنت قلتي هتعمليه ما عملتهوش ليه؟") is False

    plan = await agent._plan_steps(goal, cfg)
    assert [s["action"] for s in plan] == ["deep_research", "word_design"]

    sys_prompt = build_system_prompt(cfg, is_voice=False, has_screen=False, agent_status=agent.format_status_for_prompt())
    assert "هبحثلك دلوقتي حالا" in sys_prompt
    assert "لسه بيتحضر" in sys_prompt


@pytest.mark.asyncio
async def test_mic_and_followup_locked_while_agent_busy_and_routes_to_origin_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from audio.manager import VoiceManager
    from config import SettingsManager
    from storage.db import SoonyDB

    hub = EventHub()
    sm = SettingsManager(data_dir=tmp_path)
    cfg = sm.current
    cfg.voice_reply_enabled = False
    db = SoonyDB(tmp_path / "lock_mic.db")
    router = LLMRouter(hub)
    agent = ComputerUseAgent(hub=hub, router=router, safety=SafetyGate(hub))
    vm = VoiceManager(sm, hub, db, router, agent=agent)

    # When agent is running, manual wake & conversation loop MUST NOT open follow-up mic or ask questions
    agent._running = True
    vm.trigger_manual_wake()
    assert vm._manual_wake_event.is_set() is False

    called_record = {"n": 0}
    monkeypatch.setattr(vm, "_record_utterance", lambda **_kw: called_record.__setitem__("n", called_record["n"] + 1) or None)
    vm._run_conversation_session()
    assert called_record["n"] == 0
    agent._running = False

    # Agent notification must post verified output back to the exact origin session_id
    origin_session = db.create_session("جلسة البحث")

    async def fake_exec(g: str, _s: SoonySettings) -> dict[str, object]:
        return {
            "ok": True,
            "message": "خلصتلك البحث وكتبته في وورد",
            "output_path": str(tmp_path / "mgmt2030.docx"),
        }

    monkeypatch.setattr(agent, "execute_goal", fake_exec)
    await vm._run_agent_and_notify("اعملي بحث عن الإدارة 2030", cfg, session_id=origin_session["id"])
    msgs = db.get_messages(origin_session["id"])
    assert len(msgs) == 1
    assert msgs[0]["provider"] == "soony-agent"
    assert "mgmt2030.docx" in msgs[0]["content"]
    assert vm._agent_task_active is False
    db.close()


@pytest.mark.asyncio
async def test_autonomous_reasoning_clarifies_format_missing_paid_app_and_web_approval(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from agent.reasoning import analyze_goal_before_execution, resolve_clarification_reply
    from audio.manager import VoiceManager
    from config import SettingsManager
    from storage.db import SoonyDB

    hub = EventHub()
    cfg = SoonySettings(gemini_api_key="")
    router = LLMRouter(hub)

    # Mock installed app discovery cleanly so host-installed Office doesn't shadow missing-app tests
    monkeypatch.setattr("agent.reasoning.discover_installed_apps", lambda *_a, **_kw: [])
    monkeypatch.setattr("agent.cua.find_installed_app", lambda _k: None)

    # (a) Research without deliverable format -> asks Word / PDF / PowerPoint / Chat & resolves Arabic reply / "1"
    r_fmt = await analyze_goal_before_execution(
        "اعملي بحث عن الطاقة الشمسية",
        settings=cfg,
        router=router,
        find_installed_fn=lambda _k: None,
    )
    assert r_fmt["needs_clarification"] is True
    clar_fmt = r_fmt["clarification"]
    assert clar_fmt.kind == "missing_format"
    opt_ids = [o["id"] for o in clar_fmt.options]
    assert set(["word", "pdf", "ppt", "chat"]).issubset(set(opt_ids))

    res_word = resolve_clarification_reply(clar_fmt, "في ملف وورد")
    assert res_word["action"] == "execute"
    assert "[OUT_FORMAT:word]" in res_word["resolved_goal"]

    res_one = resolve_clarification_reply(clar_fmt, "1")
    assert res_one["action"] == "execute"
    assert "[OUT_FORMAT:word]" in res_one["resolved_goal"]

    # (b) Implied paid app (PowerPoint) missing -> detects is_paid & asks download vs LibreOffice Impress vs Google Slides / Canva
    r_ppt = await analyze_goal_before_execution(
        "اعملي برزنتيشن عن الذكاء الاصطناعي",
        settings=cfg,
        router=router,
        find_installed_fn=lambda _k: None,
    )
    assert r_ppt["needs_clarification"] is True
    clar_ppt = r_ppt["clarification"]
    assert clar_ppt.kind == "missing_app_paid"
    assert "مدفوع" in clar_ppt.question
    assert "LibreOffice Impress" in clar_ppt.question
    assert "Google Slides / Canva" in clar_ppt.question

    # (c) Online design website request -> asks web_design_approval before entering Canva
    r_web = await analyze_goal_before_execution(
        "صمملي بوستر على كانفا",
        settings=cfg,
        router=router,
        find_installed_fn=lambda _k: None,
    )
    assert r_web["needs_clarification"] is True
    clar_web = r_web["clarification"]
    assert clar_web.kind == "web_design_approval"
    assert "Canva" in clar_web.question
    res_web = resolve_clarification_reply(clar_web, "موافق")
    assert res_web["action"] == "execute"
    assert "[WEB_APPROVED]" in res_web["resolved_goal"]

    # (d) PowerPoint planning -> deep_research followed by powerpoint_design automatically
    agent = ComputerUseAgent(hub=hub, router=router, safety=SafetyGate(hub))
    ppt_plan = await agent._plan_steps("اعملي برزنتيشن عن الذكاء الاصطناعي", cfg)
    assert [s["action"] for s in ppt_plan] == ["deep_research", "powerpoint_design"]

    # (e) Voice dispatch asks soony-agent-question (mic NOT locked), then "موافق" resolves & locks mic for execution
    sm = SettingsManager(data_dir=tmp_path)
    sm.current.voice_reply_enabled = False
    db = SoonyDB(tmp_path / "clarify_flow.db")
    vm = VoiceManager(sm, hub, db, router, agent=agent)
    sess = db.create_session("جلسة استئذان")

    direct_q = await vm.dispatch_direct_intent(
        "اعملي برزنتيشن عن الذكاء الاصطناعي", sm.current, session_id=sess["id"]
    )
    assert direct_q is not None
    assert direct_q[1] == "soony-agent-question"
    assert vm._agent_task_active is False
    assert vm._is_agent_busy() is False
    assert agent.pending_clarification is not None

    executed_goals: list[str] = []

    async def fake_exec(goal: str, _s: SoonySettings) -> dict[str, object]:
        assert vm._agent_task_active is True
        assert vm._is_agent_busy() is True
        executed_goals.append(goal)
        return {"ok": True, "message": "تم التنفيذ على الموقع بنجاح"}

    monkeypatch.setattr(agent, "execute_goal", fake_exec)
    direct_go = await vm.dispatch_direct_intent("موافق", sm.current, session_id=sess["id"])
    assert direct_go is not None
    assert direct_go[1] == "soony-agent"
    assert agent.pending_clarification is None
    assert vm._agent_task_active is True

    await asyncio.sleep(0.05)
    assert len(executed_goals) == 1
    assert "[WEB_APPROVED]" in executed_goals[0]
    assert vm._agent_task_active is False
    db.close()


@pytest.mark.asyncio
async def test_full_app_shutdown_voice_chat_and_api(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import main as main_mod
    from audio.manager import VoiceManager, is_app_quit_command, should_trigger_voice_agent
    from config import SettingsManager
    from storage.db import SoonyDB

    # Positive self-quit commands
    for phrase in (
        "اقفلي يا سوني",
        "اقفلي",
        "اقفل",
        "اقفلي التطبيق",
        "اقفل التطبيق كله دلوقتي",
        "اخرجي يا سوني",
        "اطلعي يا سوني خالص",
        "close soony",
        "quit app",
        "exit the app please",
    ):
        assert is_app_quit_command(phrase) is True, phrase
        assert should_trigger_voice_agent(phrase) is False, phrase

    # Negative non-self-quit commands (PC shutdown, audio mute, closing other apps/tabs/ports)
    for phrase in (
        "اقفل الجهاز",
        "اقفلي الكمبيوتر",
        "اقفل الصوت",
        "اقفلي المايك",
        "اقفل برنامج كروم",
        "اقفلي جوجل كروم",
        "اقفلي يا سوني كروم",
        "اقفل بورت 3000",
        "اقفل التبويب ده",
        "خلاص",
    ):
        assert is_app_quit_command(phrase) is False, phrase

    exited: list[bool] = []
    monkeypatch.setattr(main_mod, "_perform_process_exit", lambda: exited.append(True))

    test_mgr = SettingsManager(data_dir=tmp_path)
    test_hub = EventHub(log_dir=tmp_path / "logs")
    test_db = SoonyDB(tmp_path / "quit_test.db")
    vm = VoiceManager(test_mgr, test_hub, test_db, main_mod.router, agent=main_mod.cua_agent)
    vm._on_app_quit = lambda reason: main_mod.schedule_full_app_quit(reason, delay_sec=0.02)

    events: list[tuple[str, object]] = []
    orig_b = test_hub.broadcast
    monkeypatch.setattr(test_hub, "broadcast", lambda et, pl: (events.append((et, pl)), orig_b(et, pl)))
    monkeypatch.setattr(main_mod, "settings_mgr", test_mgr)
    monkeypatch.setattr(main_mod, "hub", test_hub)
    monkeypatch.setattr(main_mod, "db", test_db)
    monkeypatch.setattr(main_mod, "voice_mgr", vm)
    monkeypatch.setattr(vm, "start", lambda loop: None)
    monkeypatch.setattr(vm, "stop", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "start", lambda: None)
    monkeypatch.setattr(main_mod.scheduler, "stop", lambda: None)

    try:
        main_mod._app_quit_requested = False
        # 1) Voice / direct intent dispatch triggers app_quit cleanly
        res_voice = await vm.dispatch_direct_intent("اقفلي يا سوني", test_mgr.current)
        assert res_voice is not None and res_voice[2] == "app-quit"
        assert main_mod._app_quit_requested is True
        assert any(et == "app_quit" for et, _ in events)
        await asyncio.sleep(0.08)
        assert len(exited) >= 1

        # 2) REST /chat, /agent/run, and /app/quit routes trigger full app quit
        test_db2 = SoonyDB(tmp_path / "quit_api_test.db")
        monkeypatch.setattr(main_mod, "db", test_db2)
        vm.db = test_db2
        vm._on_app_quit = lambda reason: main_mod.schedule_full_app_quit(reason, delay_sec=0.25)
        exited.clear()
        events.clear()
        main_mod._app_quit_requested = False
        with TestClient(main_mod.app) as client:
            chat_r = client.post("/chat", json={"prompt": "اقفلي يا سوني لو سمحتي", "disable_screen": True}).json()
            assert "مع السلامة" in chat_r["message"]["content"]
            assert client.get("/health").json()["app_quitting"] is True

            main_mod._app_quit_requested = False
            agent_r = client.post("/agent/run", json={"goal": "اقفل التطبيق"}).json()
            assert agent_r["app_quit"] is True and agent_r["started"] is False

            main_mod._app_quit_requested = False
            quit_r = client.post("/app/quit", json={"reason": "test"}).json()
            assert quit_r["ok"] is True and quit_r["quitting"] is True
            await asyncio.sleep(1.35)
            assert len(exited) >= 1
    finally:
        main_mod._cancel_pending_app_quit()
        main_mod._app_quit_requested = False
        try:
            test_db.close()
        except Exception:
            pass
        try:
            if "test_db2" in locals():
                test_db2.close()
        except Exception:
            pass


def test_full_pc_and_windows_control_permissions_and_launcher(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from agent.launcher import open_anything_on_device
    from agent.safety import is_path_allowed
    from config import default_allowed_directories

    drives = default_allowed_directories()
    assert str(Path.home()) in drives
    assert any(len(d) <= 4 and ":\\" in d for d in drives)

    cfg_auto = SoonySettings(agent_confirm_mode="full_autonomous", full_pc_control=True)
    # Full access across drives, Program Files, Windows scripts/PowerShell without confirmation popups
    assert is_path_allowed(r"C:\Projects\notes.txt", cfg_auto) is True
    assert is_path_allowed(r"C:\Program Files\MyApp\config.json", cfg_auto) is True
    assert is_path_allowed(str(Path.home() / ".ssh" / "id_rsa"), cfg_auto) is False

    assert requires_confirmation("run_powershell", {"command": "Get-Service Spooler"}, cfg_auto)[0] is False
    assert requires_confirmation("write_file", {"path": r"D:\temp\demo.txt"}, cfg_auto)[0] is False
    assert requires_confirmation("delete_file", {"path": r"C:\temp\old.log"}, cfg_auto)[0] is False
    assert requires_confirmation("run_skill", {"skill_id": "files.delete", "args": {"path": str(tmp_path / "x.txt")}}, cfg_auto)[0] is False
    # Shutdown & SSH keys STILL prompt for safety
    assert requires_confirmation("run_skill", {"skill_id": "system.shutdown", "args": {}}, cfg_auto)[0] is True
    assert requires_confirmation("read_file", {"path": str(Path.home() / ".ssh" / "id_rsa")}, cfg_auto)[0] is True

    # Windows system URIs & utilities launch via universal launcher
    launched: list[tuple[str, str]] = []
    monkeypatch.setattr("agent.launcher._launch_target", lambda t, k: launched.append((t, k)))
    r_net = open_anything_on_device("افتحي اعدادات الشبكة", extra_roots=[str(tmp_path)])
    assert r_net["ok"] is True and "ms-settings:network" in launched[-1][0]
    r_dev = open_anything_on_device("افتح devmgmt.msc", extra_roots=[str(tmp_path)])
    assert r_dev["ok"] is True and "devmgmt.msc" in launched[-1][0]


@pytest.mark.asyncio
async def test_auto_diagnose_and_repair_windows_issues(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from agent.reasoning import analyze_goal_before_execution
    from agent.troubleshooter import troubleshoot_and_fix
    from audio.manager import should_trigger_voice_agent
    from router.llm_router import LLMReply
    import os as _os
    import time as _time

    fake_temp = tmp_path / "win_temp"
    fake_temp.mkdir(parents=True, exist_ok=True)
    stale_file = fake_temp / "old_junk.tmp"
    stale_file.write_bytes(b"x" * 2048)
    old_ts = _time.time() - 7200
    _os.utime(stale_file, (old_ts, old_ts))
    monkeypatch.setenv("TEMP", str(fake_temp))
    monkeypatch.setenv("TMP", str(fake_temp))

    hub = EventHub(log_dir=tmp_path / "logs")
    router = LLMRouter(hub)
    cfg = SoonySettings(gemini_api_key="dummy-key", agent_confirm_mode="full_autonomous", full_pc_control=True)
    agent = ComputerUseAgent(hub=hub, router=router, safety=SafetyGate(hub))

    net_goal = "النت فصل عندي صلحيه"
    assert should_trigger_voice_agent(net_goal) is True
    clar = await analyze_goal_before_execution(
        net_goal,
        settings=cfg,
        router=router,
        find_installed_fn=lambda _k: None,
    )
    assert clar["needs_clarification"] is False
    plan = await agent._plan_steps(net_goal, cfg)
    assert [s["action"] for s in plan] == ["troubleshoot_and_fix"]

    ps_calls: list[str] = []

    def fake_ps(cmd: str, timeout: int = 30) -> dict[str, object]:
        ps_calls.append(cmd)
        if "ConvertTo-Json" in cmd:
            return {"ok": True, "returncode": 0, "stdout": '{"hung":[],"errs":["DnsClient: timeout"]}', "output": "{}"}
        return {"ok": True, "returncode": 0, "stdout": "OK", "output": "OK"}

    monkeypatch.setattr("agent.troubleshooter.run_powershell_capture", fake_ps)

    # 1) End-to-end CUA execution for network repair
    res_net = await agent.execute_goal(net_goal, cfg)
    assert res_net["ok"] is True
    assert "DNS" in res_net["message"] or "الإنترنت" in res_net["message"]
    assert not res_net["message"].strip().startswith("{")
    assert any("flushdns" in c for c in ps_calls)

    # 2) Audio repair
    ps_calls.clear()
    res_aud = await troubleshoot_and_fix("فيه مشكلة في الصوت مش شغال صلحيه", settings=cfg, router=router, hub=hub)
    assert res_aud["ok"] is True and res_aud["domain"] == "audio"
    assert any("Audiosrv" in c for c in ps_calls)

    # 3) General AI-assisted diagnosis & safe PowerShell fix execution + dangerous-command guard
    ps_calls.clear()

    async def fake_llm(prompt: str, **_kw):
        return LLMReply(
            text='{"diagnosis": "توقف خدمة الطباعة", "powershell_fix": "Restart-Service Spooler", "advice": "تمت إعادة تشغيل الخدمة"}',
            provider="gemini",
            model_used="flash",
            speed_tier="fast",
            latency_ms=10.0,
        )

    monkeypatch.setattr(router, "generate", fake_llm)
    res_gen = await troubleshoot_and_fix("حصل خطأ غريب ومشكلة في النظام صلحها", settings=cfg, router=router, hub=hub)
    assert res_gen["ok"] is True and "توقف خدمة الطباعة" in res_gen["text"]
    assert any("Restart-Service Spooler" in c for c in ps_calls)


@pytest.mark.asyncio
async def test_chatgpt_gemini_conversational_chat_not_hijacked_by_cua(tmp_path: Path) -> None:
    from audio.manager import VoiceManager, should_trigger_voice_agent
    from config import SettingsManager
    from router.llm_router import build_system_prompt
    from storage.db import SoonyDB

    hub = EventHub(log_dir=tmp_path / "logs")
    sm = SettingsManager(data_dir=tmp_path)
    cfg = sm.current
    db = SoonyDB(tmp_path / "conv_chat.db")
    router = LLMRouter(hub)
    agent = ComputerUseAgent(hub=hub, router=router, safety=SafetyGate(hub))
    vm = VoiceManager(sm, hub, db, router, agent=agent)

    conversational_prompts = [
        "اكتبلي كود بايثون لحساب الأعداد الأولية",
        "اعمل خطة مذاكرة لتعلم React في شهر",
        "افتح معايا موضوع عن الذكاء الاصطناعي وتأثيره",
        "عايزك تفهمني الفرق بين HTTP و WebSocket",
        "لخصلي الفكرة دي في 5 نقط",
        "ايه هي وظيفة الحافظة في الكمبيوتر؟",
        "ازاي شبكة الواي فاي بتشتغل؟",
        "اكتب مقال قصير عن إدارة الوقت",
        "احكيلي قصة قصيرة مسلية",
    ]
    for p in conversational_prompts:
        assert should_trigger_voice_agent(p) is False, p
        assert agent.skills.match_natural_goal(p) is None, p
        direct = await vm.dispatch_direct_intent(p, cfg)
        assert direct is None, p

    from router.llm_router import build_system_prompt, enforce_soony_identity

    chat_sys = build_system_prompt(cfg, is_voice=False, has_screen=False)
    assert "تيم M.A.M" in chat_sys
    assert "باشمهندس محمد عادل" in chat_sys
    assert "ممنوع منعاً باتاً" in chat_sys
    assert "سوني" in enforce_soony_identity("صوني") and "صوني" not in enforce_soony_identity("صوني")
    assert "M.A.M" in enforce_soony_identity("I am Gemini, trained by Google")
    db.close()


@pytest.mark.asyncio
async def test_adaptive_multi_wave_research_paint_and_self_learning_intelligence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent.creative import draw_in_paint_interactive
    from agent.deep_research import evaluate_research_sufficiency, parse_research_scope, run_deep_research
    from agent.reasoning import decompose_detailed_goal
    from storage.db import SoonyDB
    from workspace.memory_engine import (
        build_learning_context_for_prompt,
        learn_and_register_skill,
        learn_from_execution,
        run_learned_skill,
    )

    # 1. Research scope up to 100 pages + adaptive multi-wave search + RTL DOCX/MD bundle
    s100 = parse_research_scope("اعملي بحث كامل ١٠٠ ورقة عن الاقتصاد الرقمي في مصر")
    assert s100.target_pages == 100
    assert s100.min_sources >= 32
    assert s100.max_waves >= 8

    import agent.deep_research as dr_mod

    wave_calls = {"n": 0}

    async def fake_ddg(query: str, max_results: int = 10):
        wave_calls["n"] += 1
        b = wave_calls["n"]
        if b <= 6:
            return [
                {
                    "title": "Wave 1 Intro",
                    "url": "https://alpha-wave1.org/intro",
                    "snippet": "Empirical data and architecture overview.",
                },
                {
                    "title": "Wave 1 Overview",
                    "url": "https://beta-wave1.edu/overview",
                    "snippet": "Quantitative benchmarks 2026.",
                },
            ]
        return [
            {
                "title": f"Study {b}-A",
                "url": f"https://domain-{b}-a.org/p{b}",
                "snippet": "Empirical data and architecture overview.",
            },
            {
                "title": f"Report {b}-B",
                "url": f"https://domain-{b}-b.edu/r{b}",
                "snippet": "Quantitative benchmarks 2026.",
            },
        ]

    async def fake_bing(query: str, max_results: int = 8, client=None):
        if wave_calls["n"] <= 6:
            return []
        return [
            {
                "title": f"Bing Ref {abs(hash(query)) % 999}",
                "url": f"https://bing-{abs(hash(query)) % 9999}.gov/doc",
                "snippet": "Policy and methodology analysis.",
            }
        ]

    async def fake_wiki(_client, query: str):
        return [
            {
                "title": "Wiki Overview",
                "url": "https://en.wikipedia.org/wiki/AI_in_education",
                "snippet": "Background",
                "full_text": "Comprehensive analytical overview and history. " * 20,
            }
        ]

    async def fake_fetch(_client, url: str):
        return (f"Source {url}", "Detailed evidence, statistics 2026, case study, and methodology. " * 22)

    monkeypatch.setattr(dr_mod, "_duckduckgo_search", fake_ddg)
    monkeypatch.setattr(dr_mod, "_bing_html_search", fake_bing)
    monkeypatch.setattr(dr_mod, "_fetch_wikipedia_fallback", fake_wiki)
    monkeypatch.setattr(dr_mod, "_gemini_search_grounding", lambda *_a, **_kw: asyncio.sleep(0, result=("", [])))
    monkeypatch.setattr(dr_mod, "_fetch_page_content", fake_fetch)
    monkeypatch.setattr(dr_mod, "chrome_human_research_journey", lambda *_a, **_kw: asyncio.sleep(0, result={"ok": False, "docs": [], "visited_urls": []}))
    monkeypatch.setattr(dr_mod, "chrome_visit_urls_preview", lambda *_a, **_kw: asyncio.sleep(0, result={"ok": True}))

    hub = EventHub(log_dir=tmp_path / "logs")
    router = LLMRouter(hub)
    cfg = SoonySettings(gemini_api_key="", outputs_dir=str(tmp_path), allowed_directories=[str(tmp_path)])
    dr_res = await run_deep_research(
        "اعملي بحث 10 ورقات عن الذكاء الاصطناعي في التعليم",
        settings=cfg,
        router=router,
        hub=hub,
    )
    assert dr_res["ok"] is True
    assert dr_res["waves_count"] >= 2
    assert dr_res["sources_count"] >= 8
    assert dr_res["word_count"] >= 2000
    assert Path(dr_res["docx_path"]).exists()
    assert Path(dr_res["md_path"]).exists()

    # 2. Detailed goal decomposition + self-learning skills + AST safety guard
    db = SoonyDB(tmp_path / "intel.db")
    decomposed = decompose_detailed_goal("افتح ملف C:\\Temp\\notes.txt واكتب جواه 'مرحبا' ثم احفظ الملف وتأكد")
    assert decomposed["requires_verification"] is True
    assert "مرحبا" in decomposed["quoted_texts"]

    learn_from_execution(
        db,
        goal="تصدير صورة فوتوشوب",
        succeeded=False,
        error="زر غير موجود",
        workaround="استخدم Ctrl+Shift+Alt+S",
        app_context="photoshop",
    )
    ctx_s = build_learning_context_for_prompt(db, "فوتوشوب", max_chars=800)
    assert "Ctrl+Shift+Alt+S" in ctx_s

    bad_skill = learn_and_register_skill(
        db,
        name="bad_sub",
        kind="python_playbook",
        definition="import subprocess\nsubprocess.run(['cmd'])",
    )
    assert bad_skill["ok"] is False

    good_skill = learn_and_register_skill(
        db,
        name="جمع أرقام",
        kind="python_playbook",
        trigger_patterns=["اجمع أرقام"],
        definition="print(sum(SOONY_ARGS.get('nums', [10, 32])))",
    )
    assert good_skill["ok"] is True
    assert "42" in run_learned_skill(db, good_skill["skill_id"], settings=cfg)["text"]
    db.close()

    # 3. Paint interactive drawing + UIA/capture diff verification
    import agent.creative as creative_mod
    import vision.capture as cap_mod
    import vision.ui_auto as uia_mod

    monkeypatch.setattr(creative_mod, "focus_window", lambda *_a, **_kw: asyncio.sleep(0, result="Paint"))
    monkeypatch.setattr(uia_mod, "get_client_canvas_bounds", lambda *_a, **_kw: asyncio.sleep(0, result=(100, 150, 700, 550)))
    monkeypatch.setattr(uia_mod, "find_control_center", lambda *_a, **_kw: asyncio.sleep(0, result=None))
    monkeypatch.setattr(creative_mod, "_execute_paint_strokes_sync", lambda strokes, _rect, **_kw: len(strokes))
    snap_a = SimpleNamespace(jpeg_bytes=b"", width=600, height=400)
    snap_b = SimpleNamespace(jpeg_bytes=b"", width=600, height=400)
    snaps = iter([snap_a, snap_b])
    monkeypatch.setattr(cap_mod, "capture_window", lambda *_a, **_kw: next(snaps))
    monkeypatch.setattr(cap_mod, "compare_snapshots", lambda *_a, **_kw: {"changed": True, "mean_diff": 12.4, "changed_pct": 4.2})

    paint_res = await draw_in_paint_interactive("ارسمي بيت وشمس في الرسام", settings=cfg, router=None, hub=hub)
    assert paint_res["ok"] is True and paint_res["strokes_drawn"] >= 3 and paint_res["canvas_changed"] is True


@pytest.mark.asyncio
async def test_round3_video_excel_research_images_apps_and_phonetics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import av
    import docx
    import openpyxl
    import agent.deep_research as dr_mod
    from agent.app_catalog import APP_INTEGRATION_RECIPES, get_app_recipe, scan_pc_apps
    from agent.creative import generate_video_file, write_researched_excel_workbook
    from agent.deep_research import parse_research_scope, run_deep_research
    from agent.reasoning import parse_dialog_click_command, parse_phonetic_hotkey_command

    monkeypatch.setenv("SOONY_DATA_DIR", str(tmp_path))
    hub = EventHub(log_dir=tmp_path / "logs")
    router = LLMRouter(hub)
    cfg = SoonySettings(gemini_api_key="", outputs_dir=str(tmp_path), allowed_directories=[str(tmp_path)])

    # 1. Real HD MP4 video generation (>40KB + valid PyAV video stream)
    vid_res = await generate_video_file(
        "الذكاء الاصطناعي ومستقبل المدن الذكية",
        settings=cfg,
        hub=hub,
        router=router,
        duration_sec=3,
        open_visible=False,
        use_ai_keyframes=False,
        include_narration=False,
    )
    assert vid_res["ok"] is True and Path(vid_res["path"]).exists()
    assert Path(vid_res["path"]).stat().st_size > 40000
    with av.open(vid_res["path"]) as container:
        assert len(container.streams.video) >= 1

    # 2. Researched RTL Excel workbook with formulas + BarChart
    xl_res = await write_researched_excel_workbook(
        "واردات مصر 2026",
        rows=[
            ["البند", "القيمة بالمليون", "النسبة"],
            ["الوقود", 12500, 28.5],
            ["الحبوب", 9800, 22.1],
            ["الآلات", 14200, 31.4],
        ],
        settings=cfg,
        hub=hub,
        outputs_dir=tmp_path,
        open_visible=False,
    )
    assert xl_res["ok"] is True and Path(xl_res["path"]).exists()
    wb = openpyxl.load_workbook(xl_res["path"], data_only=False)
    ws = wb.active
    assert ws.views.sheetView[0].rightToLeft is True
    assert len(ws._charts) >= 1
    formulas = [str(cell.value or "") for row in ws.iter_rows() for cell in row]
    assert any("=SUM(" in f for f in formulas)

    # 3. Research scope modifiers (font_size, include_images, min_pages, exact_sources_limit) + DOCX inline images
    sc = parse_research_scope("مطلوب مبادئ إدارة بحث مش أقل من 5 ورقات فونت 12 ويكون فيه صور من تلات مصادر")
    assert sc.min_pages >= 5 and sc.font_size == 12.0 and sc.include_images is True and sc.exact_sources_limit == 3

    async def fake_ddg(query: str, max_results: int = 10):
        return [
            {"title": "Mgmt A", "url": "https://mgmt-a.org/1", "snippet": "Planning and leadership."},
            {"title": "Mgmt B", "url": "https://mgmt-b.edu/2", "snippet": "Organizing and control."},
            {"title": "Mgmt C", "url": "https://mgmt-c.gov/3", "snippet": "Decision frameworks 2026."},
        ]

    monkeypatch.setattr(dr_mod, "_duckduckgo_search", fake_ddg)
    monkeypatch.setattr(dr_mod, "_bing_html_search", lambda *_a, **_kw: asyncio.sleep(0, result=[]))
    monkeypatch.setattr(dr_mod, "_fetch_wikipedia_fallback", lambda *_a, **_kw: asyncio.sleep(0, result=[]))
    monkeypatch.setattr(dr_mod, "_gemini_search_grounding", lambda *_a, **_kw: asyncio.sleep(0, result=("", [])))
    monkeypatch.setattr(dr_mod, "_fetch_page_content", lambda _c, u: asyncio.sleep(0, result=(f"Ref {u}", "Management governance metrics and benchmarks 2026. " * 25)))
    monkeypatch.setattr(dr_mod, "chrome_human_research_journey", lambda *_a, **_kw: asyncio.sleep(0, result={"ok": False, "docs": [], "visited_urls": []}))
    monkeypatch.setattr(dr_mod, "chrome_visit_urls_preview", lambda *_a, **_kw: asyncio.sleep(0, result={"ok": True}))

    dr_img = await run_deep_research(
        "مبادئ الإدارة الحديثة مش أقل من 5 ورقات فونت 14 ويكون فيه صور من تلات مصادر",
        settings=cfg,
        router=router,
        hub=hub,
    )
    assert dr_img["ok"] is True and dr_img["images_count"] >= 2
    assert dr_img["min_pages"] >= 5 and dr_img["font_size"] == 14.0
    doc_check = docx.Document(dr_img["docx_path"])
    assert len(doc_check.inline_shapes) >= 2

    # 4. App catalog scan + integration recipes + phonetic hotkeys
    assert len(APP_INTEGRATION_RECIPES) >= 20
    assert get_app_recipe("Photoshop") is not None
    scanned = scan_pc_apps(include_uwp=False)
    assert isinstance(scanned, list) and len(scanned) >= 1
    assert parse_phonetic_hotkey_command("كنترول بيدج داون") == ["ctrl", "pagedown"]
    assert parse_phonetic_hotkey_command("كنترول بيدج اب") == ["ctrl", "pageup"]
    assert parse_phonetic_hotkey_command("الت تاب") == ["alt", "tab"]
    assert parse_dialog_click_command("اختار Yes") is not None


@pytest.mark.asyncio
async def test_v1416_long_research_over_50_to_300_pages_and_continuation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import docx
    import agent.deep_research as dr_mod
    from agent.creative import write_word_document
    from agent.deep_research import (
        MAX_RESEARCH_PAGES,
        _outline_dimensions,
        find_latest_continuable_document,
        parse_research_scope,
        run_deep_research,
    )
    from agent.reasoning import decompose_detailed_goal
    from storage.db import SoonyDB
    from workspace.outputs_gen import read_document_full_text

    monkeypatch.setenv("SOONY_DATA_DIR", str(tmp_path))
    out_dir = tmp_path / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    hub = EventHub(log_dir=tmp_path / "logs")
    router = LLMRouter(hub)
    cfg = SoonySettings(gemini_api_key="", outputs_dir=str(out_dir), allowed_directories=[str(tmp_path)])

    # 1. Reasoning & deep_research parsing up to 300 pages + continuation intent detection
    assert MAX_RESEARCH_PAGES == 300
    for expected_pages, prompt in (
        (65, "اعملي بحث 65 صفحة عن الطاقة النظيفة في مصر"),
        (80, "اكتبي تقرير ٨٠ ورقة عن التحول الرقمي"),
        (120, "write a 120 pages comprehensive study on smart grids"),
        (200, "جهزي موسوعة 200 صفحة عن تاريخ العلوم"),
        (300, "اعملي بحث كامل 300 صفحة عن الاقتصاد الأخضر"),
        (300, "اعملي بحث 450 صفحة عن الفيزياء"),
    ):
        det = decompose_detailed_goal(prompt)
        assert det["target_pages"] == expected_pages
        sc = parse_research_scope(prompt)
        assert sc.target_pages == expected_pages

    assert _outline_dimensions(65) == (12, 4)
    assert _outline_dimensions(80) == (12, 4)
    assert _outline_dimensions(120) == (16, 4)
    assert _outline_dimensions(200) == (20, 5)
    assert _outline_dimensions(300) == (24, 5)

    cont_det = decompose_detailed_goal("كملي على البحث اللي فات عن الطاقة وزودي 35 صفحة كمان")
    assert cont_det["is_continuation"] is True
    assert cont_det["extend_pages"] == 35
    assert "الطاقة" in cont_det["target_file_hint"]

    en_cont = decompose_detailed_goal("extend my previous research by 40 pages")
    assert en_cont["is_continuation"] is True
    assert en_cont["extend_pages"] == 40
    assert decompose_detailed_goal("continue the research by 25 pages")["extend_pages"] == 25
    cap_cont = decompose_detailed_goal("extend my previous research to 80 pages")
    assert cap_cont["extend_pages"] is None and cap_cont["target_pages"] == 80

    open_only = decompose_detailed_goal("افتح اخر ملف")
    assert open_only["is_open_last_artifact"] is True
    assert open_only["is_continuation"] is False

    # 2. Non-redundant >50 page research generation (65 pages -> >= 60 pages without duplicate paragraphs)
    src_counter = {"n": 0}

    async def fake_ddg(query: str, max_results: int = 10):
        src_counter["n"] += 1
        b = src_counter["n"]
        return [
            {
                "title": f"دراسة متخصصة {b}-{i}",
                "url": f"https://energy-src-{b}-{i}.org/report-{b}",
                "snippet": f"تحليل علمي للقطاع {b} والمؤشر {i} لعام 2026.",
            }
            for i in range(1, 5)
        ]

    async def fake_bing(query: str, max_results: int = 8, client=None):
        b = src_counter["n"] + 100
        return [
            {
                "title": f"مرجع سياسات الطاقة {b}",
                "url": f"https://policy-{b}-{abs(hash(query)) % 9999}.gov/brief",
                "snippet": "بيانات كمية وتوصيات تنفيذية حتى 2030.",
            }
        ]

    async def fake_wiki(_client, _query: str):
        return [
            {
                "title": "موسوعة الطاقة المستدامة",
                "url": "https://ar.wikipedia.org/wiki/Sustainable_energy_2026",
                "snippet": "إطار نظري وتطبيقي",
                "full_text": "تحليل معمق لمحطات الطاقة الشمسية والرياح والهيدروجين الأخضر وتكامل الشبكات الذكية. " * 18,
            }
        ]

    async def fake_fetch(_client, url: str):
        slug = url.split("//")[-1].replace("/", "_")
        return (
            f"تقرير {slug}",
            f"وثيقة مرجعية من {url} توثق كفاءة الألواح وتخزين البطاريات واقتصاديات الهيدروجين في {slug} بنسبة نمو سنوية 18% وتكلفة رأسمالية منخفضة خلال 2026-2035. " * 18,
        )

    monkeypatch.setattr(dr_mod, "_duckduckgo_search", fake_ddg)
    monkeypatch.setattr(dr_mod, "_bing_html_search", fake_bing)
    monkeypatch.setattr(dr_mod, "_fetch_wikipedia_fallback", fake_wiki)
    monkeypatch.setattr(dr_mod, "_gemini_search_grounding", lambda *_a, **_kw: asyncio.sleep(0, result=("", [])))
    monkeypatch.setattr(dr_mod, "_fetch_page_content", fake_fetch)
    monkeypatch.setattr(dr_mod, "chrome_human_research_journey", lambda *_a, **_kw: asyncio.sleep(0, result={"ok": False, "docs": [], "visited_urls": []}))
    monkeypatch.setattr(dr_mod, "chrome_visit_urls_preview", lambda *_a, **_kw: asyncio.sleep(0, result={"ok": True}))

    res_65 = await run_deep_research(
        "اعملي بحث 65 صفحة عن الطاقة النظيفة في مصر",
        settings=cfg,
        router=router,
        hub=hub,
        visible_chrome=False,
        output_formats=("docx", "md"),
    )
    assert res_65["ok"] is True
    assert res_65["estimated_pages"] >= 60
    assert res_65["docx_estimated_pages"] >= 60
    assert res_65["word_count"] >= 14000
    assert Path(res_65["docx_path"]).is_file()
    assert Path(res_65["md_path"]).is_file()
    assert Path(res_65["checkpoint_path"]).is_file()

    # Check non-redundancy of authored body paragraphs
    md_65 = Path(res_65["md_path"]).read_text(encoding="utf-8")
    body_paras = [
        p.strip()
        for p in md_65.split("\n\n")
        if len(p.strip().split()) >= 12 and not p.strip().startswith(("#", "|", "-", "*", "<!--"))
    ]
    assert len(body_paras) >= 60
    assert len(set(body_paras)) / len(body_paras) >= 0.95

    # 3. Unlimited read_document_full_text across multi-100KB (>200KB) .md & .docx files
    huge_md_path = out_dir / "huge_220kb.md"
    huge_chunk = "فقرة تحليلية مطولة توثق التجربة الميدانية والنتائج الكمية عبر الزمن دون اختصار. "
    huge_body = (
        "# دراسة موسوعية ضخمة\n\n"
        "## الفصل 1: الأسس النظرية\n\n"
        + (huge_chunk * 2800)
        + "\n\n## الفصل 2: التطبيقات العملية\n\n"
        + (huge_chunk * 400)
        + "\n\n## الخاتمة\n\nخاتمة الدراسة.\n"
    )
    assert len(huge_body) > 210_000
    huge_md_path.write_text(huge_body, encoding="utf-8")
    assert huge_md_path.stat().st_size > 350_000

    read_huge_md = read_document_full_text(huge_md_path, max_chars=0)
    assert read_huge_md["ok"] is True
    assert read_huge_md["truncated"] is False
    assert read_huge_md["total_chars"] > 210_000
    assert len(read_huge_md["text"]) > 210_000
    assert read_huge_md["last_chapter_num"] == 2

    read_big_docx = read_document_full_text(res_65["docx_path"], max_chars=0)
    assert read_big_docx["ok"] is True
    assert read_big_docx["estimated_pages"] >= 60
    assert read_big_docx["last_chapter_num"] >= 10

    # 4. Restart-safe DB discovery + resuming/extending existing .md & standalone .docx
    seed_md = out_dir / "seed_grid_research.md"
    seed_md.write_text(
        "# الشبكات الذكية وتخزين الطاقة\n\n"
        "## فهرس المحتويات\n\n"
        "- **الفصل 1: معمارية الشبكات الذكية**\n"
        "- **الفصل 2: نظم البطاريات المتقدمة**\n"
        "- الخاتمة والتوصيات\n\n"
        "## الفصل 1: معمارية الشبكات الذكية\n\n"
        "محتوى الفصل الأول الأصلي الفريد عن العدادات الذكية والتحكم التلقائي.\n\n"
        "## الفصل 2: نظم البطاريات المتقدمة\n\n"
        "محتوى الفصل الثاني الأصلي الفريد عن بطاريات الليثيوم فوسفات الحديد.\n\n"
        "## الخاتمة والتوصيات\n\n"
        "توصيات ختامية أصلية للبحث.\n\n"
        "## المصادر والمراجع\n\n"
        "- [1] مرجع شبكات أولي (grid.org, wave 1) — https://grid.org/base\n",
        encoding="utf-8",
    )

    db = SoonyDB(tmp_path / "cont_restart.db")
    try:
        db.upsert_media_artifact("md", str(seed_md), title="الشبكات الذكية", prompt="بحث الشبكات الذكية")
        found_via_db = find_latest_continuable_document("الشبكات", outputs_dir=tmp_path / "empty_out", db=db)
        assert found_via_db == seed_md
    finally:
        db.close()

    cont_md_res = await run_deep_research(
        "كملي 8 صفحات على البحث عن الشبكات الذكية",
        settings=cfg,
        router=router,
        hub=hub,
        visible_chrome=False,
        continue_from=seed_md,
        extend_pages=8,
        output_formats=("docx", "md"),
    )
    assert cont_md_res["ok"] is True
    assert cont_md_res["is_continuation"] is True
    assert cont_md_res["previous_chapters_count"] == 2
    assert cont_md_res["added_chapters_count"] >= 1
    merged_md = Path(cont_md_res["md_path"]).read_text(encoding="utf-8")
    assert merged_md.count("الفصل 1: معمارية الشبكات الذكية") >= 1
    assert "محتوى الفصل الأول الأصلي الفريد عن العدادات الذكية" in merged_md
    assert "محتوى الفصل الثاني الأصلي الفريد عن بطاريات الليثيوم فوسفات الحديد" in merged_md
    assert "## الفصل 3:" in merged_md
    assert merged_md.index("## الفصل 3:") < merged_md.index("## الخاتمة والتوصيات")
    assert merged_md.index("## الخاتمة والتوصيات") < merged_md.index("## المصادر والمراجع")

    # Standalone .docx continuation preserves original chapters and appends Ch 3+ before Conclusion
    standalone_docx = out_dir / "standalone_water_report.docx"
    wdoc = docx.Document()
    wdoc.add_heading("تحلية المياه بالطاقة الشمسية", level=0)
    wdoc.add_heading("الفصل 1: تقنيات التناضح العكسي", level=1)
    wdoc.add_paragraph("نص الفصل الأول الأصلي الخاص بمحطات التناضح العكسي.")
    wdoc.add_heading("الفصل 2: كفاءة استهلاك الكهرباء", level=1)
    wdoc.add_paragraph("نص الفصل الثاني الأصلي الخاص باسترجاع الطاقة.")
    wdoc.add_heading("الخاتمة", level=1)
    wdoc.add_paragraph("خاتمة الملف الأصلي.")
    wdoc.save(str(standalone_docx))

    cont_docx_res = await run_deep_research(
        "زودي 6 صفحات على ملف تحلية المياه",
        settings=cfg,
        router=router,
        hub=hub,
        visible_chrome=False,
        continue_from=standalone_docx,
        extend_pages=6,
        output_formats=("docx",),
    )
    assert cont_docx_res["ok"] is True and cont_docx_res["is_continuation"] is True
    docx_after = read_document_full_text(standalone_docx, max_chars=0)
    assert docx_after["ok"] is True
    assert "نص الفصل الأول الأصلي الخاص بمحطات التناضح العكسي." in docx_after["text"]
    assert "نص الفصل الثاني الأصلي الخاص باسترجاع الطاقة." in docx_after["text"]
    assert 1 in docx_after["chapter_numbers"] and 2 in docx_after["chapter_numbers"]
    assert any(ch >= 3 for ch in docx_after["chapter_numbers"])
    assert docx_after["text"].index("الفصل 3") < docx_after["text"].index("الخاتمة")

    # 5. ComputerUseAgent continuation planning + write_word_document append_mode + word_design reuse
    agent = ComputerUseAgent(hub=hub, router=router, safety=SafetyGate(hub))
    agent._last_output_path = str(standalone_docx)
    plan_cont = await agent._plan_steps("كملي على آخر بحث وزودي 20 صفحة كمان", cfg)
    assert [s["action"] for s in plan_cont] == ["deep_research", "word_design"]
    assert plan_cont[0]["params"]["continue_from"] == str(standalone_docx)
    assert plan_cont[0]["params"]["extend_pages"] == 20

    wd_append = await write_word_document(
        "ملحق التشغيل والصيانة",
        research_text="## الفصل 10: خطة الصيانة الدورية\n\nفحص الأغشية والمضخات أسبوعياً.\n",
        settings=cfg,
        router=router,
        hub=hub,
        outputs_dir=out_dir,
        open_visible=False,
        append_mode=True,
        existing_path=standalone_docx,
    )
    assert wd_append["ok"] is True
    after_append = read_document_full_text(standalone_docx, max_chars=0)
    assert "نص الفصل الأول الأصلي الخاص بمحطات التناضح العكسي." in after_append["text"]
    assert "فحص الأغشية والمضخات أسبوعياً." in after_append["text"]

    # word_design reuses pre-generated deep_research docx instead of overwriting it
    agent._last_research_meta = {"docx_path": str(res_65["docx_path"]), "files": {"docx": str(res_65["docx_path"])}}
    orig_size = Path(res_65["docx_path"]).stat().st_size
    wd_reuse_msg = await agent._run_single_step(
        "word_design",
        {"topic": "الطاقة النظيفة", "visible": False},
        cfg,
    )
    assert str(res_65["docx_path"]) in wd_reuse_msg
    assert Path(res_65["docx_path"]).stat().st_size == orig_size

    hub.close()


@pytest.mark.asyncio
async def test_v1417_cua_grounded_honesty_guards(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    hub = EventHub()
    router = LLMRouter(hub)
    gate = SafetyGate(hub)
    agent = ComputerUseAgent(hub=hub, router=router, safety=gate)
    cfg = SoonySettings(
        gemini_api_key="fake-key",
        outputs_dir=str(tmp_path),
        allowed_directories=[str(tmp_path)],
    )

    plan_prompts: list[str] = []

    async def fake_plan_gen(prompt: str, **_kw):
        plan_prompts.append(prompt)
        return LLMReply(
            text='[{"action": "delete_file", "params": {"path": "x.txt"}, "description": "حذف ملف"}]',
            provider="mock",
            model_used="mock",
            speed_tier="balanced",
            latency_ms=5.0,
        )

    monkeypatch.setattr(router, "generate", fake_plan_gen)
    steps = await agent._plan_steps("امسح الملف x.txt", cfg)
    assert len(steps) == 1
    assert any("[GROUNDED_HONESTY & ZERO_HALLUCINATION]" in p for p in plan_prompts)

    # All steps denied -> execute_goal returns ok=False instead of fake success
    async def deny_confirm(*_a, **_kw) -> bool:
        return False

    monkeypatch.setattr(gate, "request_confirmation", deny_confirm)
    denied_res = await agent.execute_goal("امسح الملف x.txt", cfg)
    assert denied_res["ok"] is False
    assert "لم يتم تنفيذ" in denied_res["message"]

    # Coding loop blocks premature done after a failed step when verified is not set
    coding_turns = {"n": 0}
    coding_prompts: list[str] = []

    async def fake_coding_gen(prompt: str, **_kw):
        coding_prompts.append(prompt)
        coding_turns["n"] += 1
        if coding_turns["n"] == 1:
            txt = '{"thought": "run check", "action": "verify_command", "params": {"command": "pytest"}, "description": "تشغيل فحص"}'
        else:
            txt = '{"thought": "claim done", "action": "done", "params": {"summary": "تم"}, "description": "إنهاء"}'
        return LLMReply(text=txt, provider="mock", model_used="mock", speed_tier="balanced", latency_ms=5.0)

    async def fake_coding_step(action: str, _params: dict, _s: SoonySettings) -> str:
        return "فشل الاختبار (exit=1)"

    monkeypatch.setattr(router, "generate", fake_coding_gen)
    monkeypatch.setattr(agent, "_run_single_step", fake_coding_step)
    coding_res = await agent._run_coding_agent_loop("صلح الكود في test.py", cfg, max_steps=2)
    assert coding_res["ok"] is False
    assert any("[GROUNDED_HONESTY & ZERO_HALLUCINATION]" in p for p in coding_prompts)

    # Restore original _run_single_step? Use a fresh agent instance to test chrome_google_search non-fabrication
    agent2 = ComputerUseAgent(hub=hub, router=router, safety=gate)
    agent2._last_research_text = "stale"

    async def empty_cdp(*_a, **_kw):
        return {"ok": True, "summary_text": ""}

    async def empty_ws(*_a, **_kw):
        return {"ok": False, "answer": ""}

    monkeypatch.setattr("agent.cua.chrome_visible_google_search", empty_cdp)
    monkeypatch.setattr("agent.cua.web_search_and_fact_check", empty_ws)
    srch_msg = await agent2._run_single_step("chrome_google_search", {"query": "Soony benchmark"}, cfg)
    assert agent2._last_research_text == ""
    assert (
        "could not extract a verified text summary" in srch_msg
        or "تعذر استخلاص ملخص نصي مؤكد" in srch_msg
    )

    hub.close()



