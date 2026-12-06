## Soony v1.4.9 — ملخص التحديث

**العنوان:** feat(tts): v1.4.9 restore natural strong Egyptian female Leda voice

### ما تم إضافته وتعديله:
- استعادة صوت البنت المصري الطبيعي القوي (Leda) في `backend/audio/tts.py`:
  * إعادة ترتيب نماذج النطق المخصصة via `_ordered_gemini_tts_models()` (`gemini-2.5-flash-preview-tts` أولاً للصوت البشري المصري الطبيعي، يليه `gemini-3.1-flash-tts-preview` للبث السريع، ثم `gemini-3.8-flash-tts` و`gemini-3.8-flash-lite-tts`).
  * إضافة `_build_gemini_director_prompt()` بصيغة `# DIRECTOR'S NOTES` + `#### TRANSCRIPT` لمنح سوني نبرة قاهرية أنثوية ناعمة ودافئة ومعبّرة مع ضمان عدم نطق أي تعليمات إنجليزية (`LEAK_EN=NO`).
  * رفع قوة ونقاء الصوت (`target_rms=0.22` وsoft-knee limiter في `normalize_tts_loudness` وموازن مستوى ديناميكي في `_enqueue_raw_pcm_bytes` للبث المباشر، وإطالة مهلة Gemini إلى `24s`/`28s`).
  * تحديث مفتاح الكاش إلى `v5|` لتنظيف نغمات الترحيب القديمة وإعادة توليد `7/7` نغمات كاش بصوت Gemini Leda (`wav=7`, `mp3=0`).
- تحديث أرقام الإصدار (`1.4.9`) في `VERSION` و`frontend/package.json` و`backend/config.py` واختبارات `test_audio_state.py` و`test_security_audit.py`.
- التحقق: `82 passed` (`pytest`), `0` أخطاء TypeScript (`tsc --noEmit`), `44/44` Vitest، إعادة بناء `Soony.exe` (`214,003,712` B) والمثبت `Soony-Setup-1.4.9.exe` (`301,148,683` B)، والتحقق الحي `VERIFY_EXIT=0`, `ERROR_LOGS=0`.

### سجل الالتزامات منذ الإصدار السابق (v1.4.8):
- (initial / squashed changes)

### الملفات المضافة والمعدلة في هذا الإصدار:
- `M	VERSION`
- `M	backend/audio/tts.py`
- `M	backend/config.py`
- `M	backend/tests/test_audio_state.py`
- `M	backend/tests/test_security_audit.py`
- `M	frontend/package.json`
- `M	releases/versions.json`

> تم الاحتفاظ بجميع الإصدارات والملفات السابقة على المستودع دون حذف أو تعديل.
