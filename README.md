# Soony (سوني) — Personal Windows Desktop AI Assistant

Soony is an Egyptian-Arabic-first desktop AI assistant built with **Electron + React + Tailwind CSS** and a **Python (`FastAPI` + `uv` / PyInstaller)** backend.

- **Current Version:** tracked in [VERSION](VERSION) (`1.4.16`)

---

## Capabilities

- **Voice & Offline Wake-Word (`"سوني"` / `"Soony"`):** Local offline Vosk + Silero ONNX VAD wake-word detection, dynamic Windows default microphone/speaker tracking, continuous follow-up with barge-in interruption, and multi-engine Arabic/English TTS (`Gemini TTS`, `Piper`, `Edge TTS`).
- **3-Speed Hybrid AI Router (`fast` / `balanced` / `deep`):** Automatic complexity-based routing across **Google Gemini**, **Groq**, **OpenRouter**, and on-demand local **Ollama** (`keep_alive=0`).
- **Screen Intelligence & Privacy:** Active multi-monitor capture, Region Crop overlay, Silent Ask (`Alt+Shift+S`), Incognito mode (`Ctrl+Shift+P`), and automatic window/process Privacy Blacklist.
- **Workspace Hub & 2D Memory Map:** Startup briefing, tasks, spoken reminders (edge-glow + notification + TTS), document/media generation (`.docx`, `.xlsx`, `.pptx`, `.pdf`, `.png`, `.mp4`), routines, local 30-day activity tracking, `Ctrl+K` command palette, and interactive 2D memory graph.
- **PC Automation & 173 Deterministic Skills:** System diagnostics, window management, browser CDP automation, deep web research, deterministic Arabic/English `decide_search` routing, **`document.continue`** seamless research/file extension, **InstaBox Cloud Linux Sandboxes** (`accounts.instabox_boxes`, `accounts.instabox_exec`, `accounts.instabox_create`), and a **123-entry Verified Islamic Knowledge Base** (Qur'an, Azkar, Hadith, Fiqh, Seerah with Egyptian colloquial query normalization) — guarded by explicit `SafetyGate` confirmations.
- **50–300+ Page Long-Form Authoring & Persistent File/Research Continuation (`v1.4.16`):** Non-redundant multi-wave `deep_research` scaled up to `MAX_RESEARCH_PAGES = 300` (`(12, 4)`..`(24, 5)` chapters, up to 14 expansion rounds), unlimited `read_document_full_text` across `.docx`/`.pdf`/`.md`/`.txt`, `append_or_extend_document` inserting new chapters before Conclusion/References, `<stem>.research.json` checkpointing + SQLite `media_artifacts` discovery (`find_latest_continuable_document`), `run_deep_research(..., continue_from=..., extend_pages=...)`, voice/chat continuation intent triggers, authenticated `GET /outputs/documents` & `POST /outputs/continue` routes, and 1-click UI continuation (`ContinueDocumentModal`, `OutputsPanel`, `HomeView`).
- **Unified Instant Gemini Voice & Live Sentence Streaming:** Sub-second streaming via `gemini-3.8-flash-tts` / `gemini-3.1-flash-tts-preview` (`Leda` female / `Achird` male), 12ms audio prebuffering, concurrent sentence-pipelined TTS (`speak_streaming_sentences`), live `/chat/stream` early sentence playback (guarding `<<EXEC_GOAL>>` tags), `v10` wake-cue cache backed by a 21-clip bundled Gemini Voice Pack (`backend/assets/gemini_voice_pack/manifest.json`), `Edge TTS`, and local `Piper ONNX` fallback.
- **10x Faster Turn Latency & Action-First Agent:** Snappy `0.24s` end-of-speech tail, `0.45s` post-task cooldown, `thinking_budget=0` fast turns (`gemini-3.1-flash-lite`) with `1.15s` fast voice Groq hedging, and immediate deterministic skill/workspace execution ahead of conversational fallback.
- **150-Code 1-IP/Device Licensing & Full UI Control Audit:** 150 deterministic 8-character `[A-Z0-9]{8}` activation codes (`100` `standard` local+IP-bound + `50` `cloud_online` cloud-DB-synced via `CloudSync`), upgrade activation persistence, clean NSIS binary replacement (`frontend/build/installer.nsh`) preserving `%LOCALAPPDATA%\Soony\data`, 3-attempt progressive app-only lock (`@mo7amed3dl` contact), and fully wired UI buttons, external links, clipboard helpers, and toast feedback across all views.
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
| `voice_style` / `tts_rate` / `tts_pitch` | `"soft-lively"` / `"+6%"` / `"+2Hz"` | Dynamic Cairo vocal warmth, speed, and pitch offsets with live `/audio/test-voice`, 12ms prebuffer, and concurrent sentence-pipelined streaming. |
| **Voice Turn Latency** | `silence_tail_sec=0.24` / `cooldown=0.45s` | Fast utterance cutoff, `1.15s` fast voice Groq hedge, `thinking_budget=0`, and `/chat/stream` early sentence TTS pipelining. |
| **License & 150-Code Binding** | `soony.db` (`100` `standard` + `50` `cloud_online`) | 150 8-char `[A-Z0-9]{8}` codes (1 IP/device), `CloudSync` remote binding lookup/push (`cloud_online`), upgrade persistence, and 3-attempt app-only lock (`@mo7amed3dl`). |
| **Islamic Knowledge Base** | `backend/agent/religious_knowledge.py` (`123` entries) | Qur'an, Azkar, Hadith, Fiqh & Seerah corpus with Egyptian colloquial normalization and `/religion/search` + `/religion/ask` routes. |
| **UI Action & Link Helpers** | `frontend/src/utils/api.ts` | Unified `openExternalUrl` (`soonyDesktop`/`web.open_url`/fallback) and `copyTextToClipboard` with toast/error feedback across all views & overlays. |
| **Long-Form Research Scale (`v1.4.16`)** | `MAX_RESEARCH_PAGES = 300` (`deep_research.py`, `reasoning.py`) | Supports 50–300+ page authoring (`56-80p` `(12,4)`, `81-120p` `(16,4)`, `121-200p` `(20,5)`, `201-300p` `(24,5)`), `max_expand_rounds` up to 14, and 14 non-redundant analytical lenses without duplicate paragraphs. |
| **Persistent Research & File Continuation (`v1.4.16`)** | `<stem>.research.json` + `outputs_gen.py` + `document.continue` (`173` skills) | Unlimited `read_document_full_text` (`.docx`/`.pdf`/`.md`/`.txt`), `append_or_extend_document` inserting before Conclusion/References, `find_latest_continuable_document`, `write_word_document(..., append_mode=True, existing_path=...)`, and `run_deep_research(..., continue_from=..., extend_pages=...)`. |
| **Document Continuation API & UI (`v1.4.16`)** | `GET /outputs/documents` & `POST /outputs/continue` (`main.py`, `ContinueDocumentModal.tsx`) | Authenticated generated-document listing with page badges (`~N صفحة`), 1-click `+25`/`+50`/`+100`/custom continuation modal, `60–300+` page presets in `OutputsPanel` & `HomeView`, and voice/router continuation triggers. |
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
