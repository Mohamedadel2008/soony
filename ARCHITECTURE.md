# ARCHITECTURE — سوني (Soony) — Repo Root

## 1. Core Stack
- **Frontend**: Electron + React + TypeScript + Tailwind CSS (utility-first CSS framework)
- **Backend**: Python (FastAPI) + uv (Python package manager) + PyInstaller for bundling
- **Database**: SQLite (soony.db) with DPAPI encryption on Windows
- **Licensing**: 100 deterministic cloud_online codes (8-char [A-Z0-9]{8}, SHA-256 derived)

## 2. Key Technical Decisions
- **FastAPI + uv**: Lightweight Python web framework with portable package management (not pip)
- **PyInstaller backend bundling**: Creates single .exe for Electron to load via preload (avoids Node.js runtime)
- **SQLite local storage**: Single-file database with DPAPI encryption, supports cloud sync via InstaBox
- **100 cloud license codes**: Deterministic HMAC-SHA256 generation (not random), 8-char [A-Z0-9]{8}, 1 IP/device binding, 3-strike lock policy
- **Electron + React + Tailwind**: Modern reactive desktop stack with component-based UI and utility-first CSS

## 3. Architecture Overview
- **Client-Server**: Electron frontend communicates with Python FastAPI backend via HTTP/WebSocket
- **Offline-First**: Vosk (STT) + Silero ONNX (TTS) enable local operation without internet
- **Cloud Sync**: InstaBox provider="instabox" in soony.db enables cross-device sync
- **Resource Efficiency**: <1% CPU / <1GB RAM usage enforced via resource governor

## 4. Main Components
- **Voice Engine**: Vosk (STT) + Silero ONNX (TTS) + Gemini TTS (online) + Edge TTS + Piper (fallback)
- **Wake Word**: Continuous local monitoring with Vosk + Silero ONNX (no cloud dependency)
- **License System**: 100 deterministic cloud_online codes with IP/device binding and 3-strike lock
- **Data Storage**: SQLite (soony.db) with DPAPI encryption + InstaBox cloud sync
- **Resource Governor**: Enforces <1% CPU / <1GB RAM usage limits

## 5. Critical Files
- `backend/soony-backend.spec` - PyInstaller spec for backend bundling
- `frontend/package.json` - Frontend dependencies and build scripts
- `releases/versions.json` - Version tracking and release metadata
- `soony.db` - Main database containing license codes and user data

## 6. Build Process
1. Build Python backend first: `uv run pyinstaller -y backend/soony-backend.spec`
2. Build Electron unpacked dir: `cd frontend && npm run pack:dir`
3. Build NSIS installer: `cd frontend && npm run pack:installer`
4. Final build: `powershell -ExecutionPolicy Bypass -File scripts/build_all.ps1`

## 7. Data Flow
- **Voice**: Local audio capture → Vosk STT → Silero TTS (offline) or Gemini TTS (online) → Audio playback
- **License**: soony.db stores 100 cloud_online codes with SHA-256 hashes and binding metadata
- **Cloud Sync**: InstaBox API (https://api.instabox.sh/v1) syncs soony.db across devices
- **API Routes**: Authenticated GET/POST endpoints for document access, license validation, and voice streaming

## 7. Core Stack (Arabic Summary)
- **الواجهة (Frontend)**: Electron + React + TypeScript + Tailwind CSS، مبني بـ Vite.
- **الباك إند (Backend)**: Python 3.12 (uv venv)، FastAPI، PyInstaller يبنيه `soony-backend.exe` واحد.
- **القاعدة (Database)**: SQLite (`soony.db`) مشفّرة بـ DPAPI على ويندوز، ممكن synced لـ InstaBox.
- **الترخيص (Licensing)**: 100 كود `cloud_online` مكوّدين بـ HMAC-SHA256، 8 حروف `[A-Z0-9]{8}`، binding 1 IP / 1 Device، 3 strikes lock.

## 8. Main Technical Decisions (Arabic)
1. **backend Python sidecar** — الـ AI/audio/vision heavy logic يفضل في Python (whisper, silero, onnx) من غير Node bindings.
2. **3-speed hybrid router (fast/balanced/deep)** — Gemini/Groq/OpenRouter/Ollama، يوزن بين السرعة (<5s المطلوبة) والجودة/التكلفة.
3. **SQLite المحلي + DPAPI + InstaBox cloud sync** — بيانات الصوت والشاشة مش سحاب، sync اختياري.
4. **License deterministic cohort 100 codes HMAC-SHA256 + 1IP/1جهاز + 3 strikes** — deterministic عشان cloud lookup و offline fallback يتطابقوا من نفس القائمة.
5. **Electron contextIsolation + CSP + preload contextBridge** — فصل renderer عن native APIs (الskills بتشغل powershell/command وده attack surface كبير).

## 9. Section: "مش واضح"
- **release-app/ في git?** — `release-app/win-unpacked` و installers ظاهرين في `git ls-files`؟ مش واضح لو `.gitignore` بيستثنيهم؛ النسخة EXE اللي نرفعها على GitHub release asset مش مطابقة لـ repo لو الفلوس دول متباعين.
- **InstaBox remote server** `/data/workspace/Soony` — مفيش config في repo بيحدد الـ host/credentials دي (قرأنا `settings.example.json`); مش واضح إزاي CI/local بي sync.
- **soony_central_schema.sql** — SQLite central schema, بس مش واضح مين central server ده (InstaBox؟ self-hosted؟) ولا بيستقبل إيه غير license lookup.
- **VERSION 1.4.23 vs releases notes** — notes-v1.4.20/21 موجودين في `releases/` بس `versions.json` بيتتبعهم بإزاي بالظبط (ترتيب/تحديث) مش واضح من الـ schema.
- **License "100 codes" cohort** — `LICENSE_ONLINE_CODES = 100` و `LICENSE_STANDARD_CODES = 0` و `LICENSE_TOTAL_CODES = 100`; مش واضح ليه `standard=0` ومين اللي بياخد الـ standard codes لو موجودين في نسخ قديمة.
- **Electron auto-update** — مفيش auto-updater config واضح (electron-builder publish؟); مش واضح إزاي المستخدم الحالي بيحدث من v1.4.22 لـ v1.4.23 غير download installer يدوي.
- **PyInstaller spec `soony-backend.spec`** — build من `backend/dist/soony-backend`; مش واضح الـ hidden imports/patches اللي جوه spec مين مسؤول عنها وقت الترقية.
- **safety gate** `SafetyGate` في `agent/safety.py` — مكتوب `requires_confirmation` بس مش واضح الـ policy files/whitelist فين ولا كل skill ليها confirm level خاص.
- **voices/assets** — `backend/assets/gemini_voice_pack/manifest.json` bundle 21 clip, لكن مش واضح إزاي بيتحمّل صوت wake cue cache v10 ده وقت runtime ولا build time.

## 10. Important Files (Arabic Summary)
- `VERSION` = `1.4.23`؛ `frontend/package.json` = `1.4.23`.
- `scripts/release.py` — أداة Release Canonical (versions.json + notes + git push + GitHub release + assets upload).
- `.github/workflows/ci.yml` — CI/tests قبل النشر.
- `start-soony.bat` — للدخول للتطبيق.
- `releases/versions.json` — سجل كل الإصدارات (history).