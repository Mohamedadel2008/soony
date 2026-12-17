## Soony v1.4.17 — سمع أوضح، مهلة تريث قبل الرد، منع الهلوسة، ونطق مصري أنعم

### ما تم إضافته (Added):
- **مهلة التريث الهادئة قبل الرد (`speech_pause_grace_sec`):**
  - إضافة الإعداد `speech_pause_grace_sec: float = 1.8` في `backend/config.py` (`SoonySettings` + `_clamp_speech_pause_grace_sec` في النطاق `0.5`–`4.5` ثانية)، وربطه في `PATCH /settings` (`backend/main.py`) و `_resolve_speech_pause_grace_sec` (`backend/audio/manager.py`).
  - تطوير `_record_utterance` في `backend/audio/manager.py` ليستخدم `speech_pause_grace_sec` بدل `0.24` ثانية الثابتة، مع توسيع `pre_buffer` إلى `20` فريم (~600ms)، إعادة ضبط `self.vad.reset()` في بداية كل التقاط، عرض إشعار الواجهة الهادئ `"مستنيك لو هتكمل كلام..."` بعد `0.45s` صمت واستئناف التسجيل في نفس المقطع فوراً عند استكمال الجملة.
  - إضافة `speech_pause_grace_sec` في `frontend/src/types.ts`، وشريط تمرير تفاعلي (`0.6`–`4.0` ثانية، خطوة `0.2`، الافتراضي `1.8` ثانية) في `frontend/src/components/settings/VoiceAudioSection.tsx`، ومؤشر الحالة الهادئ `data-testid="orb-listening-status"` في `frontend/src/components/home/OrbHeroCard.tsx`.
- **سمع أوضح وحماية ضد الهلاوس الصوتية (`backend/audio/stt.py`, `backend/audio/vad.py`):**
  - إعادة كتابة `preprocess_speech_audio` باستخدام `_highpass_80hz_vectorized` وفلترة طيفية ناعمة متجهة `_soft_noise_attenuation` لقمع ضوضاء المروحة والخلفية مع الحفاظ على الهمس والحروف الضعيفة.
  - إضافة `EGYPTIAN_BILINGUAL_STT_PROMPT` وتوسيع `HALLUCINATION_PHRASES` و `_is_garbage_transcript` و `_has_meaningful_repetition` لرفض هلاوس الصمت وتكرار الكلمات/المقاطع (`4+` مرات)، وإضافة `_extract_groq_transcript` لفلترة مقاطع `verbose_json` عالية `no_speech_prob` (`> 0.72` مع `avg_logprob < -1.15` أو `> 0.88`).
  - تحصين `subtract_speaker_echo` في `backend/audio/vad.py` بحسابات `float64` وارتباط مطبّع وإخراج `float32` نظيف بدون قفزات رقمية عند الصمت أو القيم غير المنتهية.
- **الصدق المعرفي ومنع الاختراع والهلوسة (`backend/router/llm_router.py`, `backend/agent/cua.py`):**
  - إضافة قواعد `[GROUNDED_HONESTY & ZERO_HALLUCINATION]` في `_build_voice_card_rules` و `build_system_prompt` وخطط وحلقات `ComputerUseAgent` (`_plan_steps`, `_run_visual_agent_loop`, `_run_coding_agent_loop`, `type_active_doc`, `camera_capture`).
  - إضافة `_resolve_generation_temperature` (`0.42` للاستعلامات العادية وJSON، و`0.72` للكتابة الإبداعية)، وخفض `temperature` في `generate_from_voice_clip` إلى `0.38` مع رفض `[SILENT]`/`[NOISE]`/`[صمت]` والنصوص الخالية من الحروف.
  - توسيع `_FAKE_DONE_CLAIMS_RE` و `enforce_honest_execution_claims`، ومنع `execute_goal` من إرجاع `ok=True` عند رفض كل الخطوات (`executed_steps == 0`)، ومنع إنهاء `done` بعد خطوة فاشلة بدون تحقق، ومنع `chrome_google_search` من تخزين نص البحث كملخص وهمي.
- **نطق مصري أنعم وتنعيم الترددات الحادة (`backend/audio/tts.py`):**
  - إضافة `_smooth_tts_breath_pauses` لوقفات تنفس طبيعية حول الأقواس والفواصل والشرطات، وتوسيع `_EDGE_EGYPTIAN_GLOSSARY` وإضافة `_AR_TECH_ACRONYMS_FOR_EDGE` و `_AR_TECH_EXTRA_FOR_PIPER` وفصل البادئات العربية الملتصقة بالمصطلحات الإنجليزية، وإضافة توجيهات `Pacing & Breath` و `Code-Switching` في `_build_gemini_director_prompt`، وإضافة `_soft_deharsh_hf` مع الحفاظ التام على كاش النداء `v10`.

### ما تم تعديله وإصلاحه (Modified & Fixed):
- استبدال شرط `silence_tail_sec <= 0.25` القديم في `backend/tests/test_audio_state.py` بالتحقق من `speech_pause_grace_sec` (`1.8` ث افتراضياً، `0.5`–`4.5` ث)، وإضافة اختبارات شاملة لالتقاط الجملتين عبر صمت `0.72s` في مقطع واحد، واختبارات STT/Groq/AEC/LLM/CUA/TTS و`PATCH /settings` وواجهة Vitest (`frontend/tests/speech_pause_grace.test.tsx`).
- تأمين `URL.revokeObjectURL` داخل `settingsHelpers.ts` و `LogsHealthView.tsx`، وإضافة سكربت `typecheck` في `frontend/package.json`، وتحديث `VERSION` و `backend/config.py` و `scripts/build_all.ps1` و `README.md` إلى `1.4.17`.
- **نتائج الاختبارات والبناء بعد التعديل النهائي:**
  - Backend (`pytest -q`): **134 passed** (`0` failures).
  - Frontend (`npm run typecheck` & `npm test`): **0** أخطاء TypeScript، **9 files / 55 tests passed**.
  - Build (`scripts/build_all.ps1`): `Soony.exe` (`214,003,712` bytes) و `Soony-Setup-1.4.17.exe` (`303,534,585` bytes).

### الملفات المضافة والمعدلة:
- `VERSION`, `README.md`, `scripts/build_all.ps1`, `releases/v1.4.17.md`, `releases/notes-v1.4.17.md`, `releases/versions.json`
- `backend/config.py`, `backend/main.py`, `backend/audio/vad.py`, `backend/audio/stt.py`, `backend/audio/manager.py`, `backend/audio/tts.py`, `backend/router/llm_router.py`, `backend/agent/cua.py`
- `backend/tests/test_audio_state.py`, `backend/tests/test_router.py`, `backend/tests/test_phase3_agent.py`, `backend/tests/test_skills_and_parity.py`
- `frontend/package.json`, `frontend/src/types.ts`, `frontend/src/components/settings/VoiceAudioSection.tsx`, `frontend/src/components/home/OrbHeroCard.tsx`, `frontend/src/components/settings/settingsHelpers.ts`, `frontend/src/components/LogsHealthView.tsx`, `frontend/tests/speech_pause_grace.test.tsx`

> تم الاحتفاظ بجميع الإصدارات والملفات السابقة على المستودع دون حذف أو تعديل (`v1.4.5`..`v1.4.16`).
