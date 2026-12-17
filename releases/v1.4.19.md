## Soony v1.4.19 — الصوت الطبيعي بلا تسريب تعليمات، النداء الفوري، سرعة العقل أقل من 5 ثوانٍ، 100 كود سحابي أونلاين، وهوية الواجهة الجديدة

### ما تم إضافته وإصلاحه (Added & Fixed):
- **إصلاح صوت سوني ومنع تسريب تعليمات المخرج نهائياً (`backend/audio/tts.py`, `backend/audio/manager.py`, `backend/audio/wake_word.py`, `backend/config.py`):**
  - إرسال النص الصافي المنقّى فقط في `contents=` لمسارات Gemini TTS (`_speak_streamed_gemini`, `_synthesize_gemini_audio`) عبر `_build_gemini_tts_prompt` دون أي تسريب لـ `# AUDIO PROFILE` أو `# DIRECTOR'S NOTES` أو `Audio performance direction`، مع توسيع فلتر `_strip_ai_instructions_for_speech`.
  - تمرير `text=text` إلى `_resolve_tts_voice(settings, text=text)` لتكييف الصوت تلقائياً مع لغة الرد، وتخطي `_format_egyptian_tts_text` للنصوص غير العربية، وتخفيض مهلة Gemini TTS إلى `8.5s` / TTFA إلى `5.5s` وترقية مفتاح كاش نداءات الاستجابة إلى `v11|`.
  - **استجابة فورية لنداء "سوني" بدون تعليق CPU Whisper:** قبول النداء مباشرة في الوضع العادي (`not noisy_room_mode`) مع فحص طاقة الصوت البشري، وتفعيل الاستماع لـ "سوني" حتى أثناء انشغال الوكيل (`_is_agent_busy()`) لمقاطعة المهمة الجارية بهدوء والاستماع فوراً، مع خفض عتبات Silero VAD وفترة التهدئة وتوسيع `wake_variants` (`يا سوني`, `صوني`, `sunny`, `sony`, `hey soony`).
  - ترحيل تلقائي في `SettingsManager._load` لمسح أي رابط قديم يحتوي على `soony.vrm`.
- **عقل أسرع من 5 ثوانٍ + قفل اللغة الصارم + صياغة البحث الذكية + تثبيت البرامج بـ winget (`backend/router/llm_router.py`, `backend/agent/web_search.py`, `backend/agent/downloader.py`, `backend/agent/skills.py`, `backend/agent/cua.py`, `backend/agent/safety.py`):**
  - إضافة `resolve_reply_language(prompt, history)` لقفل لغة الرد 100% على لغة المستخدم في كل دورة مع دعم أوامر الاستمرار الصريحة مثل "كملي بالإنجليزي"، وحقن `[STRICT TURN LANGUAGE LOCK: {target_lang}]` في `build_system_prompt`, `generate`, و`generate_from_voice_clip`.
  - فرض ميزانية تفكير سريعة `FAST_THINK_BUDGET_SEC = 4.2` وسباق Groq المتوازي (`FAST_HEDGE_DELAY_SEC = 0.85`) وتخفيض مهل المحاولة الأولى إلى `2.2s–2.6s`.
  - إضافة `analyze_and_craft_search_query` لتحليل القصد وإزالة الحشو وصياغة استعلام بحث نظيف قبل التنفيذ في `web_search_and_fact_check` و`chrome_google_search`.
  - إضافة كتالوج `POPULAR_WINGET_APPS` (49 برنامجاً شهيراً بأسماء عربية وإنجليزية) وتثبيت صامت عبر `winget install --exact --silent`، واسم بديل `app.install` ومطابقة متعددة اللغات في `match_natural_goal` (مع الحفاظ على `173` مهارة)، وتخفيف قيود التأكيد غير الضرورية في `safety.py` للتنزيلات وتثبيت البرامج الموثوقة مع إبقاء حماية الإجراءات الخطرة.
- **ترقية الـ 100 كود بالكامل إلى سحابي أونلاين `cloud_online` (`backend/storage/db.py`, `backend/storage/cloud_sync.py`, `backend/main.py`):**
  - الإبقاء على نفس دفعة الـ 100 كود (`v2-1.4.18`: `7NLGEJBG`..`TLW6WF5B`) دون كسر أي تفعيل قائم، مع ترقية `LICENSE_ONLINE_CODES = 100` و`LICENSE_STANDARD_CODES = 0` وترقية صفوف `standard` السابقة تلقائياً إلى `cloud_online` في SQLite و`CloudSync` (مع الاحتفاظ بوضع الأدمن المؤقت المشفّر دون أي كود نصي).
  - تسريع `_prepare_chat_context` بالتوازي (`asyncio.gather`) وربط البحث التلقائي متعدد اللغات وتوجيه `app.install` و`POST /downloads/fetch`.
- **تطوير الواجهة واللوجو الرسمي والجزيرة الديناميكية غير المقصوصة (`frontend/src/**`, `frontend/electron/main.cjs`):**
  - إزالة عارض `VRM` البشري الأبيض بالكامل واستبداله بميدالية لوجو سوني الرسمي (`soony-icon.png`, `data-testid="soony-avatar-logo"`) داخل `SoonyAvatar3D.tsx` وإزالة حقول `soony.vrm` من `VoiceAudioSection.tsx`.
  - توسيع مسرح الـ Orb في `OrbHeroCard.tsx` لمنع تداخل الحلقات مع النص، وإصلاح `MiniOrbOverlay.tsx` + `electron/main.cjs` بـ `ResizeObserver` وأحجام نافذة ديناميكية غير مقصوصة (`380x68`، `420x140`، `420x188`)، وموازنة الشريط العلوي RTL في `App.tsx`، وتحديث بطاقة الترخيص في `LicenseSecuritySection.tsx` لـ `100 كود سحابي أونلاين · 0 محلي`.

### نتائج الاختبارات والبناء بعد التعديل النهائي:
- **Backend (`pytest -q`):** **138 passed** (`0` failures).
- **Frontend (`npm run typecheck` & `npm test`):** **0** أخطاء TypeScript، **9 files / 57 tests passed**.
- **Build (`scripts/build_all.ps1` + Electron NSIS):** `soony-backend.exe` (`25,734,415` bytes)، `Soony.exe` (`214,003,712` bytes)، و`Soony-Setup-1.4.19.exe` (`303,417,995` bytes).

> تم الاحتفاظ بجميع الإصدارات والملفات السابقة على المستودع دون حذف أو تعديل (`v1.4.5`..`v1.4.18`).
