## Soony v1.4.14 — ربط صناديق InstaBox السحابية، تسريع الصوت القاهري وباك Gemini الأوفلاين، وسياسة البحث الحتمية

### ما تم إضافته (What Was Added)
- **ربط كامل مع منصة InstaBox السحابية (`accounts_hub` + `172` مهارة):**
  - إضافة مزود **`InstaBox`** (`provider="instabox"`) في «الإعدادات ← ربط الحسابات» مع تشفير مفتاح `ibk_...` محلياً بـ Windows DPAPI في `soony.db` ودعم متغير البيئة `INSTABOX_API_KEY`.
  - 3 مهارات سحابية جديدة جاهزة بالأوامر الصوتية والنصية:
    - `accounts.instabox_boxes` («هات صناديق انستابوكس»): عرض الصناديق السحابية وحالتها والمواصفات (`vCPU` / `MiB`).
    - `accounts.instabox_exec` («شغل على انستابوكس <أمر>»): تنفيذ أوامر Linux والاختبارات والبناء عن بُعد داخل الصندوق النشط عبر `https://api.instabox.sh/v1`.
    - `accounts.instabox_create` («انشئ صندوق انستابوكس»): إنشاء صناديق سحابية جديدة بقالب `agent-browser`.
- **باك صوت Gemini الأوفلاين وأزرار العرض السريع (`audio/voice_pack.py` + `VoiceAudioSection.tsx`):**
  - إضافة وحدة مطابقة وفهرسة الردود الصوتية الجاهزة `backend/audio/voice_pack.py` وأزرار تشغيل فورية في إعدادات الصوت («الترحيب الرسمي»، «أنا سوني»، «قصة سوني للعرض»، «قدرات سوني»، «جاهزية الأوفلاين») وردود احتياطية ذكية عند انقطاع الإنترنت بالكامل.
  - إضافة مؤشرات الجاهزية `gemini_voice_pack_ready` و `gemini_voice_pack_count` في نقطة `GET /health`.
- **سياسة قرار البحث الحتمية (`backend/agent/search_policy.py`):**
  - محرك `decide_search` خفيف بدون تبعيات لتحديد متى يُسمح بالبحث الحي وتدقيق الحقائق بالعربية والإنجليزية مع تطبيع كامل للهمزات والتاء المربوطة.
- **قاعدة النشر المزدوج الدائمة (`.agents/rules/soony-verification.md` — Rule 8):**
  - توثيق الإعدادات والوصف والرفع على GitHub أولاً، يليه مزامنة فورية على سيرفر InstaBox (`soony` / `/data/workspace/Soony`).

### ما تم تعديله وإصلاحه (What Was Modified & Fixed)
- **تسريع استجابة Gemini TTS المباشرة بأكثر من 50x (`backend/audio/tts.py`):**
  - تقديم `gemini-3.8-flash-tts` (~`0.67s` TTFA) و `gemini-3.1-flash-tts-preview` (~`0.74s` TTFA) قبل `gemini-2.5-flash-preview-tts` البطيء، مع فرض مهلة `10s` لأول شريحة صوتية وتبريد تلقائي (`300s` cooldown) عند أي `TimeoutError`.
- **توثيق شامل للإعدادات والمهارات (`README.md`):**
  - تحديث الإصدار إلى `1.4.14` وعدد المهارات إلى `172` وإضافة جدول مرجعي لإعدادات الصوت وحساب InstaBox والمزامنة السحابية.

### الإعدادات والمتغيرات (Configuration & Settings Reference)
- `INSTABOX_API_KEY` أو «الإعدادات ← ربط الحسابات ← InstaBox»: مفتاح `ibk_...` للاتصال بـ `https://api.instabox.sh/v1`.
- `tts_engine`: `"auto"` (الافتراضي: باك Gemini المحلي ← بث Gemini المباشر ← Edge ← Piper المحلي) | `"gemini"` | `"edge"` | `"piper"`.
- `voice_gender` / `gemini_tts_voice`: `"female"` (`Leda`) أو `"male"` (`Achird`) مع `voice_style="soft-lively"`, `tts_rate="+6%"`, `tts_pitch="+2Hz"`.

### الملفات التي شملها التحديث (Touched Files)
- `.agents/rules/soony-verification.md`
- `README.md`
- `VERSION`
- `backend/config.py`
- `backend/main.py`
- `backend/audio/tts.py`
- `backend/audio/voice_pack.py`
- `backend/audio/manager.py`
- `backend/agent/search_policy.py`
- `backend/agent/skills.py`
- `backend/agent/github_skills.py`
- `backend/router/llm_router.py`
- `backend/workspace/accounts_hub.py`
- `backend/tests/test_audio_state.py`
- `backend/tests/test_search_policy.py`
- `backend/tests/test_skills_and_parity.py`
- `frontend/package.json`
- `frontend/src/types.ts`
- `frontend/src/components/settings/VoiceAudioSection.tsx`
- `scripts/build_all.ps1`
