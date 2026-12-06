---
name: soony-release-verify
description: >-
  Run full test suites, rebuild PyInstaller backend and Electron win-unpacked
  package, and verify live packaged Soony.exe metrics on Windows. Use when
  finalizing changes in D:\Soony or validating a packaged Soony release.
---

# Soony Release Build & Live Verification

## Steps

1. Run static checks and unit suites:
   - Backend: `D:\Soony\backend\.venv\Scripts\python.exe -m pytest D:\Soony\backend\tests -v --tb=short --disable-warnings`
   - Frontend: in `D:\Soony\frontend`, run `npx tsc --noEmit` and `npx vitest run`

2. Stop running instances to avoid PyInstaller / Electron file locks:
   - `Get-Process -Name "Soony","soony-backend" -ErrorAction SilentlyContinue | Stop-Process -Force`

3. Rebuild backend binary and Electron package:
   - In `D:\Soony\backend`: `D:\Soony\backend\.venv\Scripts\pyinstaller.exe -y D:\Soony\backend\soony-backend.spec`
   - In `D:\Soony\frontend`: `npm run pack:dir`

4. Run packaged live verification with loopback proxy bypass:
   - Set `$env:NO_PROXY = "127.0.0.1,localhost"; $env:no_proxy = "127.0.0.1,localhost"`
   - Verify `/health` (`200`, `phase=standby`), idle CPU `< 1%`, idle RAM `< 1024 MB`, zero `error` logs, media/research/skill smoke checks, and clean shutdown (`REMAINING_PROCESSES=0`) after `"اقفلي يا سوني"`.
