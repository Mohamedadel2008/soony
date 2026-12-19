---
trigger: always_on
description: Core correctness, media/file validation, cache invalidation, and build invariants for the Soony desktop assistant.
---

# Soony Engineering & Verification Rules

1. **Never fake `ok=True` on stubbed or degraded outputs:**
   - Image generation (`creative.generate_image*`) and video generation (`creative.generate_video*`) must validate byte size (`>25 KB` PNG, `>40 KB` playable `.mp4` stream), pixel variance (reject blank/uniform error placards), and return `ok=False` if no non-stub output exists.
   - Multi-page research (`deep_research`) must validate generated `.docx`/`.pdf` formatting (RTL `w:bidi` for Arabic) and verify minimum requested page counts rather than truncating silently.

2. **TTS wake-cue cache versioning & prompt isolation:**
   - Keep expressive Egyptian Cairo vocal acting instructions strictly inside Live `system_instruction` (`_build_live_tts_instruction`) or Gemini TTS `# DIRECTOR'S NOTES` (`_build_gemini_director_prompt`), NEVER allow unstripped instructions to be spoken aloud (`_strip_ai_instructions_for_speech` + real-time `output_audio_transcription` leak abort guard).
   - Whenever changing cue text, voice formatting, or TTS prompt logic, bump the cache key version in `_cue_cache_key()` and purge stale `data/cache/cue_*.*` files so old poisoned audio cannot replay.

3. **Loopback checks under local HTTP proxies:**
   - Always test local backend endpoints (`http://127.0.0.1:8765` and Ollama `127.0.0.1:11434`) with `NO_PROXY=127.0.0.1,localhost` or `httpx.Client(trust_env=False)` so Windows/sandbox `HTTP_PROXY` variables do not cause `400 Direct IP access is not allowed`.

4. **Paired rebuild before live packaged testing:**
   - After editing backend Python files or frontend/Electron files, stop running `Soony` / `soony-backend` processes first, then run `scripts/build_all.ps1` (or `pyinstaller.exe -y backend/soony-backend.spec` followed by `npm run pack:dir` in `frontend/`) before running live tests against `release-app/win-unpacked/Soony.exe`.

5. **Cumulative non-destructive GitHub releases (`Mohamedadel2008/soony`):**
   - **NEVER run `git push --force`, `git push -f`, or `git push --force-with-lease`** on any branch or tag.
   - NEVER delete, overwrite, amend (`git commit --amend`), or force-replace existing GitHub commits, tags, releases, or release assets. Every new change creates a new incremental tag (e.g. `v1.4.7` -> `v1.4.8`) and a brand-new full Release while leaving all previous versions untouched.

6. **Detailed changelog on every commit & GitHub Release:**
   - Every commit and every GitHub Release uploaded via `scripts/release.py` must clearly document **what was added (`ما تم إضافته`) and what was modified/fixed (`ما تم تعديله`)** plus the list of touched files (`--details` / `--notes-file`), written strictly as UTF-8 without BOM (`\n` line endings).

7. **Immediate commit, build & push on verified completion:**
   - The user prefers completed, verified changes to be committed, rebuilt (backend + Electron unpacked/NSIS installer), and pushed immediately to GitHub (`scripts/release.py` with cumulative incremental version tag, never `--force`) without holding edits locally.

8. **Mandatory Two-Step Deploy on Every Edit (Even 1 Line — GitHub First + Full Docs/Settings, Then InstaBox Server):**
   - For **every single modification** (even a 1-line fix):
     1. **GitHub First (with Full Description & Settings):** Document all added/changed settings, descriptions, capabilities, and touched files in `README.md` / release notes (`UTF-8` no BOM, `\n`), commit cleanly, and push/release to `https://github.com/Mohamedadel2008/soony` first.
     2. **Server Second (InstaBox Cloud Sync):** Immediately after pushing to GitHub, sync and update the remote InstaBox server (`soony` / `/data/workspace/Soony` via `instabox exec soony --cwd /data/workspace/Soony -- "git fetch origin main && git reset --hard origin/main"`, rebuilding/re-syncing `uv` or `npm` dependencies whenever lockfiles or frontend assets changed) and verify remote `HEAD` matches GitHub.
