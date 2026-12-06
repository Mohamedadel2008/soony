## Soony v1.4.7 — ملخص التحديث

**العنوان:** feat(soony): v1.4.7 religious corpus, all buttons wired, 50-code 1-IP license lock & NSIS setup exe

### ما تم إضافته وتعديله:
- Full Islamic Knowledge Base (backend/agent/religious_knowledge.py): verified Quran, Tafsir, Azkar, Forty Nawawi Hadith, Fiqh, and Seerah/Prophets corpus + /religion/search & /religion/ask API + religion.ask & religion.azkar skills (169 total skills), seeded as archive tier without crowding non-religious prompts.
- Every UI button & workflow wired (UI parity + Settings /app/check-updates button + real online/local sync hooks).
- 50-Code Single-IP License Gate & 3-Strike Safe App Lock (storage/db.py, main.py HTTP 403 app_locked guard, LicenseGateOverlay.tsx, SettingsView license card, cross-instance sync enforcement without destructive OS actions).
- NSIS Installer & Unpacked Build: Soony-Setup-1.4.7.exe + win-unpacked/Soony.exe verified live (69/69 pytest, tsc clean, 35/35 vitest, ERROR_LOGS=0, REMAINING_PROCESSES=0).

### سجل الالتزامات منذ الإصدار السابق (v1.4.6):


### الملفات المضافة والمعدلة في هذا الإصدار:
- `A	backend/agent/religious_knowledge.py`
- `M	backend/agent/skills.py`
- `M	backend/main.py`
- `M	backend/router/llm_router.py`
- `M	backend/soony-backend.spec`
- `M	backend/storage/cloud_sync.py`
- `M	backend/storage/db.py`
- `M	backend/storage/soony_central_schema.sql`
- `M	backend/tests/test_skills_and_parity.py`
- `M	frontend/package.json`
- `M	frontend/src/App.tsx`
- `M	frontend/src/components/HomeView.tsx`
- `A	frontend/src/components/LicenseGateOverlay.tsx`
- `M	frontend/src/components/MemoryMapView.tsx`
- `M	frontend/src/components/SettingsView.tsx`
- `M	frontend/src/components/WorkspaceView.tsx`
- `M	frontend/src/types.ts`
- `M	frontend/tests/parity_features.test.tsx`
- `M	releases/versions.json`
- `M	scripts/github_release_helper.py`
- `M	scripts/sync_github_release.ps1`

> تم الاحتفاظ بجميع الإصدارات والملفات السابقة على المستودع دون حذف أو تعديل.
