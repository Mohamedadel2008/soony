# Soony (سوني) — Personal Windows Desktop AI Assistant

Soony is an Egyptian-Arabic-first desktop AI assistant built with **Electron + React + Tailwind CSS** and a **Python (`FastAPI` + `uv` / PyInstaller)** backend.

- **Current Version:** tracked in [VERSION](VERSION) (`1.4.14`)

---

## Capabilities

- **Voice & Offline Wake-Word (`"سوني"` / `"Soony"`):** Local offline Vosk + Silero ONNX VAD wake-word detection, dynamic Windows default microphone/speaker tracking, continuous follow-up with barge-in interruption, and multi-engine Arabic/English TTS (`Gemini TTS`, `Piper`, `Edge TTS`).
- **3-Speed Hybrid AI Router (`fast` / `balanced` / `deep`):** Automatic complexity-based routing across **Google Gemini**, **Groq**, **OpenRouter**, and on-demand local **Ollama** (`keep_alive=0`).
- **Screen Intelligence & Privacy:** Active multi-monitor capture, Region Crop overlay, Silent Ask (`Alt+Shift+S`), Incognito mode (`Ctrl+Shift+P`), and automatic window/process Privacy Blacklist.
- **Workspace Hub & 2D Memory Map:** Startup briefing, tasks, spoken reminders (edge-glow + notification + TTS), document/media generation (`.docx`, `.xlsx`, `.pptx`, `.pdf`, `.png`, `.mp4`), routines, local 30-day activity tracking, `Ctrl+K` command palette, and interactive 2D memory graph.
- **PC Automation & 172 Deterministic Skills:** System diagnostics, window management, browser CDP automation, deep web research, deterministic Arabic/English `decide_search` routing, **InstaBox Cloud Linux Sandboxes** (`accounts.instabox_boxes`, `accounts.instabox_exec`, `accounts.instabox_create`), and Islamic knowledge retrieval — guarded by explicit `SafetyGate` confirmations.
- **Fast Cairo Streaming TTS & Offline Gemini Voice Pack:** Sub-second streaming via `gemini-3.8-flash-tts` / `gemini-3.1-flash-tts-preview` (`Leda` female / `Achird` male), automatic timeout cooldowns, bundled pre-rendered offline Gemini voice pack (`backend/assets/gemini_voice_pack/`), `Edge TTS`, and local `Piper ONNX` fallback.
- **Database Backup & Self-Learning:** Full SQLite + settings `.zip` export/restore and budget-capped daily self-learning cycles.

---

## Prerequisites

