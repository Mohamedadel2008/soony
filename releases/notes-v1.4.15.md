## Soony v1.4.15 — تحديث الصوت الفوري الموحّد، 150 كود تفعيل (محلي وسحابي)، الموسوعة الإسلامية الموسّعة، ومراجعة أزرار الواجهة

### ما تم إضافته (Added):
- **حزمة الصوت الموحّدة من Gemini وبث الجمل الفوري بدون تأخير:**
  - توليد فهرس الحزمة الصوتي الكامل `backend/assets/gemini_voice_pack/manifest.json` (`21` مقطع MP3 بصوت `Leda` الجاهز محلياً، `ready=True`، حجم مضغوط `< 3 MB` بعد إزالة نسخ `.wav` المكررة).
  - إضافة واجهة `TTSEngine.speak_streaming_sentences()` و `_speak_sentence_stream()` و `_can_pipeline_gemini()` في `backend/audio/tts.py` لتشغيل الجملة الأولى فورياً عبر Gemini Live/TTS بينما يتم تجهيز الجمل التالية بالتوازي في الخلفية.
  - إضافة خط أنابيب البث المبكر من LLM إلى TTS في `/chat/stream` (`backend/main.py`) لنطق الجمل المكتملة (`>= 22` حرفاً) أثناء توليد باقي الرد، مع حماية وسم `<<EXEC_GOAL>>` ومنع تكرار نطق أي جملة عبر `_remaining_after_early_tts()`.
- **نظام التفعيل بـ 150 كود (8 رموز) وحماية IP واحد / جهاز واحد:**
  - توسيع قاعدة الأكواد في `backend/storage/db.py` إلى `150` كود `[A-Z0-9]{8}` (`100` كود قياسي `standard` محلي + IP، و`50` كود سحابي `cloud_online` مربوط بقاعدة البيانات الأونلاين عبر `remote_license_binding_lookup` و `remote_license_binding_push` في `backend/storage/cloud_sync.py`).
  - إضافة `frontend/build/installer.nsh` (NSIS `customInit`, `customCheckAppRunning`, `customInstall`, `customUnInit`) لإنهاء العمليات الجارية وتنظيف ملفات التثبيت القديمة تلقائياً مع الحفاظ الكامل على `%LOCALAPPDATA%\Soony\data` واستمرار التفعيل وحالة القفل عبر التحديثات.
  - توليد قوائم الـ 150 كود خارج Git في `data/license_codes_150.txt` (محمي عبر `.gitignore` و `scripts/release.py`).
- **توسيع الموسوعة الإسلامية الموثّقة (`123` مدخلاً معتمداً):**
  - توسيع `backend/agent/religious_knowledge.py` إلى `123` مدخلاً موثقاً من القرآن الكريم والحديث الصحيح والعقيدة والفقه والأذكار والسيرة النبوية، مع تطبيع البحث للعامية المصرية (`_COLLOQUIAL_PHRASE_MAP` و `_COLLOQUIAL_TOKEN_MAP`).
- **مراجعة وربط كافة أزرار وإجراءات الواجهة (`frontend/src/**`):**
  - إضافة دوال `openExternalUrl()` و `copyTextToClipboard()` الموحّدة في `frontend/src/utils/api.ts` مع إشعارات واضحة ورسائل خطأ صادقة، وربط كل الأزرار، الروابط الخارجية، وواجهة قفل التفعيل بـ 3 محاولات (`@mo7amed3dl`).

### ما تم تعديله وإصلاحه (Modified & Fixed):
- **تسريع الاستجابة 10x والذكاء التنفيذي (`backend/audio/manager.py`, `backend/router/llm_router.py`, `backend/audio/tts.py`):**
  - خفض عتبة بدء الصوت `_enqueue_raw_pcm_bytes` من `60ms` إلى `12ms` (`0.012s`)، وترقية مفتاح ذاكرة النداء `_cue_cache_key` إلى `v10`.
  - تقليص `silence_tail_sec` من `0.45` إلى `0.24` ثانية و `_post_task_wake_cooldown` إلى `0.45` ثانية وخط التحوّط الصوتي السريع (Groq hedge) إلى `1.15` ثانية مع `thinking_budget=0` لنماذج `fast`.
  - تقوية الانحياز التنفيذي الفوري (Action-First) عبر `SkillRegistry.match_natural_goal` ومهام مساحة العمل في `dispatch_direct_intent` وحارس الأسئلة المعرفية `_ARABIC_INFO_QUESTION_RE`.
- **تحديث نظام القفل التدريجي بـ 3 محاولات (`backend/storage/db.py`, `backend/main.py`, `LicenseSecuritySection.tsx`, `LicenseGateOverlay.tsx`):**
  - رسائل تحذير تدريجية دقيقة (المحاولة 1: تنبيه IP مختلف، المحاولة 2: توجيه واتساب `@mo7amed3dl` مع زر نسخ مباشر، المحاولة 3: قفل التطبيق نهائياً في SQLite `app_locked=True` و HTTP `403` بدون أي حذف لملفات النظام).
- **تحديث الإصدار إلى `1.4.15` والاختبارات والوثائق:**
  - ترقية الإصدار في `VERSION`, `backend/config.py`, `frontend/package.json`, `scripts/build_all.ps1`, و `README.md`.
  - **نتائج الاختبارات بعد التعديل النهائي:**
    - Backend (`pytest -q`): **125 passed** (0 failures).
    - Frontend (`npx tsc --noEmit` & `vitest run`): **0 TS errors**, **7 files / 50 tests passed**.

### الملفات المضافة والمعدلة:
- `VERSION`, `README.md`, `.gitignore`, `scripts/build_all.ps1`, `scripts/release.py`
- `backend/config.py`, `backend/main.py`, `backend/audio/tts.py`, `backend/audio/voice_pack.py`, `backend/audio/manager.py`, `backend/router/llm_router.py`, `backend/storage/db.py`, `backend/storage/cloud_sync.py`, `backend/agent/religious_knowledge.py`, `backend/assets/gemini_voice_pack/manifest.json`
- `backend/tests/test_audio_state.py`, `backend/tests/test_router.py`, `backend/tests/test_skills_and_parity.py`, `backend/tests/test_security_audit.py`
- `frontend/package.json`, `frontend/build/installer.nsh`, `frontend/src/App.tsx`, `frontend/src/types.ts`, `frontend/src/utils/api.ts`, `frontend/src/components/**`, `frontend/tests/parity_features.test.tsx`, `frontend/tests/button_audit_and_license.test.tsx`
