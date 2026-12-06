## Soony v1.4.11 — ملخص التحديث

**العنوان:** feat(voice,ui): v1.4.11 match Soony voice acoustics & prosody to reference video

### ما تم إضافته وتعديله:
- تحسين النبرة والدفء الصوتي لشخصية سوني في `backend/audio/tts.py` لتطابق بصمة الصوت القاهرية الهادئة والدافئة:
  * استبدال مرشح FIR ذي النقرة الواحدة بموازن طيفي متجهي `rfft` (`_vocal_eq_gains` و`_streaming_vocal_fir`) لتعزيز الدفء الصدري (`150-350Hz`) وتقليل الرنين الأنفي (`1.6-3.4kHz`) وتنعيم الصفير (`4.5-9kHz`) مع تمرير عالٍ نظيف `<85Hz`.
  * تحديث `normalize_tts_loudness` لقياس RMS الكلام الفعلي (`abs > 0.01`, `target_rms=0.175`) وحفظ المدى الديناميكي عبر `_apply_soft_peak_safety` فوق `0.88` حتى `<=0.96` دون تشويه `tanh` القسري، وتطوير `_enqueue_raw_pcm_bytes` بمكسب أملس عبر الحزم (`stream_state`) وتوحيد `miniaudio.decode(..., nchannels=1, sample_rate=24000)`.
  * إصلاح اقتطاع `split_tts_sentences` (`merged[:6]`) ودعم أسطر `
+`، والحفاظ على فواصل التوقف (`—`، `-`، `...`) وعلامات الاستفهام (`؟`/`?`)، وإضافة فواصل نفس طبيعية بين الجمل، وإعادة ترتيب `_detect_speech_mood` لحماية الجمل الهادئة والاستفهامية مع تحسين `_build_live_tts_instruction` و`_build_gemini_director_prompt` والحفاظ على ترتيب `GEMINI_TTS_MODELS` وحارس `_detect_spoken_instruction_leak` وترقية مفتاح الكاش إلى `v8|`.
- تحديث الإعدادات والترحيل والإصدار (`backend/config.py`, `settings.example.json`, `VERSION`, `frontend/package.json`, `scripts/build_all.ps1`):
  * اعتماد الافتراضي `tts_rate="-3%"` و`tts_pitch="-2Hz"` و`tts_profile_ver=2` مع ترحيل تلقائي لمرة واحدة لملفات الصوت الأنثوي القديمة، ورفع رقم الإصدار الموحد إلى `1.4.11`.
- تحديث الواجهة وواجهة البرمجة (`backend/main.py`, `frontend/src/components/settings/VoiceAudioSection.tsx`, `frontend/src/components/SettingsView.tsx`):
  * إضافة `_normalize_tts_offset` في `PATCH /settings` و`/audio/test-voice` مع نص اختبار قصصي قاهري دافئ.
  * إضافة منزلقات سرعة النطق (`tts_rate`) ودرجة دفء وطبقة الصوت (`tts_pitch`) وتصفية أصوات Gemini حسب النوع (`FEMALE_GEMINI_VOICES` / `MALE_GEMINI_VOICES`) وتوسيع بحث الإعدادات.
- إضافة القاعدة 7 في `.agents/rules/soony-verification.md` لتوثيق الالتزام بالرفع والبناء الفوري بعد التحقق، وتوسيع الاختبارات في `test_audio_state.py`, `test_skills_and_parity.py`, `screens_and_ipc.test.tsx`.
- الاختبارات والبناء والتحقق الحي (`v1.4.11`): `84 passed` (`pytest -q`)، `0` أخطاء TypeScript، `45/45` Vitest، `vite build` نظيف، بناء `Soony.exe` (`214,003,712` B) و`Soony-Setup-1.4.11.exe` (`301,163,275` B)، والتحقق الحي `VERIFY_EXIT=0`, `ERROR_LOGS=0`, `REMAINING_PROCESSES=0`.

### سجل الالتزامات منذ الإصدار السابق (v1.4.10):
- (initial / squashed changes)

### الملفات المضافة والمعدلة في هذا الإصدار:
- `M	.agents/rules/soony-verification.md`
- `M	VERSION`
- `M	backend/audio/tts.py`
- `M	backend/config.py`
- `M	backend/main.py`
- `M	backend/tests/test_audio_state.py`
- `M	backend/tests/test_skills_and_parity.py`
- `M	frontend/package.json`
- `M	frontend/src/components/SettingsView.tsx`
- `M	frontend/src/components/settings/VoiceAudioSection.tsx`
- `M	frontend/tests/screens_and_ipc.test.tsx`
- `M	releases/versions.json`
- `M	scripts/build_all.ps1`
- `M	settings.example.json`

> تم الاحتفاظ بجميع الإصدارات والملفات السابقة على المستودع دون حذف أو تعديل.
