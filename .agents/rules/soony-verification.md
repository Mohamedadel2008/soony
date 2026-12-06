---
description: Core correctness, media/file validation, cache invalidation, and build invariants for the Soony desktop assistant.
---

# Soony Engineering & Verification Rules

1. **Never fake `ok=True` on stubbed or degraded outputs:**
   - Image generation (`creative.generate_image*`) and video generation (`creative.generate_video*`) must validate byte size (`>25 KB` PNG, `>40 KB` playable `.mp4` stream), pixel variance (reject blank/uniform error placards), and return `ok=False` if no non-stub output exists.
   - Multi-page research (`deep_research`) must validate generated `.docx`/`.pdf` formatting (RTL `w:bidi` for Arabic) and verify minimum requested page counts rather than truncating silently.

2. **TTS wake-cue cache versioning & prompt isolation:**
   - Never pass English performance/voice directions inside `contents=` sent to `gemini-*-tts` models; keep delivery guidance in Live `system_instruction` only.
   - Whenever changing cue text, voice formatting, or TTS prompt logic, bump the cache key version in `_cue_cache_key()` and purge stale `data/cache/cue_*.*` files so old poisoned audio cannot replay.

3. **Loopback checks under local HTTP proxies:**
   - Always test local backend endpoints (`http://127.0.0.1:8765` and Ollama `127.0.0.1:11434`) with `NO_PROXY=127.0.0.1,localhost` or `httpx.Client(trust_env=False)` so Windows/sandbox `HTTP_PROXY` variables do not cause `400 Direct IP access is not allowed`.

4. **Paired rebuild before live packaged testing:**
   - After editing backend Python files or frontend/Electron files, stop running `Soony` / `soony-backend` processes first, then run both `pyinstaller.exe -y D:\Soony\backend\soony-backend.spec` and `npm run pack:dir` (in `D:\Soony\frontend`) before running live tests against `D:\Soony\release-app\win-unpacked\Soony.exe`.

5. **Cumulative non-destructive GitHub releases (`Mohamedadel2008/soony`):**
   - NEVER delete, overwrite, amend, or `--force` push existing GitHub commits, tags, releases, or release assets. Every new change creates a new incremental tag (e.g. `v1.4.6` -> `v1.4.7`) and a brand-new full Release while leaving all previous versions untouched.

6. **Detailed changelog on every commit & GitHub Release:**
   - Every commit and every GitHub Release uploaded via `D:\Soony\scripts\sync_github_release.ps1` must clearly document **what was added (`ما تم إضافته`) and what was modified/fixed (`ما تم تعديله`)** plus the list of touched files (`-Details` / `-NotesFile`).
