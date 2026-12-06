# Soony (سوني) — Personal Open-Source Windows AI Assistant

Built completely from scratch in `D:\Soony` using **Electron + React + Tailwind CSS** and a **Python (`uv` / PyInstaller)** backend.

## Capabilities
- **Voice & Wake-word (`"Soony"` / `"سوني"`):** Local offline Vosk wake-word detector, instant Egyptian female greeting (`"معاك يا حبي"`), dynamic Windows default mic/speaker tracking, continuous follow-up (~14s) with barge-in interruption, and `ar-EG-SalmaNeural` TTS.
- **3-Speed Smart AI Router + Hybrid Fallback:** Automatic routing (`fast` / `balanced` / `deep`) across **Google Gemini API**, **Groq**, **OpenRouter**, and on-demand **Ollama** (`keep_alive=0` so idle RAM stays `< 1 GB`).
- **Screen Intelligence & Privacy:** Active multi-monitor capture, Region Crop (`CropOverlay`), cursor-focus (`"ترجم ده"`), Silent Ask (`Alt+Shift+S`), Incognito (`Ctrl+Shift+P`), and automatic Privacy Blacklist.
- **Workspace Hub & 2D Memory Map:** Overview + Startup Briefing, Tasks, Spoken Reminders (Amber Edge-Glow + Windows notification + TTS), real file exports (`.docx`, `.xlsx`, `.pptx`, `.pdf`, `.md`), Routines (`عاداتك`), local 30-day Activity Tracking, `Ctrl+K` fuzzy search, and interactive 2D Memory Map.
- **Visible PC Automation & Safety Gate:** Live typing in Microsoft Word / Excel or browser fallback (Google Docs / Sheets) + PowerShell/file control guarded by `Enter` (Allow) / `Esc` (Deny) confirmation modals.
- **Live Web Search & Optional Gmail Awareness:** Grounded fact-checking with sources and quiet-hours-aware Gmail metadata filtering.

## Packaged App
- Executable: `D:\Soony\release\win-unpacked\Soony.exe` (Desktop shortcut: `Soony.lnk`)
- Development launcher: `D:\Soony\start-soony.bat`
