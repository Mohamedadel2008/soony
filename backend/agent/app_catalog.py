"""PC Application Catalog, Discovery Scanner & Universal App Integration Recipes.

Scans Windows Registry (Uninstall + App Paths), Microsoft Store UWP (Get-StartApps),
Start Menu / Desktop shortcuts (.lnk / .url), custom drives (E:\\app for work, E:\\games),
and PATH CLI tools, persisting enriched entries + integration recipes into SoonyDB.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from powershell import run_powershell_capture

_AR_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670]")
_SCAN_CACHE: tuple[float, list[dict[str, Any]]] | None = None
_SCAN_TTL_SEC = 180.0

_SKIP_EXE_WORDS = (
    "uninstall",
    "unins000",
    "uninst",
    "redist",
    "vcredist",
    "vc_redist",
    "directx",
    "dxsetup",
    "crashreport",
    "crashhandler",
    "updater",
    "update.exe",
    "helper",
    "cleanup",
    "activation",
    "keygen",
    "patcher",
    "إلغاء التثبيت",
)


def _norm(text: str) -> str:
    clean = _AR_DIACRITICS.sub("", (text or "").strip().lower())
    return (
        clean.replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ة", "ه")
        .replace("ى", "ي")
    )


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (text or "").strip().lower()).strip("_")
    return s[:90] or "app"


def _expand(raw: str) -> str:
    return os.path.expandvars(os.path.expanduser(raw))


# Concrete integration profiles for actual installed PC software + standard Windows tools
APP_INTEGRATION_RECIPES: dict[str, dict[str, Any]] = {
    # ---------------- Adobe Creative Cloud 2025 & Design ----------------
    "photoshop": {
        "name": "Adobe Photoshop 2025",
        "category": "creative",
        "aliases": ["photoshop", "adobe photoshop", "photoshop 2025", "فوتوشوب", "ادوبي فوتوشوب", "الفتوشوب", "ps"],
        "candidate_paths": [
            r"E:\app for work\Adobe Photoshop 2025\Photoshop.exe",
            r"C:\Program Files\Adobe\Adobe Photoshop 2025\Photoshop.exe",
            r"C:\Program Files\Adobe\Adobe Photoshop 2024\Photoshop.exe",
        ],
        "window_titles": ["Photoshop", "Adobe Photoshop"],
        "capabilities": {"com": True, "jsx": True, "uia": True, "hotkeys": True, "open_file_cli": True},
        "integration_recipe": {
            "strategy": "com_and_uia",
            "com_progid": "Photoshop.Application",
            "hotkeys": {
                "new": ["ctrl", "n"],
                "open": ["ctrl", "o"],
                "save": ["ctrl", "s"],
                "export_as": ["ctrl", "alt", "shift", "w"],
                "undo": ["ctrl", "z"],
                "deselect": ["ctrl", "d"],
                "free_transform": ["ctrl", "t"],
                "new_layer": ["ctrl", "shift", "n"],
            },
            "notes": "Supports COM DoJavaScript / open(path), opening PSD/PNG directly via CLI, and UIA toolbar/dialog control.",
        },
    },
    "illustrator": {
        "name": "Adobe Illustrator 2025",
        "category": "creative",
        "aliases": ["illustrator", "adobe illustrator", "illustrator 2025", "اليستريتور", "الاليستريتور", "ai"],
        "candidate_paths": [
            r"E:\app for work\Adobe Illustrator 2025\Support Files\Contents\Windows\Illustrator.exe",
            r"C:\Program Files\Adobe\Adobe Illustrator 2025\Support Files\Contents\Windows\Illustrator.exe",
        ],
        "window_titles": ["Illustrator", "Adobe Illustrator"],
        "capabilities": {"com": True, "jsx": True, "uia": True, "hotkeys": True, "open_file_cli": True},
        "integration_recipe": {
            "strategy": "com_and_uia",
            "com_progid": "Illustrator.Application",
            "hotkeys": {
                "new": ["ctrl", "n"],
                "open": ["ctrl", "o"],
                "save": ["ctrl", "s"],
                "export": ["ctrl", "alt", "e"],
                "undo": ["ctrl", "z"],
                "outline_mode": ["ctrl", "y"],
            },
            "notes": "Supports AI/SVG/PDF CLI file opening, COM DoJavaScript, and UIA dialogs.",
        },
    },
    "indesign": {
        "name": "Adobe InDesign 2025",
        "category": "creative",
        "aliases": ["indesign", "adobe indesign", "indesign 2025", "انديزاين", "ان ديزاين"],
        "candidate_paths": [
            r"E:\app for work\Adobe InDesign 2025\InDesign.exe",
            r"C:\Program Files\Adobe\Adobe InDesign 2025\InDesign.exe",
        ],
        "window_titles": ["InDesign", "Adobe InDesign"],
        "capabilities": {"com": True, "jsx": True, "uia": True, "hotkeys": True, "open_file_cli": True},
        "integration_recipe": {
            "strategy": "com_and_uia",
            "com_progid": "InDesign.Application",
            "hotkeys": {
                "new": ["ctrl", "n"],
                "save": ["ctrl", "s"],
                "export": ["ctrl", "e"],
                "place": ["ctrl", "d"],
                "preview": ["w"],
            },
        },
    },
    "premiere_pro": {
        "name": "Adobe Premiere Pro 2025",
        "category": "video_audio",
        "aliases": ["premiere", "premiere pro", "adobe premiere", "premiere pro 2025", "بريمير", "بريمير برو", "ادوبي بريمير"],
        "candidate_paths": [
            r"E:\app for work\Adobe Premiere Pro 2025\Adobe Premiere Pro.exe",
            r"C:\Program Files\Adobe\Adobe Premiere Pro 2025\Adobe Premiere Pro.exe",
        ],
        "window_titles": ["Premiere Pro", "Adobe Premiere Pro"],
        "capabilities": {"uia": True, "hotkeys": True, "open_file_cli": True},
        "integration_recipe": {
            "strategy": "uia_and_hotkeys",
            "hotkeys": {
                "import": ["ctrl", "i"],
                "export": ["ctrl", "m"],
                "save": ["ctrl", "s"],
                "play_pause": ["space"],
                "razor_tool": ["c"],
                "selection_tool": ["v"],
            },
        },
    },
    "adobe_xd": {
        "name": "Adobe XD",
        "category": "creative",
        "aliases": ["adobe xd", "xd", "ادوبي اكس دي"],
        "candidate_paths": [],
        "window_titles": ["Adobe XD"],
        "capabilities": {"uwp": True, "uia": True, "hotkeys": True},
        "integration_recipe": {
            "strategy": "uwp_and_uia",
            "hotkeys": {"new": ["ctrl", "n"], "preview": ["ctrl", "enter"], "export": ["ctrl", "e"], "save": ["ctrl", "s"]},
        },
    },
    # ---------------- IDEs, Code & Databases ----------------
    "vscode": {
        "name": "Visual Studio Code",
        "category": "ide",
        "aliases": ["vscode", "vs code", "visual studio code", "في اس كود", "كود", "فيجوال ستوديو كود"],
        "candidate_paths": [
            r"E:\app for work\Microsoft VS Code\Code.exe",
            r"%LocalAppData%\Programs\Microsoft VS Code\Code.exe",
        ],
        "window_titles": ["Visual Studio Code"],
        "capabilities": {"cli": True, "open_folder_cli": True, "uia": True, "hotkeys": True},
        "integration_recipe": {
            "strategy": "cli_and_uia",
            "cli_open_flag": "-r",
            "hotkeys": {
                "command_palette": ["ctrl", "shift", "p"],
                "quick_open": ["ctrl", "p"],
                "terminal": ["ctrl", "`"],
                "save": ["ctrl", "s"],
                "search": ["ctrl", "shift", "f"],
                "run": ["f5"],
            },
        },
    },
    "cursor": {
        "name": "Cursor",
        "category": "ide",
        "aliases": ["cursor", "cursor ide", "كيرسور"],
        "candidate_paths": [
            r"E:\app for work\cursor\Cursor.exe",
            r"%LocalAppData%\Programs\cursor\Cursor.exe",
        ],
        "window_titles": ["Cursor"],
        "capabilities": {"cli": True, "open_folder_cli": True, "uia": True, "hotkeys": True},
        "integration_recipe": {
            "strategy": "cli_and_uia",
            "hotkeys": {
                "command_palette": ["ctrl", "shift", "p"],
                "quick_open": ["ctrl", "p"],
                "ai_chat": ["ctrl", "l"],
                "composer": ["ctrl", "i"],
                "terminal": ["ctrl", "`"],
                "save": ["ctrl", "s"],
            },
        },
    },
    "antigravity": {
        "name": "Antigravity",
        "category": "ide",
        "aliases": ["antigravity", "انتجراف", "انتجرافيتي", "انتيجرافيتي", "agy"],
        "candidate_paths": [
            r"%LocalAppData%\Programs\AYO\Antigravity.exe",
            r"%LocalAppData%\Programs\Antigravity\Antigravity.exe",
        ],
        "window_titles": ["Antigravity"],
        "capabilities": {"cli": True, "open_folder_cli": True, "uia": True, "hotkeys": True},
        "integration_recipe": {
            "strategy": "cli_and_uia",
            "hotkeys": {
                "command_palette": ["ctrl", "shift", "p"],
                "quick_open": ["ctrl", "p"],
                "terminal": ["ctrl", "`"],
                "save": ["ctrl", "s"],
            },
        },
    },
    "android_studio": {
        "name": "Android Studio",
        "category": "ide",
        "aliases": ["android studio", "اندرويد ستوديو", "androidstudio"],
        "candidate_paths": [
            r"E:\app for work\Android studio\bin\studio64.exe",
            r"C:\Program Files\Android\Android Studio\bin\studio64.exe",
        ],
        "window_titles": ["Android Studio"],
        "capabilities": {"cli": True, "open_folder_cli": True, "uia": True, "hotkeys": True},
        "integration_recipe": {
            "strategy": "cli_and_uia",
            "hotkeys": {
                "search_everywhere": ["shift", "shift"],
                "run": ["shift", "f10"],
                "build": ["ctrl", "f9"],
                "terminal": ["alt", "f12"],
                "save": ["ctrl", "s"],
            },
        },
    },
    "intellij_idea": {
        "name": "IntelliJ IDEA",
        "category": "ide",
        "aliases": ["intellij", "intellij idea", "idea", "انتلي جي", "انتليجاي"],
        "candidate_paths": [
            r"E:\app for work\IntelliJ IDEA Community Edition 2025.2.6.1\bin\idea64.exe",
        ],
        "window_titles": ["IntelliJ IDEA"],
        "capabilities": {"cli": True, "open_folder_cli": True, "uia": True, "hotkeys": True},
        "integration_recipe": {
            "strategy": "cli_and_uia",
            "hotkeys": {
                "find_action": ["ctrl", "shift", "a"],
                "run": ["shift", "f10"],
                "build": ["ctrl", "f9"],
                "terminal": ["alt", "f12"],
                "save": ["ctrl", "s"],
            },
        },
    },
    "postgresql": {
        "name": "PostgreSQL 18",
        "category": "dev",
        "aliases": ["postgresql", "postgres", "postgresql 18", "pgadmin", "بوستجريس", "بوستجري"],
        "candidate_paths": [
            r"C:\Program Files\PostgreSQL\18\bin\psql.exe",
            r"C:\Program Files\PostgreSQL\18\pgAdmin 4\runtime\pgAdmin4.exe",
            r"C:\Program Files\PostgreSQL\17\bin\psql.exe",
        ],
        "window_titles": ["pgAdmin", "psql", "PostgreSQL"],
        "capabilities": {"cli": True, "service": "postgresql-x64-18", "uia": True},
        "integration_recipe": {
            "strategy": "cli",
            "cli_bin": "psql",
            "notes": "Inspect databases via psql CLI or open pgAdmin 4 UI.",
        },
    },
    "nodejs": {
        "name": "Node.js",
        "category": "dev",
        "aliases": ["node", "nodejs", "node.js", "npm", "نود", "نود جي اس"],
        "candidate_paths": [
            r"E:\app for work\node.exe",
            r"C:\Program Files\nodejs\node.exe",
        ],
        "window_titles": ["Node.js"],
        "capabilities": {"cli": True, "repl": True},
        "integration_recipe": {"strategy": "cli", "cli_bin": "node"},
    },
    "ripgrep": {
        "name": "RipGrep",
        "category": "dev",
        "aliases": ["ripgrep", "rg", "ريب جريب"],
        "candidate_paths": [],
        "window_titles": [],
        "capabilities": {"cli": True, "fast_code_search": True},
        "integration_recipe": {"strategy": "cli", "cli_bin": "rg"},
    },
    # ---------------- Video, Audio & Streaming ----------------
    "capcut": {
        "name": "CapCut",
        "category": "video_audio",
        "aliases": ["capcut", "كاب كات", "كابكت"],
        "candidate_paths": [
            r"%LocalAppData%\CapCut\Apps\CapCut.exe",
        ],
        "window_titles": ["CapCut"],
        "capabilities": {"uia": True, "hotkeys": True},
        "integration_recipe": {
            "strategy": "uia_and_hotkeys",
            "hotkeys": {"play_pause": ["space"], "split": ["ctrl", "b"], "export": ["ctrl", "e"], "undo": ["ctrl", "z"]},
        },
    },
    "obs_studio": {
        "name": "OBS Studio",
        "category": "video_audio",
        "aliases": ["obs", "obs studio", "او بي اس", "او بي اس ستوديو"],
        "candidate_paths": [
            r"E:\app for work\obs-studio\bin\64bit\obs64.exe",
            r"C:\Program Files\obs-studio\bin\64bit\obs64.exe",
        ],
        "window_titles": ["OBS"],
        "capabilities": {"cli": True, "uia": True, "hotkeys": True},
        "integration_recipe": {
            "strategy": "cli_and_uia",
            "cli_flags": ["--startrecording", "--startstreaming", "--minimize-to-tray"],
            "notes": "Launch OBS cleanly with obs64.exe or focus window + click Start Recording / Virtual Camera via UIA.",
        },
    },
    "blackmagic_raw_player": {
        "name": "Blackmagic RAW Player",
        "category": "video_audio",
        "aliases": ["blackmagic raw player", "braw", "بلاك ماجيك"],
        "candidate_paths": [
            r"C:\Program Files\Blackmagic Design\Blackmagic RAW\Blackmagic RAW Player\Blackmagic RAW Player.exe",
        ],
        "window_titles": ["Blackmagic RAW Player"],
        "capabilities": {"uia": True, "open_file_cli": True},
        "integration_recipe": {"strategy": "uia_and_cli"},
    },
    "ffmpeg": {
        "name": "FFmpeg",
        "category": "video_audio",
        "aliases": ["ffmpeg", "ffprobe", "اف اف امبج"],
        "candidate_paths": [],
        "window_titles": [],
        "capabilities": {"cli": True, "video_encoding": True, "audio_extract": True},
        "integration_recipe": {"strategy": "cli", "cli_bin": "ffmpeg"},
    },
    # ---------------- Microsoft Office + Visio ----------------
    "word": {
        "name": "Microsoft Word",
        "category": "office",
        "aliases": ["word", "microsoft word", "winword", "وورد", "الورد", "مايكروسوفت وورد"],
        "candidate_paths": [
            r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE",
            r"C:\Program Files (x86)\Microsoft Office\root\Office16\WINWORD.EXE",
        ],
        "window_titles": ["Word", "Microsoft Word"],
        "capabilities": {"com": True, "uia": True, "hotkeys": True, "open_file_cli": True},
        "integration_recipe": {
            "strategy": "com_and_uia",
            "com_progid": "Word.Application",
            "hotkeys": {"new": ["ctrl", "n"], "save": ["ctrl", "s"], "bold": ["ctrl", "b"], "select_all": ["ctrl", "a"], "next_page": ["ctrl", "pagedown"], "prev_page": ["ctrl", "pageup"]},
        },
    },
    "excel": {
        "name": "Microsoft Excel",
        "category": "office",
        "aliases": ["excel", "microsoft excel", "اكسيل", "اكسل", "الاكسل", "إكسيل"],
        "candidate_paths": [
            r"C:\Program Files\Microsoft Office\root\Office16\EXCEL.EXE",
            r"C:\Program Files (x86)\Microsoft Office\root\Office16\EXCEL.EXE",
        ],
        "window_titles": ["Excel", "Microsoft Excel"],
        "capabilities": {"com": True, "uia": True, "hotkeys": True, "open_file_cli": True},
        "integration_recipe": {
            "strategy": "com_and_uia",
            "com_progid": "Excel.Application",
            "hotkeys": {"new": ["ctrl", "n"], "save": ["ctrl", "s"], "next_sheet": ["ctrl", "pagedown"], "prev_sheet": ["ctrl", "pageup"], "find": ["ctrl", "f"]},
        },
    },
    "powerpoint": {
        "name": "Microsoft PowerPoint",
        "category": "office",
        "aliases": ["powerpoint", "microsoft powerpoint", "powerpnt", "باوربوينت", "باور بوينت"],
        "candidate_paths": [
            r"C:\Program Files\Microsoft Office\root\Office16\POWERPNT.EXE",
            r"C:\Program Files (x86)\Microsoft Office\root\Office16\POWERPNT.EXE",
        ],
        "window_titles": ["PowerPoint", "Microsoft PowerPoint"],
        "capabilities": {"com": True, "uia": True, "hotkeys": True, "open_file_cli": True},
        "integration_recipe": {
            "strategy": "com_and_uia",
            "com_progid": "PowerPoint.Application",
            "hotkeys": {"new_slide": ["ctrl", "m"], "save": ["ctrl", "s"], "present": ["f5"]},
        },
    },
    "visio": {
        "name": "Microsoft Visio",
        "category": "office",
        "aliases": ["visio", "microsoft visio", "فيزيو"],
        "candidate_paths": [
            r"C:\Program Files\Microsoft Office\root\Office16\VISIO.EXE",
            r"C:\Program Files (x86)\Microsoft Office\root\Office16\VISIO.EXE",
        ],
        "window_titles": ["Visio", "Microsoft Visio"],
        "capabilities": {"com": True, "uia": True, "hotkeys": True, "open_file_cli": True},
        "integration_recipe": {
            "strategy": "com_and_uia",
            "com_progid": "Visio.Application",
            "hotkeys": {"new": ["ctrl", "n"], "save": ["ctrl", "s"], "next_page": ["ctrl", "pagedown"], "prev_page": ["ctrl", "pageup"]},
        },
    },
    # ---------------- AI Assistants, Comms & Productivity ----------------
    "chatgpt": {
        "name": "ChatGPT",
        "category": "ai_assistant",
        "aliases": ["chatgpt", "chat gpt", "شات جي بي تي", "شاتي جي بي تي", "جي بي تي"],
        "candidate_paths": [],
        "window_titles": ["ChatGPT"],
        "capabilities": {"uwp": True, "uia": True, "hotkeys": True},
        "integration_recipe": {"strategy": "uwp_and_uia", "hotkeys": {"new_chat": ["ctrl", "shift", "o"], "focus_input": ["shift", "esc"]}},
    },
    "claude": {
        "name": "Claude",
        "category": "ai_assistant",
        "aliases": ["claude", "كلود"],
        "candidate_paths": [r"%LocalAppData%\AnthropicClaude\claude.exe"],
        "window_titles": ["Claude"],
        "capabilities": {"uia": True, "hotkeys": True},
        "integration_recipe": {"strategy": "uia_and_hotkeys", "hotkeys": {"new_chat": ["ctrl", "k"]}},
    },
    "copilot": {
        "name": "Microsoft Copilot",
        "category": "ai_assistant",
        "aliases": ["copilot", "microsoft copilot", "كوبيلوت"],
        "candidate_paths": [],
        "window_titles": ["Copilot"],
        "capabilities": {"uwp": True, "uia": True},
        "integration_recipe": {"strategy": "uwp_and_uia"},
    },
    "perplexity": {
        "name": "Perplexity",
        "category": "ai_assistant",
        "aliases": ["perplexity", "بيربليكسيتي"],
        "candidate_paths": [],
        "window_titles": ["Perplexity"],
        "capabilities": {"uwp": True, "uia": True},
        "integration_recipe": {"strategy": "uwp_and_uia"},
    },
    "qwen_chat": {
        "name": "Qwen Chat",
        "category": "ai_assistant",
        "aliases": ["qwen", "qwen chat", "كوين"],
        "candidate_paths": [],
        "window_titles": ["Qwen"],
        "capabilities": {"uwp": True, "uia": True},
        "integration_recipe": {"strategy": "uwp_and_uia"},
    },
    "deepseek": {
        "name": "DeepSeek",
        "category": "ai_assistant",
        "aliases": ["deepseek", "ديب سيك"],
        "candidate_paths": [],
        "window_titles": ["DeepSeek"],
        "capabilities": {"uwp": True, "uia": True},
        "integration_recipe": {"strategy": "uwp_and_uia"},
    },
    "zoom": {
        "name": "Zoom Workplace",
        "category": "comms",
        "aliases": ["zoom", "zoom workplace", "زوم"],
        "candidate_paths": [
            r"%AppData%\Zoom\bin\Zoom.exe",
            r"C:\Program Files\Zoom\bin\Zoom.exe",
        ],
        "window_titles": ["Zoom", "Zoom Workplace"],
        "capabilities": {"uia": True, "hotkeys": True, "uri_scheme": "zoommtg:"},
        "integration_recipe": {"strategy": "uia_and_hotkeys", "hotkeys": {"mute_toggle": ["alt", "a"], "video_toggle": ["alt", "v"], "share_screen": ["alt", "s"]}},
    },
    "anydesk": {
        "name": "AnyDesk",
        "category": "comms",
        "aliases": ["anydesk", "اني ديسك", "أني ديسك"],
        "candidate_paths": [
            r"C:\Program Files (x86)\AnyDesk\AnyDesk.exe",
            r"C:\Program Files\AnyDesk\AnyDesk.exe",
        ],
        "window_titles": ["AnyDesk"],
        "capabilities": {"cli": True, "uia": True},
        "integration_recipe": {"strategy": "cli_and_uia"},
    },
    "ticktick": {
        "name": "TickTick",
        "category": "utility",
        "aliases": ["ticktick", "تيك تيك"],
        "candidate_paths": [
            r"%LocalAppData%\Programs\TickTick\TickTick.exe",
            r"C:\Program Files (x86)\TickTick\TickTick.exe",
        ],
        "window_titles": ["TickTick"],
        "capabilities": {"uia": True, "hotkeys": True},
        "integration_recipe": {"strategy": "uia_and_hotkeys", "hotkeys": {"quick_add": ["ctrl", "shift", "a"]}},
    },
    # ---------------- Utilities ----------------
    "winrar": {
        "name": "WinRAR",
        "category": "utility",
        "aliases": ["winrar", "winrar 7.20", "rar", "وينرار", "وين رار"],
        "candidate_paths": [
            r"E:\app for work\winrar\WinRAR.exe",
            r"C:\Program Files\WinRAR\WinRAR.exe",
        ],
        "window_titles": ["WinRAR"],
        "capabilities": {"cli": True, "archive_extract": True, "uia": True},
        "integration_recipe": {"strategy": "cli_and_uia", "cli_extract_cmd": ["x", "-y"]},
    },
    "bcuninstaller": {
        "name": "Bulk Crap Uninstaller",
        "category": "utility",
        "aliases": ["bcuninstaller", "bulk crap uninstaller", "bcu"],
        "candidate_paths": [r"E:\app for work\BCUninstaller\BCUninstaller.exe"],
        "window_titles": ["Bulk Crap Uninstaller", "BCUninstaller"],
        "capabilities": {"uia": True, "cli": True},
        "integration_recipe": {"strategy": "uia"},
    },
    "revo_uninstaller": {
        "name": "Revo Uninstaller Pro",
        "category": "utility",
        "aliases": ["revo", "revo uninstaller", "revo uninstaller pro", "ريفو"],
        "candidate_paths": [
            r"C:\Program Files\VS Revo Group\Revo Uninstaller Pro\RevoUninPro.exe",
            r"C:\Program Files\VS Revo Group\Revo Uninstaller\RevoUnin.exe",
        ],
        "window_titles": ["Revo Uninstaller"],
        "capabilities": {"uia": True},
        "integration_recipe": {"strategy": "uia"},
    },
    "awqat_salaat": {
        "name": "Awqat Salaat WinUI",
        "category": "utility",
        "aliases": ["awqat salaat", "awqat salaat winui", "اوقات الصلاه", "مواقيت الصلاه"],
        "candidate_paths": [],
        "window_titles": ["Awqat Salaat", "أوقات الصلاة"],
        "capabilities": {"uwp": True, "uia": True},
        "integration_recipe": {"strategy": "uwp_and_uia"},
    },
    # ---------------- Games & Emulators ----------------
    "bluestacks": {
        "name": "BlueStacks 5",
        "category": "emulator",
        "aliases": ["bluestacks", "bluestacks 5", "بلوستاكس", "محاكي بلوستاكس"],
        "candidate_paths": [
            r"C:\Program Files\BlueStacks_nxt\HD-Player.exe",
            r"C:\Program Files\BlueStacks\HD-Player.exe",
        ],
        "window_titles": ["BlueStacks", "BlueStacks App Player"],
        "capabilities": {"cli": True, "adb": True, "uia": True},
        "integration_recipe": {"strategy": "uia_and_adb"},
    },
    "blur": {
        "name": "Blur",
        "category": "game",
        "aliases": ["blur", "بلور", "لعبه blur", "لعبه بلور"],
        "candidate_paths": [r"E:\games\Blur\Blur.exe"],
        "window_titles": ["Blur"],
        "capabilities": {"uia": True},
        "integration_recipe": {"strategy": "launch_exe"},
    },
    "pes_2021": {
        "name": "eFootball PES 2021",
        "category": "game",
        "aliases": ["pes 2021", "pes2021", "efootball pes 2021", "بيس 2021", "بيس", "اي فوتبول"],
        "candidate_paths": [r"E:\games\eFootball PES 2021\PES2021.exe"],
        "window_titles": ["eFootball PES 2021"],
        "capabilities": {"uia": True},
        "integration_recipe": {"strategy": "launch_exe"},
    },
    "ac_odyssey": {
        "name": "Assassin's Creed Odyssey",
        "category": "game",
        "aliases": ["assassins creed odyssey", "assassin's creed odyssey", "odyssey", "اساسنز كريد اوديسي", "اوديسي"],
        "candidate_paths": [r"E:\games\Assassin's Creed - Odyssey\ACOdyssey.exe"],
        "window_titles": ["Assassin's Creed Odyssey"],
        "capabilities": {"uia": True},
        "integration_recipe": {"strategy": "launch_exe"},
    },
    "ac3": {
        "name": "Assassin's Creed III",
        "category": "game",
        "aliases": ["assassins creed 3", "assassin's creed iii", "ac3", "اساسنز كريد 3"],
        "candidate_paths": [
            r"E:\games\Assassins Creed III\AC3SP.exe",
            r"E:\games\Assassins Creed III\AssassinsCreed3.exe",
        ],
        "window_titles": ["Assassin's Creed III"],
        "capabilities": {"uia": True},
        "integration_recipe": {"strategy": "launch_exe"},
    },
    "stronghold_crusader": {
        "name": "Stronghold Crusader",
        "category": "game",
        "aliases": ["stronghold", "stronghold crusader", "صلاح الدين", "سترونج هولد", "لعبه صلاح الدين"],
        "candidate_paths": [
            r"E:\games\صلاح الدين Stronghold Crusader\Stronghold Crusader.exe",
            r"E:\games\صلاح الدين Stronghold Crusader\Stronghold_Crusader_Extreme.exe",
        ],
        "window_titles": ["Stronghold Crusader"],
        "capabilities": {"uia": True},
        "integration_recipe": {"strategy": "launch_exe"},
    },
    "parcel_simulator": {
        "name": "Parcel Simulator",
        "category": "game",
        "aliases": ["parcel simulator", "محاكي الطرود"],
        "candidate_paths": [r"E:\games\Parcel Simulator\Parcel Simulator.exe"],
        "window_titles": ["Parcel Simulator"],
        "capabilities": {"uia": True},
        "integration_recipe": {"strategy": "launch_exe"},
    },
    "sandwich_simulator": {
        "name": "Sandwich Simulator",
        "category": "game",
        "aliases": ["sandwich simulator", "محاكي الساندوتش"],
        "candidate_paths": [r"E:\games\Sandwich Simulator\Sandwich Simulator.exe"],
        "window_titles": ["Sandwich Simulator"],
        "capabilities": {"uia": True},
        "integration_recipe": {"strategy": "launch_exe"},
    },
    "roblox": {
        "name": "Roblox",
        "category": "game",
        "aliases": ["roblox", "روبلوكس"],
        "candidate_paths": [],
        "window_titles": ["Roblox"],
        "capabilities": {"uwp": True, "uri_scheme": "roblox-player:"},
        "integration_recipe": {"strategy": "uwp_or_uri"},
    },
    "ubisoft_launcher": {
        "name": "Ubisoft Game Launcher",
        "category": "game",
        "aliases": ["ubisoft", "ubisoft game launcher", "uplay", "ubisoft connect", "يوبيسوفت"],
        "candidate_paths": [
            r"E:\games\Assassins Creed III\Orbit\UbisoftGameLauncher.exe",
            r"C:\Program Files (x86)\Ubisoft\Ubisoft Game Launcher\UbisoftConnect.exe",
        ],
        "window_titles": ["Ubisoft"],
        "capabilities": {"uia": True},
        "integration_recipe": {"strategy": "launch_exe"},
    },
    # ---------------- Browsers ----------------
    "chrome": {
        "name": "Google Chrome",
        "category": "browser",
        "aliases": ["chrome", "google chrome", "كروم", "جوجل كروم"],
        "candidate_paths": [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        ],
        "window_titles": ["Google Chrome"],
        "capabilities": {"cdp": True, "uia": True, "open_url_cli": True, "hotkeys": True},
        "integration_recipe": {
            "strategy": "cdp_and_uia",
            "hotkeys": {"new_tab": ["ctrl", "t"], "close_tab": ["ctrl", "w"], "address_bar": ["ctrl", "l"], "next_tab": ["ctrl", "tab"]},
        },
    },
    "edge": {
        "name": "Microsoft Edge",
        "category": "browser",
        "aliases": ["edge", "microsoft edge", "ايدج", "مايكروسوفت ايدج"],
        "candidate_paths": [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ],
        "window_titles": ["Microsoft Edge", "Edge"],
        "capabilities": {"cdp": True, "uia": True, "open_url_cli": True, "hotkeys": True},
        "integration_recipe": {
            "strategy": "cdp_and_uia",
            "hotkeys": {"new_tab": ["ctrl", "t"], "close_tab": ["ctrl", "w"], "address_bar": ["ctrl", "l"]},
        },
    },
}


def _infer_category(name: str, exe_path: str = "", default_cat: str = "utility") -> str:
    low = f"{name} {exe_path}".lower()
    if any(k in low for k in ("photoshop", "illustrator", "indesign", "figma", "adobe xd", "gimp", "krita", "blender")):
        return "creative"
    if any(k in low for k in ("premiere", "capcut", "obs", "ffmpeg", "blackmagic", "davinci", "vlc", "audacity")):
        return "video_audio"
    if any(k in low for k in ("visual studio", "vscode", "code.exe", "cursor", "antigravity", "android studio", "intellij", "pycharm", "eclipse")):
        return "ide"
    if any(k in low for k in ("postgres", "node", "python", "git", "ripgrep", "rg.exe", "docker", "powershell")):
        return "dev"
    if any(k in low for k in ("word", "excel", "powerpoint", "visio", "outlook", "onenote", "libreoffice")):
        return "office"
    if any(k in low for k in ("chatgpt", "claude", "copilot", "perplexity", "qwen", "deepseek", "gemini")):
        return "ai_assistant"
    if any(k in low for k in ("zoom", "teams", "discord", "whatsapp", "telegram", "slack", "anydesk")):
        return "comms"
    if any(k in low for k in ("bluestacks", "ldplayer", "nox", "memu")):
        return "emulator"
    if "e:\\games" in low or any(k in low for k in ("assassin", "pes2021", "stronghold", "blur.exe", "roblox", "simulator", "ubisoft", "steam", "epic games")):
        return "game"
    if any(k in low for k in ("chrome", "edge", "firefox", "brave", "opera")):
        return "browser"
    return default_cat


def _match_recipe(name: str, exe_path: str = "") -> tuple[str, dict[str, Any]] | None:
    n_name = _norm(name)
    n_exe = _norm(Path(exe_path).stem) if exe_path else ""
    for rid, rec in APP_INTEGRATION_RECIPES.items():
        aliases = [_norm(rec["name"])] + [_norm(a) for a in rec.get("aliases", [])]
        if n_name in aliases or (n_exe and n_exe in aliases):
            return rid, rec
    for rid, rec in APP_INTEGRATION_RECIPES.items():
        for a in [rec["name"], *(rec.get("aliases") or [])]:
            na = _norm(a)
            if len(na) >= 4 and (na in n_name or (n_exe and na in n_exe)):
                return rid, rec
    return None


def _is_skipped_exe(path: Path) -> bool:
    low = str(path).lower()
    stem = path.stem.lower()
    if any(w in stem for w in _SKIP_EXE_WORDS):
        return True
    if any(seg in low for seg in ("\\__pycache__", "\\node_modules\\", "\\.git\\", "\\temp\\", "\\logs\\")):
        return True
    return False


def _scan_registry_apps(seen_keys: set[str], out: list[dict[str, Any]]) -> None:
    try:
        import winreg
    except ImportError:
        return

    uninstall_roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, subkey in uninstall_roots:
        try:
            with winreg.OpenKey(hive, subkey) as rk:
                idx = 0
                while True:
                    try:
                        child = winreg.EnumKey(rk, idx)
                        idx += 1
                    except OSError:
                        break
                    try:
                        with winreg.OpenKey(rk, child) as sk:
                            def _q(val_name: str) -> str:
                                try:
                                    v, _ = winreg.QueryValueEx(sk, val_name)
                                    return str(v or "").strip()
                                except OSError:
                                    return ""

                            name = _q("DisplayName")
                            if not name or any(bad in name.lower() for bad in ("redistributable", "update for ", "kb5", "sdk addon", "runtime - ")):
                                continue
                            icon = _q("DisplayIcon").split(",")[0].strip().strip('"')
                            inst_loc = _q("InstallLocation").strip().strip('"')
                            exe_path = ""
                            if icon.lower().endswith(".exe") and os.path.exists(icon):
                                exe_path = icon
                            elif inst_loc and os.path.isdir(inst_loc):
                                try:
                                    cands = [p for p in Path(inst_loc).glob("*.exe") if not _is_skipped_exe(p)]
                                    if cands:
                                        cands.sort(key=lambda p: (0 if _norm(p.stem) in _norm(name) else 1, len(p.name)))
                                        exe_path = str(cands[0])
                                except Exception:
                                    pass
                            _record_entry(seen_keys, out, name=name, exe_path=exe_path, launch_kind="exe" if exe_path else "registry", source="registry_uninstall")
                    except OSError:
                        continue
        except OSError:
            continue

    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths") as rk:
                idx = 0
                while True:
                    try:
                        sub = winreg.EnumKey(rk, idx)
                        idx += 1
                    except OSError:
                        break
                    try:
                        with winreg.OpenKey(rk, sub) as sk:
                            val, _ = winreg.QueryValueEx(sk, "")
                            exe_p = str(val or "").strip().strip('"')
                            if exe_p and os.path.exists(exe_p):
                                _record_entry(seen_keys, out, name=Path(sub).stem, exe_path=exe_p, launch_kind="exe", source="registry_app_paths")
                    except OSError:
                        continue
        except OSError:
            continue


def _record_entry(
    seen_keys: set[str],
    out: list[dict[str, Any]],
    *,
    name: str,
    exe_path: str,
    launch_kind: str,
    source: str,
    app_id_override: str = "",
) -> None:
    clean_name = (name or "").strip()
    if not clean_name:
        return
    matched = _match_recipe(clean_name, exe_path)
    if matched:
        rid, rec = matched
        app_id = app_id_override or rid
        display_name = rec["name"]
        category = rec["category"]
        aliases = list(dict.fromkeys([clean_name, *(rec.get("aliases") or [])]))
        capabilities = dict(rec.get("capabilities") or {})
        recipe = dict(rec.get("integration_recipe") or {})
        recipe["window_titles"] = list(rec.get("window_titles") or [])
    else:
        app_id = app_id_override or _slugify(clean_name)
        display_name = clean_name
        category = _infer_category(clean_name, exe_path)
        aliases = [clean_name]
        capabilities = {"uia": True}
        recipe = {"strategy": "uia", "window_titles": [clean_name]}

    dedup_key = f"{app_id}::{_norm(exe_path or display_name)}"
    if dedup_key in seen_keys:
        return
    seen_keys.add(dedup_key)

    # Upgrade existing app_id entry if a non-empty .exe beats registry/uwp-less placeholder
    for prev in out:
        if prev["app_id"] == app_id:
            if exe_path and not prev.get("exe_path"):
                prev["exe_path"] = exe_path
                prev["launch_kind"] = launch_kind
                prev["source"] = source
            elif exe_path.lower().endswith(".exe") and not str(prev.get("exe_path", "")).lower().endswith(".exe"):
                prev["exe_path"] = exe_path
                prev["launch_kind"] = launch_kind
                prev["source"] = source
            prev["aliases"] = list(dict.fromkeys([*prev.get("aliases", []), *aliases]))
            return

    out.append(
        {
            "app_id": app_id,
            "name": display_name,
            "category": category,
            "exe_path": exe_path,
            "launch_kind": launch_kind,
            "aliases": aliases,
            "capabilities": capabilities,
            "integration_recipe": recipe,
            "source": source,
        }
    )


def _scan_dir_exes(root: Path, seen_keys: set[str], out: list[dict[str, Any]], *, max_depth: int, source: str) -> None:
    if not root.exists() or not root.is_dir():
        return
    base_parts = len(root.parts)
    try:
        for dirpath, dirnames, filenames in os.walk(root):
            cur = Path(dirpath)
            depth = len(cur.parts) - base_parts
            if depth > max_depth:
                dirnames[:] = []
                continue
            dirnames[:] = [
                d for d in dirnames
                if not d.startswith(".") and d.lower() not in {"node_modules", "__pycache__", "locales", "swiftshader", "cache", "temp"}
            ]
            for fn in filenames:
                if not fn.lower().endswith(".exe"):
                    continue
                fp = cur / fn
                if _is_skipped_exe(fp):
                    continue
                # Prefer meaningful folder/app name when top-level dir matches
                app_label = fp.stem
                if depth >= 1 and fp.parent != root:
                    parent_name = fp.parent.name
                    if parent_name.lower() not in {"bin", "64bit", "windows", "runtime", "orbit", "apps"}:
                        if _norm(fp.stem) in _norm(parent_name) or len(fp.stem) <= 4:
                            app_label = parent_name
                _record_entry(seen_keys, out, name=app_label, exe_path=str(fp), launch_kind="exe", source=source)
    except Exception:
        pass


def scan_pc_apps(
    *,
    extra_roots: list[str | Path] | None = None,
    include_uwp: bool = True,
    max_depth: int = 3,
    force: bool = False,
) -> list[dict[str, Any]]:
    """Scan Registry, UWP StartApps, Shortcuts, E:\\app for work, E:\\games, and PATH tools."""
    global _SCAN_CACHE
    now = time.time()
    if not force and _SCAN_CACHE and (now - _SCAN_CACHE[0]) < _SCAN_TTL_SEC and not extra_roots:
        return list(_SCAN_CACHE[1])

    seen: set[str] = set()
    items: list[dict[str, Any]] = []

    # 1. Seed direct candidate paths from curated integration recipes if present on disk
    for rid, rec in APP_INTEGRATION_RECIPES.items():
        for raw_p in rec.get("candidate_paths") or []:
            exp = Path(_expand(raw_p))
            if exp.exists():
                _record_entry(seen, items, name=rec["name"], exe_path=str(exp), launch_kind="exe", source="recipe_probe", app_id_override=rid)
                break

    # 2. Custom PC roots + LocalAppData Programs
    scan_roots: list[tuple[Path, str]] = [
        (Path(r"E:\app for work"), "e_app_for_work"),
        (Path(r"E:\games"), "e_games"),
        (Path.home() / "AppData" / "Local" / "Programs", "local_programs"),
    ]
    for r in extra_roots or []:
        scan_roots.append((Path(_expand(str(r))), "extra_root"))
    for sroot, src_label in scan_roots:
        _scan_dir_exes(sroot, seen, items, max_depth=max_depth, source=src_label)

    # 3. Registry Uninstall & App Paths
    _scan_registry_apps(seen, items)

    # 4. Start Menu & Desktop shortcuts
    shortcut_roots = [
        Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path.home() / "Desktop",
    ]
    for sr in shortcut_roots:
        if not sr.exists():
            continue
        try:
            for lnk in sr.rglob("*"):
                if lnk.is_file() and lnk.suffix.lower() in {".lnk", ".url"}:
                    if any(w in lnk.stem.lower() for w in ("uninstall", "إلغاء التثبيت", "readme", "help")):
                        continue
                    _record_entry(seen, items, name=lnk.stem, exe_path=str(lnk), launch_kind="shortcut", source="shortcut")
        except Exception:
            continue

    # 5. UWP / Microsoft Store apps via Get-StartApps
    if include_uwp:
        ps = run_powershell_capture("Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress", timeout=8)
        if ps.get("ok") and ps.get("stdout"):
            try:
                parsed = json.loads(ps["stdout"])
                if isinstance(parsed, dict):
                    parsed = [parsed]
                if isinstance(parsed, list):
                    for row in parsed:
                        if not isinstance(row, dict):
                            continue
                        n = str(row.get("Name") or "").strip()
                        aid = str(row.get("AppID") or "").strip()
                        if not n or not aid or any(w in n.lower() for w in ("uninstall", "إلغاء التثبيت")):
                            continue
                        kind = "exe" if (os.path.exists(aid) or aid.lower().endswith((".exe", ".url"))) else "uwp"
                        _record_entry(seen, items, name=n, exe_path=aid, launch_kind=kind, source="startapps")
            except Exception:
                pass

    # 6. CLI dev tools on PATH / winget / choco
    for tool_id, bins in (
        ("ffmpeg", ["ffmpeg.exe", "ffmpeg"]),
        ("ripgrep", ["rg.exe", "rg"]),
        ("nodejs", ["node.exe", "node"]),
        ("git", ["git.exe", "git"]),
        ("python", ["python.exe", "python"]),
        ("postgresql", ["psql.exe", "psql"]),
        ("winget", ["winget.exe", "winget"]),
    ):
        for b in bins:
            found = shutil.which(b)
            if found:
                rec_name = APP_INTEGRATION_RECIPES.get(tool_id, {}).get("name", tool_id)
                _record_entry(seen, items, name=rec_name, exe_path=found, launch_kind="cli", source="path", app_id_override=tool_id)
                break

    if not extra_roots:
        _SCAN_CACHE = (now, list(items))
    return items


def sync_app_catalog_to_db(db: Any, *, include_uwp: bool = True, force: bool = False) -> dict[str, Any]:
    apps = scan_pc_apps(include_uwp=include_uwp, force=force)
    saved = 0
    if db is not None and hasattr(db, "bulk_upsert_installed_apps"):
        saved = int(db.bulk_upsert_installed_apps(apps))
    cat_counts: dict[str, int] = {}
    for a in apps:
        c = str(a.get("category") or "utility")
        cat_counts[c] = cat_counts.get(c, 0) + 1
    return {
        "ok": True,
        "scanned_count": len(apps),
        "saved_count": saved,
        "categories": cat_counts,
        "sample_apps": [a["name"] for a in apps[:20]],
        "apps": apps,
    }


def scan_and_persist_apps(db: Any | None = None, refresh: bool = False) -> list[dict[str, Any]]:
    """Main.py bridge: scans PC apps, persists into SoonyDB when provided, and returns full app list."""
    apps = scan_pc_apps(include_uwp=True, force=refresh)
    if db is not None and hasattr(db, "bulk_upsert_installed_apps"):
        try:
            db.bulk_upsert_installed_apps(apps)
        except Exception:
            pass
    return apps


scan_app_catalog = scan_and_persist_apps
sync_app_catalog = scan_and_persist_apps


def get_app_recipe(query: str, db: Any | None = None) -> dict[str, Any] | None:
    q = (query or "").strip()
    if not q:
        return None
    nq = _norm(q)

    # 1. Check DB first if available (fast + live exe_path from PC scan)
    db_row: dict[str, Any] | None = None
    if db is not None and hasattr(db, "get_installed_app"):
        db_row = db.get_installed_app(q)
        if not db_row and hasattr(db, "search_all_fts"):
            fts = db.search_all_fts(q, limit=5)
            if fts.get("apps"):
                db_row = fts["apps"][0]

    # 2. Match curated APP_INTEGRATION_RECIPES
    matched = _match_recipe(q)
    if matched:
        rid, rec = matched
        exe_path = str((db_row or {}).get("exe_path") or "")
        launch_kind = str((db_row or {}).get("launch_kind") or "exe")
        if not exe_path:
            for cand in rec.get("candidate_paths") or []:
                exp = _expand(cand)
                if os.path.exists(exp):
                    exe_path = exp
                    break
        if not exe_path and rec.get("integration_recipe", {}).get("cli_bin"):
            cli_found = shutil.which(rec["integration_recipe"]["cli_bin"])
            if cli_found:
                exe_path = cli_found
                launch_kind = "cli"
        return {
            "app_id": rid,
            "name": rec["name"],
            "category": rec["category"],
            "exe_path": exe_path,
            "launch_kind": launch_kind if exe_path else ("uwp" if rec.get("capabilities", {}).get("uwp") else "exe"),
            "aliases": rec.get("aliases") or [],
            "capabilities": rec.get("capabilities") or {},
            "window_titles": rec.get("window_titles") or [rec["name"]],
            "integration_recipe": rec.get("integration_recipe") or {},
        }

    if db_row:
        rec_meta = db_row.get("integration_recipe") or {}
        return {
            **db_row,
            "window_titles": rec_meta.get("window_titles") or [db_row.get("name", q)],
        }

    # 3. Direct recipe partial substring match on norm aliases
    for rid, rec in APP_INTEGRATION_RECIPES.items():
        if any(nq in _norm(a) or _norm(a) in nq for a in [rec["name"], *(rec.get("aliases") or [])] if len(_norm(a)) >= 3):
            return get_app_recipe(rec["name"], db=db)

    return None


def _launch_app_entry(recipe: dict[str, Any], target_path: str = "") -> dict[str, Any]:
    from agent.launcher import _launch_target, open_anything_on_device

    exe_path = str(recipe.get("exe_path") or "").strip()
    kind = str(recipe.get("launch_kind") or "exe")
    name = str(recipe.get("name") or recipe.get("app_id") or "")

    if exe_path and os.path.exists(exe_path) and exe_path.lower().endswith(".exe") and target_path:
        try:
            subprocess.Popen([exe_path, str(target_path)], shell=False)
            return {"ok": True, "name": name, "target": exe_path, "arg": target_path, "kind": "exe_with_arg"}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    if exe_path:
        if kind == "uwp" or (not os.path.exists(exe_path) and "!" in exe_path):
            _launch_target(exe_path, "uwp")
            return {"ok": True, "name": name, "target": exe_path, "kind": "uwp"}
        if os.path.exists(exe_path):
            _launch_target(exe_path, "shortcut" if exe_path.lower().endswith((".lnk", ".url")) else "exe")
            return {"ok": True, "name": name, "target": exe_path, "kind": kind}

    res = open_anything_on_device(name)
    return {
        "ok": bool(res.get("ok")),
        "name": res.get("name") or name,
        "target": res.get("target") or "",
        "kind": res.get("kind") or kind,
        "text": res.get("text") or "",
    }


async def integrate_with_app(
    app_query: str,
    *,
    action: str = "launch_and_focus",
    payload: str = "",
    target_path: str = "",
    db: Any | None = None,
    settings: Any | None = None,
) -> dict[str, Any]:
    """Execute a concrete integration action against any installed PC app."""
    recipe = get_app_recipe(app_query, db=db)
    if not recipe:
        # Refresh DB scan once if app wasn't cached yet
        if db is not None:
            sync_app_catalog_to_db(db, include_uwp=True, force=False)
            recipe = get_app_recipe(app_query, db=db)
    if not recipe:
        return {
            "ok": False,
            "app": app_query,
            "text": f"ملقيتش تطبيق «{app_query}» في سجل التطبيقات على الجهاز. جرب «افحص البرامج المتثبتة» الأول.",
        }

    act = (action or "launch_and_focus").strip().lower()
    win_titles = [str(w) for w in (recipe.get("window_titles") or [recipe["name"]]) if str(w).strip()]
    rec_info = recipe.get("integration_recipe") or {}

    if act in {"inspect", "info", "recipe"}:
        return {
            "ok": True,
            "app_id": recipe.get("app_id"),
            "name": recipe["name"],
            "category": recipe.get("category"),
            "exe_path": recipe.get("exe_path", ""),
            "launch_kind": recipe.get("launch_kind", ""),
            "capabilities": recipe.get("capabilities", {}),
            "integration_recipe": rec_info,
            "text": f"تطبيق {recipe['name']} ({recipe.get('category')}) — المسار: {recipe.get('exe_path') or 'UWP/Store'}.",
        }

    # Ensure target window / app is open for interactive/open actions
    if act in {"launch", "launch_and_focus", "open_file", "open_path"}:
        launched = _launch_app_entry(recipe, target_path=target_path or (payload if act in {"open_file", "open_path"} else ""))
        if not launched.get("ok"):
            return {"ok": False, "name": recipe["name"], "text": launched.get("text") or launched.get("error") or f"مقدرتش أفتح {recipe['name']}."}
        await asyncio.sleep(0.8)
        from vision import ui_auto
        focused = False
        for wt in win_titles:
            if await asyncio.to_thread(ui_auto.focus_window, wt):
                focused = True
                break
        return {
            "ok": True,
            "name": recipe["name"],
            "exe_path": launched.get("target", ""),
            "focused": focused,
            "capabilities": recipe.get("capabilities", {}),
            "hotkeys": list((rec_info.get("hotkeys") or {}).keys()),
            "text": f"فتحتلك وركّزت على {recipe['name']}" + (f" بالملف {target_path}" if target_path else "") + ".",
        }

    if act in {"hotkey", "send_hotkey", "shortcut"}:
        from vision import ui_auto
        for wt in win_titles:
            if await asyncio.to_thread(ui_auto.focus_window, wt):
                break
        await asyncio.sleep(0.2)
        hotkeys_map = rec_info.get("hotkeys") or {}
        keys = hotkeys_map.get(payload.strip().lower())
        if not keys:
            keys = [k.strip().lower() for k in re.split(r"[+\s]+", payload) if k.strip()]
        if not keys:
            return {"ok": False, "name": recipe["name"], "text": f"حدد اسم الاختصار لتطبيق {recipe['name']}."}
        import pyautogui
        await asyncio.to_thread(pyautogui.hotkey, *keys)
        return {
            "ok": True,
            "name": recipe["name"],
            "keys": keys,
            "text": f"نفّذت اختصار {' + '.join(keys)} جوا {recipe['name']}.",
        }

    if act in {"click_control", "click"}:
        from vision import ui_auto
        res = await ui_auto.click_control([payload], window_query=win_titles[0] if win_titles else "")
        return {**res, "name": recipe["name"]}

    if act in {"type_text", "type"}:
        from vision import ui_auto
        for wt in win_titles:
            if await asyncio.to_thread(ui_auto.focus_window, wt):
                break
        await asyncio.sleep(0.2)
        import pyperclip, pyautogui
        await asyncio.to_thread(pyperclip.copy, payload)
        await asyncio.to_thread(pyautogui.hotkey, "ctrl", "v")
        return {"ok": True, "name": recipe["name"], "text": f"كتبت النص جوا {recipe['name']}."}

    if act in {"com_status", "com"}:
        progid = str(rec_info.get("com_progid") or "")
        if not progid:
            return {"ok": False, "name": recipe["name"], "text": f"تطبيق {recipe['name']} بيشتغل بالـ UIA والاختصارات مش COM."}
        def _probe_com() -> dict[str, Any]:
            import pythoncom, win32com.client
            pythoncom.CoInitialize()
            try:
                app = win32com.client.GetActiveObject(progid)
                info: dict[str, Any] = {"ok": True, "progid": progid}
                if hasattr(app, "Name"):
                    info["app_name"] = str(app.Name)
                if hasattr(app, "ActiveDocument"):
                    try:
                        info["active_document"] = str(app.ActiveDocument.Name)
                    except Exception:
                        pass
                if hasattr(app, "ActiveWorkbook"):
                    try:
                        info["active_workbook"] = str(app.ActiveWorkbook.Name)
                    except Exception:
                        pass
                return info
            finally:
                pythoncom.CoUninitialize()
        try:
            com_res = await asyncio.to_thread(_probe_com)
            return {**com_res, "name": recipe["name"], "text": f"اتصلت بـ {recipe['name']} عن طريق COM ({progid})."}
        except Exception as e:
            return {"ok": False, "name": recipe["name"], "error": str(e), "text": f"{recipe['name']} مش مفتوح حالياً على COM ({e})."}

    return await integrate_with_app(app_query, action="launch_and_focus", payload=payload, target_path=target_path, db=db, settings=settings)