- **OS:** Windows 10/11 x64 for full desktop/Electron/installer support (core Python modules & tests also run on Linux CI).
- **Python:** `3.11` or `3.12` (`>=3.11,<3.13`)
- **Node.js:** `20+` (with `npm`)
- **uv:** Python package & virtual environment manager ([docs.astral.sh/uv](https://docs.astral.sh/uv/))
- **Optional:**
  - **Ollama** (for offline local LLM fallback)
  - **GitHub CLI (`gh`)** (for cumulative GitHub release uploads)

---

## Installation & Source Development Setup

1. **Clone the repository:**
   ```bash
   git clone https://github.com/Mohamedadel2008/soony.git
   cd soony
   ```

2. **Install backend dependencies:**
   ```bash
   cd backend
   uv sync
   ```

3. **Install frontend dependencies:**
   ```bash
   cd ../frontend
   npm ci
   ```

4. **Run the verification test suites:**
   ```bash
   # Backend tests
   cd backend
   uv run pytest tests -v --tb=short --disable-warnings

   # Frontend typecheck & unit tests
   cd ../frontend
   npx tsc --noEmit
   npx vitest run
   ```

5. **Run in development mode:**
   ```bash
   cd frontend
   npm run dev
   ```
   You can also start the Python backend directly during API testing:
   ```bash
   cd backend
   uv run python run_server.py
   ```

---

## Portable Runtime Data & Configuration

`backend/config.py` resolves all directories dynamically with zero hardcoded drive paths:

1. `SOONY_DATA_DIR` environment variable (if set).
2. Frozen portable `<exe_dir>/data` directory (only when already present and writable).
3. Repository checkout `<repo_root>/data` (when running from a `.git` dev checkout).
4. Standard OS app data directory (`%LOCALAPPDATA%\Soony\data` on Windows; `$XDG_DATA_HOME/soony` or `~/.local/share/soony` on POSIX).

User settings (`settings.json`), logs (`logs/soony.log`), outputs (`outputs/`), and the SQLite database (`soony.db`) live inside that resolved data directory.

### Key Audio, AI & Cloud Sandbox Settings

| Setting / Account | Default / Location | Description |
| --- | --- | --- |
| `tts_engine` | `"auto"` (`settings.json`) | `"auto"` (Bundled Gemini Pack -> Live Gemini TTS -> Edge -> Piper), `"gemini"`, `"edge"`, or `"piper"`. |
| `voice_gender` / `gemini_tts_voice` | `"female"` / `"Leda"` | Gender-paired Cairo persona (`Leda` + `ar-EG-SalmaNeural` + `arabic-female`, or `Achird` + `ar-EG-ShakirNeural` + `arabic-kareem`). |
| `voice_style` / `tts_rate` / `tts_pitch` | `"soft-lively"` / `"+6%"` / `"+2Hz"` | Dynamic Cairo vocal warmth, speed, and pitch offsets with live `/audio/test-voice` & offline demo presets. |
| **InstaBox Cloud Account** | DPAPI-encrypted in `soony.db` (`provider="instabox"`) or `INSTABOX_API_KEY` | Connects to `https://api.instabox.sh/v1` (`X-API-Key: ibk_...`) via **Settings -> Connected Accounts Hub** (`ربط الحسابات`). Powers `accounts.instabox_boxes`, `accounts.instabox_exec`, and `accounts.instabox_create`. |
| **Remote Server Sync (`soony`)** | `/data/workspace/Soony` on InstaBox | Canonical Linux cloud deployment & CI sandbox synced directly from `origin/main` after every GitHub push. |

---

## Building the Packaged App & Windows Installer

To produce a clean reproducible Windows build (`release-app/win-unpacked/Soony.exe` and `release-app/Soony-Setup-<version>.exe`), always build the PyInstaller backend **before** running `electron-builder`:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/build_all.ps1
```

Or step-by-step:

```powershell
# 1. Build backend bundle first (uses portable backend/soony-backend.spec)
cd backend
uv run pyinstaller -y soony-backend.spec

# 2. Build & package Electron unpacked dir + NSIS installer
cd ../frontend
npm run pack:dir
npm run pack:installer
```

`electron/beforePack.cjs` automatically builds the standalone Python backend (`backend/dist/soony-backend/soony-backend.exe`) if not yet built before Electron packages it, so running `npm run pack:dir` or `npm run pack:installer` works directly from a clean repository.

## Launching Source Build (Windows)

On Windows you can also run `start-soony.bat` from anywhere you cloned the repository (`%~dp0` resolves paths dynamically).

---

## Security Model

- **Local Loopback Binding & Dynamic Port Discovery:** The FastAPI backend binds strictly to `127.0.0.1` (defaulting to port `8765`, falling back automatically to an ephemeral free loopback port) and publishes runtime discovery details (`port`, `token`, `pid`, `version`) to `<data_dir>/.runtime.json`.
- **Per-Instance API Token Authentication:** Requests (other than minimal `GET /health` and `OPTIONS`) require the runtime `SOONY_API_TOKEN` via `X-Soony-Token`, `Authorization: Bearer <token>`, or `?token=` (also enforced prior to accepting WebSocket `/ws` upgrades).
- **Strict CORS Policy:** Wildcard `*` CORS origins are disabled; only loopback origins (`127.0.0.1` / `localhost`) and Electron app origins (`file://`, `app://-`) are permitted.
- **Electron Renderer Isolation:** All `BrowserWindow` instances enforce `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`, Content Security Policy headers, and blocked arbitrary navigation / `window.open` popups.
- **Execution & Privacy Guardrails:** Destructive skills, file deletions, PowerShell execution, and switching `agent_confirm_mode` to `full_autonomous` are gated by `SafetyGate` confirmation and `X-Soony-Confirm: user-ui`. Screen capture respects `Privacy Blacklist` rules and `Incognito` mode.

---

## Releasing (Cumulative & Non-Destructive)

Use the canonical release script [scripts/release.py](scripts/release.py):

```bash
python scripts/release.py --message "feat(soony): release summary" --details "- Change details"
```

- Preserves full directory hierarchy inside `soony-vX.Y.Z/` in `releases/soony-src-vX.Y.Z.zip`.
- Writes `releases/versions.json` and `releases/notes-vX.Y.Z.md` strictly as UTF-8 without BOM (`\n`).
- Creates incremental tags and GitHub releases without ever force-pushing or overwriting prior releases.
