## Soony v1.4.13 — ملخص التحديث

**العنوان:** feat(voice,ui): v1.4.13 genuine Cairo female & male voices with phonetic acting notes

### ما تم إضافته وتعديله:
- تصحيح وتنقية أصوات الإناث والذكور وإضافة توجيهات الأداء الصوتي القاهرية الأصيلة في `backend/audio/tts.py`:
  * فصل قوائم أصوات Gemini بدقة: `GEMINI_TTS_VOICES` للبنات (`Leda` افتراضي، `Achernar`، `Sulafat`، `Vindemiatrix`، `Despina`، `Laomedeia`، `Autonoe`، `Callirrhoe`، `Zephyr`، `Aoede` مع إزالة `Pulcherrima`) وتصدير `GEMINI_TTS_MALE_VOICES` للشباب (`Achird` افتراضي، `Puck`، `Zubenelgenubi`، `Enceladus`، `Umbriel`، `Fenrir`، `Charon`، `Orus`، `Pulcherrima` مع إزالة `Kore`/`Erinome`).
  * إصلاح `_resolve_tts_voice()` (بما فيها خطأ تطابق `"male" in "arabic-female"`) ليختار الوضع الذكوري `Achird` + `ar-EG-ShakirNeural` + `arabic-kareem` والوضع الأنثوي `Leda` + `ar-EG-SalmaNeural` + `arabic-female`، مع ضبط دفء `warmth=0.07` للصوت الرجالي لوضوح الترددات.
  * ترقية `_build_gemini_director_prompt()` بصيغة `# AUDIO PROFILE` / `# SCENE` / `# DIRECTOR'S NOTES` / `#### TRANSCRIPT` وتحديث `_build_live_tts_instruction()` بتوجيهات نطق قاهرية واضحة للبنت المصرية (~21 سنة) والشاب المصري (~23 سنة) (نطق الجيم المصرية، تخفيف القاف، وإسقاط تشكيل الفصحى المتكلف) مع حماية `_SPOKEN_INSTRUCTION_LEAK_RE` ضد `audio profile:`.
  * إثراء `_EDGE_EGYPTIAN_GLOSSARY` (لـ Edge/Piper فقط دون المساس بـ Gemini) بجسور فصحى -> عامية مصرية مثل `الآن` -> `دِلْوَقْتِي` و`حسناً` -> `تَمَام` و`لماذا` -> `لِيه` و`كيف حالك` -> `إِزَّيَّك` و`أهلاً بك` -> `أَهْلاً بِيْك` و`شكراً لك` -> `تِسْلَم`.
- تكييف موجه المحادثة ومزامنة إعدادات الصوت في `backend/router/llm_router.py` و`backend/config.py`:
  * إضافة `MALE_PERSONA_STYLES` وتحديث `build_system_prompt()` ليخاطب المستخدم بصيغة مذكر قاهرية طبيعية (`أنا جاهز`, `معاك يا صاحبي`) عند اختيار صوت شاب، ويحافظ على الصيغة الأنثوية القاهرية (`أنا جاهزة`, `معاك يا حبي`) لصوت البنت، ومنع حشو الفصحى في `[ACTIVE TURN LOCK]`.
  * إضافة `_sync_gendered_voices()` في `SettingsManager._load()` و`SettingsManager.update()` لعلاج أي أصوات غير متوافقة مع النوع ومزامنتها تلقائياً عند التبديل مع احترام التخصيص اليدوي من نفس النوع.
- تحديث API وواجهة الإعدادات ورقم الإصدار الموحد إلى `1.4.13` (`backend/main.py`, `frontend/src/components/settings/VoiceAudioSection.tsx`, `VERSION`, `frontend/package.json`, `scripts/build_all.ps1`):
  * دعم تبديل النوع والمزيج الافتراضي (`Leda` <-> `Achird`، `+6%/+2Hz` للأنثى مقابل `+2%/+0Hz` للذكر) في `PATCH /settings` و`/audio/test-voice` مع عبارات اختبار قاهرية مناسبة لكل نوع ومسميات واجهة دقيقة (`صوت بنت مصرية رقيقة وجميلة` و`صوت شاب مصري واضح ودافي`).
- توسيع الاختبارات والتحقق (`backend/tests/test_audio_state.py`, `backend/tests/test_router.py`, `backend/tests/test_skills_and_parity.py`, `frontend/tests/screens_and_ipc.test.tsx`):
  * **87 passed** (`pytest -q`), **0** أخطاء TypeScript (`npx tsc --noEmit`), **45/45** Vitest (`npm test`), `vite build` نظيف.
  * إعادة البناء والتحقق الحي (`Soony.exe` `214,003,712` B و`Soony-Setup-1.4.13.exe` `301,166,911` B): `VERIFY_EXIT=0`, `ERROR_LOGS=0`, `REMAINING_PROCESSES=0`.

### سجل الالتزامات منذ الإصدار السابق (v1.4.12):
- (initial / squashed changes)

### الملفات المضافة والمعدلة في هذا الإصدار:
- `M	VERSION`
- `M	backend/audio/tts.py`
- `M	backend/config.py`
- `M	backend/main.py`
- `M	backend/router/llm_router.py`
- `M	backend/tests/test_audio_state.py`
- `M	backend/tests/test_router.py`
- `M	backend/tests/test_skills_and_parity.py`
- `M	frontend/package.json`
- `M	frontend/src/components/settings/VoiceAudioSection.tsx`
- `M	frontend/tests/screens_and_ipc.test.tsx`
- `M	releases/versions.json`
- `M	scripts/build_all.ps1`

> تم الاحتفاظ بجميع الإصدارات والملفات السابقة على المستودع دون حذف أو تعديل.
