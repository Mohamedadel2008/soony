## Soony v1.4.10 — ملخص التحديث

**العنوان:** feat(audio,build): v1.4.10 restore Live Egyptian female voice with leak guard, portable bat, standalone build & single release.py

### ما تم إضافته وتعديله:
- استعادة صوت البنت المصري الطبيعي مع تعليمات الأداء الصوتي مع منع تسريبها للمستخدم (`backend/audio/tts.py`):
  * إرجاع Gemini Live Native Audio (`_speak_streamed_live_gemini` و`_synthesize_live_gemini_audio`) كأولوية أولى لنبرة قاهرية بشرية رقيقة وناعمة وقوية.
  * تمرير تعليمات الأداء الصوتي داخل `system_instruction` (`_build_live_tts_instruction`) بدون عبارات تثير الترديد، مع تفعيل `output_audio_transcription` وفحص `_detect_spoken_instruction_leak()` لقطع أي تسريب فوراً والتحويل لـ Gemini TTS (`gemini-2.5-flash-preview-tts` / `gemini-3.1-flash-tts-preview` بصيغة `# DIRECTOR'S NOTES`).
  * ترقية مفتاح كاش الترحيب إلى `v6|` وإبقاء توازن القوة `target_rms=0.22` وsoft-knee limiter.
- إزالة آخر مسارات `D:\Soony` من `start-soony.bat` (عبر `%~dp0`) وتعليق `launcher.py`.
- حذف سكربتات الإطلاق المكررة (`sync_github_release.ps1` و`github_release_helper.py`) والإبقاء على `scripts/release.py` الموحد فقط.
- بناء مستقل بخطوة واحدة عبر `frontend/electron/beforePack.cjs`: يبني `soony-backend.exe` تلقائياً بـ PyInstaller إذا لم يكن مبنياً عند تشغيل `npm run pack:dir` أو `npm run pack:installer`.
- الاختبارات والتحقق: `82 passed` (`pytest`)، `0` أخطاء TypeScript، `44/44` Vitest، اختبار بناء نظيف من الصفر بدون `backend/dist` مسبق (`Soony.exe` 214,003,712 B و`Soony-Setup-1.4.10.exe` 301,151,336 B)، والتحقق الحي `VERIFY_EXIT=0`, `ERROR_LOGS=0`.

### سجل الالتزامات منذ الإصدار السابق (v1.4.9):
- (initial / squashed changes)

### الملفات المضافة والمعدلة في هذا الإصدار:
- `M	.agents/rules/soony-verification.md`
- `M	README.md`
- `M	VERSION`
- `M	backend/agent/launcher.py`
- `M	backend/audio/tts.py`
- `M	backend/config.py`
- `M	backend/tests/test_audio_state.py`
- `M	backend/tests/test_security_audit.py`
- `M	backend/tests/test_skills_and_parity.py`
- `M	frontend/electron/beforePack.cjs`
- `M	frontend/package.json`
- `M	releases/versions.json`
- `M	scripts/build_all.ps1`
- `D	scripts/github_release_helper.py`
- `D	scripts/sync_github_release.ps1`
- `M	start-soony.bat`

> تم الاحتفاظ بجميع الإصدارات والملفات السابقة على المستودع دون حذف أو تعديل.
