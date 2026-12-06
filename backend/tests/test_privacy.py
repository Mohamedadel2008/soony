from __future__ import annotations

from config import SoonySettings
from vision.privacy import check_screen_privacy


def test_incognito_blocks_screen_even_when_forced() -> None:
    cfg = SoonySettings(incognito=True, screen_awareness=True)
    res = check_screen_privacy(cfg, force_screen=True, process_name="Code.exe", window_title="main.py")
    assert res.allowed is False
    assert "الخفي" in res.reason


def test_privacy_blacklist_blocks_sensitive_windows() -> None:
    cfg = SoonySettings(incognito=False, screen_awareness=True)
    res_pw = check_screen_privacy(cfg, process_name="Bitwarden.exe", window_title="Bitwarden")
    assert res_pw.allowed is False

    res_bank = check_screen_privacy(cfg, process_name="chrome.exe", window_title="CIB Online Banking - Chrome")
    assert res_bank.allowed is False

    res_inprivate = check_screen_privacy(cfg, process_name="msedge.exe", window_title="New tab - InPrivate")
    assert res_inprivate.allowed is False

    res_ok = check_screen_privacy(cfg, process_name="WINWORD.EXE", window_title="Report.docx - Word")
    assert res_ok.allowed is True
