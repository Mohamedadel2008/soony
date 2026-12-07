## Soony v1.4.12 — ملخص التحديث

**العنوان:** feat(voice,ui): v1.4.12 fix Gemini wake-cue quota drain, crisp Edge clarity (+6%/+2Hz) & honest engine telemetry

### ما تم إضافته وتعديله:
- منع استنزاف حصة Gemini Free Tier أثناء تشغيل نغمات النداء وتحسين وضوح النطق المصري القاهري في `backend/audio/tts.py`:
  * إيقاف استدعاء Gemini TTS / Live من داخل `warm_wake_cue()` والاقتصار على `Edge (ar-EG-SalmaNeural)` -> `Piper` محلياً لحفظ 100% من حصة Gemini للدردشة واختبارات الصوت، مع ترقية مفتاح الكاش إلى `v9|`.
  * إعادة ترتيب `GEMINI_TTS_MODELS` (`gemini-2.5-flash-preview-tts` ثم `gemini-3.1-flash-tts-preview` ثم `gemini-3.8-flash-tts` ثم `gemini-3.8-flash-lite-tts`) وتخطي نموذج `lite` في الجمل العربية القصيرة (`<18` حرفاً) عبر `_ordered_gemini_tts_models(text)`.
  * تبسيط `_build_gemini_director_prompt()` و`_build_live_tts_instruction()` إلى تعليمات قاهرية صافية خالية من المصطلحات الصوتية الرقمية لمنع أي هلوسة أو خلط لغات.
  * إضافة `_apply_model_cooldown()` (`400`/`403` لمدة `1800` ثانية، `404`/`PerDay` لمدة `3600` ثانية، `429` لمدة `60` ثانية) وتتبع `last_used_engine` و`last_used_model` في `TTSEngine`.
  * إصلاح `_vocal_eq_gains()` (`polish_vocal_pcm` و`_streaming_vocal_fir`) لإبقاء ترددات الحروف الساكنة (`1.2-3.5kHz`) واضحة وحادة بدون كتم (`+1.4dB` دفء @ `220Hz`، `-0.7dB` @ `2500Hz`، وتنعيم صفير لطيف فوق `5.8kHz`)، وضبط `_resolve_edge_rate_pitch` وتقليص فواصل التوقف الطويلة (`...` -> `، ` في `_format_egyptian_tts_text(for_engine="edge")` وفواصل `0.12s`/`0.16s`).
- تحديث الإعدادات الافتراضية والترحيل والإصدار الموحد إلى `1.4.12` (`backend/config.py`, `settings.example.json`, `VERSION`, `frontend/package.json`, `scripts/build_all.ps1`):
  * اعتماد الافتراضي المريح الواضح `tts_rate="+6%"` و`tts_pitch="+2Hz"` و`tts_profile_ver=3` مع ترحيل لمرة واحدة لملفات الصوت الأنثوي القديمة مع حفظ أي تعديلات يدوية لاحقة.
- تحديث API وواجهة إعدادات الصوت (`backend/main.py`, `frontend/src/components/settings/VoiceAudioSection.tsx`):
  * إضافة `_arabic_spoken_user_name()` لتطبيع الأسماء اللاتينية إلى عربية (`Mohamed` -> `محمد`، `User` -> `صديقي`) في `/audio/test-voice`، وعرض `engine_used` و`model_used` الصادقين في الاستجابة ورسالة واجهة المستخدم (`voiceTestMsg`).
  * تحديث منزلقات السرعة والطبقة إلى `+6%` / `+2Hz` وإضافة زر `استعادة الافتراضي (+6% · +2Hz)`.
- توسيع الاختبارات والتحقق (`backend/tests/test_audio_state.py`, `backend/tests/test_skills_and_parity.py`, `frontend/tests/screens_and_ipc.test.tsx`):
  * `85 passed` (`pytest -q`), `0` أخطاء TypeScript (`npx tsc --noEmit`), `45/45` Vitest (`npm test`), `vite build` نظيف.
  * تحقق Edge الطيفي + Whisper: `GEM_WAKE_CALLS=0`, `CENT=588.0Hz`, `PRES_1200_3500=9.46%`, `CREST=15.07dB`, `WHISPER_LANG=ar (PROB=1.00)`.
  * إعادة البناء والتحقق الحي (`Soony.exe` `214,003,712` B و`Soony-Setup-1.4.12.exe` `301,160,247` B): `VERIFY_EXIT=0`, `ERROR_LOGS=0`, `REMAINING_PROCESSES=0`.

### سجل الالتزامات منذ الإصدار السابق (v1.4.11):
- (initial / squashed changes)

### الملفات المضافة والمعدلة في هذا الإصدار:
- `M	VERSION`
- `M	backend/audio/tts.py`
- `M	backend/config.py`
- `M	backend/main.py`
- `M	backend/tests/test_audio_state.py`
- `M	backend/tests/test_skills_and_parity.py`
- `M	frontend/package.json`
- `M	frontend/src/components/settings/VoiceAudioSection.tsx`
- `M	frontend/tests/screens_and_ipc.test.tsx`
- `M	releases/versions.json`
- `M	scripts/build_all.ps1`
- `M	settings.example.json`

> تم الاحتفاظ بجميع الإصدارات والملفات السابقة على المستودع دون حذف أو تعديل.
