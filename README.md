# Soony (سوني) — Personal Windows Desktop AI Assistant

Soony is an Egyptian-Arabic-first desktop AI assistant built with **Electron + React + Tailwind CSS** and a **Python (`FastAPI` + `uv` / PyInstaller)** backend.

- **Current Version:** tracked in [VERSION](VERSION) (`1.4.21`)

---

## Capabilities

- **Voice & Offline Wake-Word (`"سوني"` / `"Soony"`):** Local offline Vosk + Silero ONNX VAD wake-word detection, dynamic Windows default microphone/speaker tracking, continuous follow-up with barge-in interruption, and multi-engine Arabic/English TTS (`Gemini TTS`, `Piper`, `Edge TTS`).
- **3-Speed Hybrid AI Router (`fast` / `balanced` / `deep`):** Automatic complexity-based routing across **Google Gemini**, **Groq**, **OpenRouter**, and on-demand local **Ollama** (`keep_alive=0`).
- **Screen Intelligence & Privacy:** Active multi-monitor capture, Region Crop overlay, Silent Ask (`Alt+Shift+S`), Incognito mode (`Ctrl+Shift+P`), and automatic window/process Privacy Blacklist.
- **Workspace Hub & 2D Memory Map:** Startup briefing, tasks, spoken reminders (edge-glow + notification + TTS), document/media generation (`.docx`, `.xlsx`, `.pptx`, `.pdf`, `.png`, `.mp4`), routines, local 30-day activity tracking, `Ctrl+K` command palette, and interactive 2D memory graph.
- **PC Automation & 173 Deterministic Skills:** System diagnostics, window management, browser CDP automation, deep web research, deterministic Arabic/English `decide_search` routing, **`document.continue`** seamless research/file extension, **InstaBox Cloud Linux Sandboxes** (`accounts.instabox_boxes`, `accounts.instabox_exec`, `accounts.instabox_create`), and a **123-entry Verified Islamic Knowledge Base** (Qur'an, Azkar, Hadith, Fiqh, Seerah with Egyptian colloquial query normalization) — guarded by explicit `SafetyGate` confirmations.
- **50–300+ Page Long-Form Authoring & Persistent File/Research Continuation (`v1.4.16`):** Non-redundant multi-wave `deep_research` scaled up to `MAX_RESEARCH_PAGES = 300` (`(12, 4)`..`(24, 5)` chapters, up to 14 expansion rounds), unlimited `read_document_full_text` across `.docx`/`.pdf`/`.md`/`.txt`, `append_or_extend_document` inserting new chapters before Conclusion/References, `<stem>.research.json` checkpointing + SQLite `media_artifacts` discovery (`find_latest_continuable_document`), `run_deep_research(..., continue_from=..., extend_pages=...)`, voice/chat continuation intent triggers, authenticated `GET /outputs/documents` & `POST /outputs/continue` routes, and 1-click UI continuation (`ContinueDocumentModal`, `OutputsPanel`, `HomeView`).
- **Unified Instant Gemini Voice & Live Sentence Streaming:** Sub-second streaming via `gemini-3.8-flash-tts` / `gemini-3.1-flash-tts-preview` (`Leda` female / `Achird` male), 12ms audio prebuffering, concurrent sentence-pipelined TTS (`speak_streaming_sentences`), live `/chat/stream` early sentence playback (guarding `<<EXEC_GOAL>>` tags), `v10` wake-cue cache backed by a 21-clip bundled Gemini Voice Pack (`backend/assets/gemini_voice_pack/manifest.json`), `Edge TTS`, and local `Piper ONNX` fallback.
- **Clearer Speech Capture, Configurable Pause Grace & Zero-Guess STT (`v1.4.17`):** Vectorized 80Hz high-pass + soft STFT Wiener noise attenuation (`preprocess_speech_audio`) preserving whispers without crushing consonants, numerically hardened AEC (`subtract_speaker_echo`), 600ms (`20`-frame) lookback `pre_buffer`, hallucination/4x-repetition + Groq `verbose_json` `no_speech_prob` filtering (`_is_garbage_transcript`, `_extract_groq_transcript`), Cairo-bilingual STT prompt (`EGYPTIAN_BILINGUAL_STT_PROMPT`), configurable **`speech_pause_grace_sec`** (`1.8s` default, `0.5`–`4.5s` backend clamp / `0.6`–`4.0s` UI slider) keeping multi-clause thoughts in one clip with live `"مستنيك لو هتكمل كلام..."` orb badge (`OrbHeroCard`), and silent/noise zero-guess handling (`VoiceManager`).
- **Grounded Honesty, Low-Hallucination Routing & Refined Egyptian TTS (`v1.4.17`):** Strict `[GROUNDED_HONESTY & ZERO_HALLUCINATION]` rules in `llm_router.py` & `cua.py`, lowered `temperature` (`0.38` for 1-call voice clip, `0.42` for normal/factual/JSON turns, `0.72` for creative writing), expanded fake-completion claim blockers (`enforce_honest_execution_claims`), honest `execute_goal` / `chrome_google_search` guards, plus natural breath pauses (`_smooth_tts_breath_pauses`), expanded `_EDGE_EGYPTIAN_GLOSSARY` + inline tech acronym/word phonetics, and `_soft_deharsh_hf` EQ polish while preserving `v10` cue cache.
- **Fast Turn Pipeline & Action-First Agent:** `0.45s` post-task cooldown, `thinking_budget=0` fast turns (`gemini-3.1-flash-lite`) with `1.15s` fast voice Groq hedging, `12ms` TTS prebuffer, and immediate deterministic skill/workspace execution ahead of conversational fallback.
- **100-Code All-Cloud 1-IP/Device Licensing, Legacy Purge & Temporary Admin Mode (`v1.4.19`):** All 100 deterministic 8-character `[A-Z0-9]{8}` activation codes (`v2-1.4.18`: `100` `cloud_online` cloud-DB-synced via `CloudSync`, `0` local-only `standard`, auto-migrating legacy `standard` rows in-place without invalidating existing activations), automatic full revocation & purge of all legacy 150-code cohorts (`soony_license_codes` + local SQLite + `apply_remote_snapshot` guard), clean NSIS binary replacement (`frontend/build/installer.nsh`) preserving `%LOCALAPPDATA%\Soony\data`, 3-attempt progressive app-only lock (`@mo7amed3dl` contact), and a **Temporary Admin Mode** verified strictly via salted SHA-256 digest (`ADMIN_IDLE_TIMEOUT_SEC = 3600`, never stored in plaintext in UI/docs/DB/logs/chat) usable anywhere (License Gate, Settings, `Ctrl+Shift+L` quick modal, `/chat`, `/chat/stream`, `/agent/run`) even on locked instances with instant manual clear (`POST /license/admin/clear`, `DELETE /license/admin`, UI clear button, or chat `/clear-admin` / `"امسح كود الادمن"`) and automatic 1-hour idle expiry (`_admin_idle_reaper`) returning cleanly to activation or lock state.
- **Adaptive Zero-Lag Governor, Smooth Electron UI & Resilient Voice Router (`v1.4.21`):** Upgraded `ResourceGovernor` to adaptive mode (`start_adaptive_governor`, `enter_active_burst`, `engage_idle_cpu_cap`) so backend startup (`~1.5s`) and every real user HTTP/voice interaction run unthrottled (`active_burst`) before auto-re-engaging the `<= 1%` Windows Job Object CPU cap during idle (`idle_1pct`), never capping Electron/GPU processes; raised RAM trim thresholds (`SOFT_RAM_TRIM_MB = 680`, `HARD_RAM_EVICT_MB = 820`, `120s` `EmptyWorkingSet` cooldown, skipping `EmptyWorkingSet` on soft trims) and skipped redundant startup app-catalog re-indexing when `>= 30` apps are already indexed; tuned Chromium (`--max-old-space-size=256`, `renderer-process-limit=2`, `num-raster-threads=2`, removed `--enable-low-end-device-mode`), removed dynamic CSS `blur(...)` and excessive pointer/mic-level re-renders in `SoonyAvatar3D`, `OrbHeroCard`, and `useSoonyStore`; split LLM cooldown tiers (`TRANSIENT_TIMEOUT_COOLDOWN_SEC = 18s` with automatic Gemini transient-timeout recovery instead of falling back to Ollama, `num_thread: 2` & `12s` Ollama cap); and added `<2ms` local Arabic/English mic mute/unmute handling (`match_mic_control_command`) in `VoiceManager`.
- **Strict Full-Name Wake, Anti-Hallucination & OS-Level <= 1% CPU / < 1 GB RAM Governor (`v1.4.20`):** Eliminated duplicate Vosk `_grammar_recognizer` (single recognizer only), restricted wake matching strictly to full `"سوني"` / `"يا سوني"` / `"Soony"` / `"Hey Soony"` (rejecting half-names & lookalikes like `"سون"`, `"سني"`, `"ثواني"`, `"استنى"`, `"sunny"`, `"so knee"`, `"su ni"`), required stable partial confirmation + 300–3400 Hz human speech band energy checks before wake/STT/Gemini, and rejected knocks/noise/fillers silently without calling the LLM; added `ResourceGovernor` (`backend/resource_governor.py`) enforcing a Windows kernel Job Object `HARD_CAP` at `<= 1%` CPU (`CpuRate=100`) on both backend and Electron PIDs + active `< 1 GB` RAM budget (`enforce_ram_budget`, idle Whisper unload after 60s, working-set trim, SQLite shrink, Electron cache clearing), hardened Chromium low-memory flags (`--max-old-space-size=80`, `renderer-process-limit=1`, `enable-low-end-device-mode`, `backgroundThrottling: true`), paused hidden-tab CSS animations, skipped redundant `/health` HTTP polls over open WebSocket, and added the live `حارس الموارد الذكي` (`≤ 1% CPU · < 1 GB RAM`) badge in `LogsHealthView`.
- **Zero-Leak Natural TTS, Instant Wake-Word, Sub-5s Multilingual Brain & Logo Medallion UI (`v1.4.19`):** Gemini TTS sends clean stripped text only (no `# AUDIO PROFILE` / `Audio performance direction` leaks, `v11|` cache key, per-text voice routing); instant wake-word detection without blocking on CPU Whisper in normal mode and active wake listening even while an agent task is running; strict per-turn language lock (`resolve_reply_language`) with `< 5s` thinking budget (`FAST_THINK_BUDGET_SEC = 4.2`) and parallel Groq fast race; intelligent search query crafting (`analyze_and_craft_search_query`); 49 curated `POPULAR_WINGET_APPS` + multilingual `app.install` without unnecessary safety blocks; official `soony-icon.png` glass medallion replacing the broken white VRM avatar, and dynamically resizable unclipped Dynamic Island (`MiniOrbOverlay`).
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
| `voice_style` / `tts_rate` / `tts_pitch` | `"soft-lively"` / `"+6%"` / `"+2Hz"` | Dynamic Cairo vocal warmth, speed, and pitch offsets with live `/audio/test-voice`, `12ms` prebuffer, `_smooth_tts_breath_pauses`, `_soft_deharsh_hf` EQ polish, tech acronym phonetics, and `v10` cue cache. |
| `speech_pause_grace_sec` (`v1.4.17`) | `1.8` (`0.5`–`4.5s` clamp; `0.6`–`4.0s` UI slider) | Quiet post-sentence grace wait before replying so multi-part thoughts stay in one utterance (`VoiceAudioSection` + live `OrbHeroCard` listening indicator). |
| **STT & Grounded Honesty (`v1.4.17`)** | `stt.py`, `llm_router.py`, `cua.py` | Soft STFT noise attenuation preserving whispers, hallucination/4x-repeat & Groq `no_speech_prob` filtering, `temp=0.38` voice-clip / `0.42` factual (`0.72` creative), and `[GROUNDED_HONESTY & ZERO_HALLUCINATION]` guards. |
| **License & 100-Code Cloud Binding (`v1.4.19`)** | `soony.db` (`100` `cloud_online`, `0` `standard`) + `Admin Session` (`3600s` idle) | 100 deterministic `[A-Z0-9]{8}` cloud-online codes (1 IP/device, `v2-1.4.18` cohort), `CloudSync` lookup/push for all 100 codes with offline SQLite fallback, 3-attempt app-only lock (`@mo7amed3dl`), plus IP-independent temporary admin mode (salted SHA-256 only) via UI/`Ctrl+Shift+L`/chat with instant clear (`POST /license/admin/clear`) and 1h idle auto-expiry. |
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
