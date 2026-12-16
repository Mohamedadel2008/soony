## Soony v1.4.16 — تأليف أبحاث طويلة حتى 300+ صفحة، واستكمال الأبحاث والملفات السابقة بدون تكرار

### ما تم إضافته (Added):
- **محرك تأليف الأبحاث الطويلة حتى 300 صفحة (`MAX_RESEARCH_PAGES = 300`) بدون تكرار:**
  - رفع حدود استيعاب وتخطيط الصفحات في `backend/agent/deep_research.py` و `backend/agent/reasoning.py` من `100` إلى `300` صفحة (`\d{1,4}` و `min(300, ...)` مع دعم الأرقام العربية الهندية).
  - توسيع أبعاد المخطط الهيكلي `_outline_dimensions()` تدريجياً: `56-80p -> (12, 4)`، `81-120p -> (16, 4)`، `121-200p -> (20, 5)`، `201-300p -> (24, 5)`، مع زيادة `max_expand_rounds` ديناميكياً حتى `14` جولة و`14` عدسة تحليلية غير مكررة.
  - تسريع تصدير المستندات الضخمة في `backend/workspace/outputs_gen.py` عبر تخزين عرض الكلمات المؤقت لتشكيل العربية (`_wrap_logical_lines`) وتحسين `_write_styled_docx` و `count_docx_estimated_pages` و `estimate_document_pages`.
- **القراءة الكاملة والاستكمال المتواصل للأبحاث والملفات (`.docx`, `.pdf`, `.md`, `.txt`):**
  - إضافة `read_document_full_text(path, max_chars=250000)` لقراءة النصوص والعناوين وأرقام الفصول وتقدير الصفحات كاملة بدون بتر تعسفي عند 120 صفحة أو 18 ألف حرف (مع تطبيع `NFKC` لنصوص PDF العربية).
  - إضافة `append_or_extend_document(target_path, new_title, new_markdown, insert_before_conclusion=True)` لإدراج الفصول والأقسام الجديدة قبل الخاتمة والمراجع في `.md`, `.docx`, `.pdf`, `.txt` مع الحفاظ التام على المحتوى الأصلي.
  - إضافة نقاط الحفظ المستمرة `<stem>.research.json` (`_checkpoint_path_for`, `_load_research_checkpoint`, `_save_research_checkpoint`) ودالة البحث عن آخر ملف قابل للاستكمال `find_latest_continuable_document()` عبر `outputs/` و `db.list_media_artifacts()`.
  - دعم `continue_from` و `extend_pages` داخل `run_deep_research()` و `continue_existing_document()` و `write_word_document(..., append_mode=True, existing_path=...)` في `backend/agent/creative.py`.
- **مهارة `document.continue` (إجمالي المهارات `173`) وتخطيط الاستكمال الذكي:**
  - إضافة المهارة `document.continue` في `backend/agent/skills.py` و `backend/agent/github_skills.py` مع مطابقة طبيعية للأوامر العربية والإنجليزية (`«كملي على اخر بحث»`, `«كمل على ملف»`, `«زودي صفحات على البحث»`, `«continue research»`, `«extend file»`)، ورفع حدود `github_pack.markitdown_convert` إلى `300` صفحة PDF.
  - دعم حقول `is_continuation` و `extend_pages` و `target_file_hint` في `decompose_detailed_goal()` (`reasoning.py`)، و `_build_continuation_plan_steps()` + `_find_latest_continuable_document()` في `backend/agent/cua.py` مع منع استبدال ملفات Word/PDF المُصدّرة حديثاً من `deep_research`.
- **مسارات API وواجهة الاستكمال بنقرة واحدة (`GET /outputs/documents`, `POST /outputs/continue`):**
  - إضافة المسارين المحميين بالتوكن `GET /outputs/documents` (سرد ملفات `.docx`/`.pdf`/`.md`/`.txt` مع `name`, `path`, `ext`, `size_kb`, `estimated_pages`, `mtime`) و `POST /outputs/continue` (بدء استكمال `+1..250` صفحة مع توجيه مخصص والتحقق من قفل التطبيق) في `backend/main.py`.
  - إضافة نافذة `ContinueDocumentModal.tsx` (`+25` / `+50` / `+100` / مخصص) وقسم **"أبحاث وملفات محفوظة (للاستكمال والتوسيع بدون تكرار)"** + منشئ الأبحاث الطويلة `60–300+ صفحة` في `OutputsRoutinesPanel.tsx` و `WorkspaceOverviewPanel.tsx` و `HomeView.tsx` و `QuickActionCard.tsx`.

### ما تم تعديله وإصلاحه (Modified & Fixed):
- **وعي الراوتر والصوت بالتأليف الطويل والاستكمال (`backend/router/llm_router.py`, `backend/audio/manager.py`):**
  - تحديث `build_system_prompt` و `generate_from_voice_clip` لتوضيح قدرة سوني على تأليف تقارير 50–300+ صفحة واستكمال/توسيع الملفات والأبحاث السابقة مع إطلاق وسم `<<EXEC_GOAL>>` فوراً دون رفض أو محاضرات.
  - تحديث `should_trigger_voice_agent` و `dispatch_direct_intent` (`_CONTINUATION_CMD_RE`, `_LONG_RESEARCH_CMD_RE`) لتمرير أوامر التأليف الطويل والاستكمال مباشرة إلى وكيل سوني `soony-agent` وبث `workspace_updated`.
- **حماية Word COM عند المستندات الضخمة (`backend/agent/creative.py`):**
  - قصر الكتابة التفاعلية عبر Word COM على المستندات المدمجة (`<= 12000` حرف و `<= 25` قسماً) واستخدام `python-docx` السريع للمستندات 50–300 صفحة لمنع أي تجمد.
- **نتائج الاختبارات بعد التعديل النهائي:**
  - Backend (`pytest -q`): **129 passed** (`0` failures).
  - Frontend (`npx tsc --noEmit` & `vitest run`): **0 TS errors**, **8 files / 53 tests passed**.

### الملفات المضافة والمعدلة:
- `VERSION`, `README.md`, `scripts/build_all.ps1`, `backend/config.py`, `frontend/package.json`
- `backend/agent/deep_research.py`, `backend/workspace/outputs_gen.py`, `backend/agent/reasoning.py`, `backend/agent/creative.py`, `backend/agent/cua.py`, `backend/agent/skills.py`, `backend/agent/github_skills.py`, `backend/audio/manager.py`, `backend/router/llm_router.py`, `backend/main.py`
- `backend/tests/test_skills_and_parity.py`, `backend/tests/test_phase3_agent.py`, `backend/tests/test_router.py`, `backend/tests/test_audio_state.py`
- `frontend/src/types.ts`, `frontend/src/components/HomeView.tsx`, `frontend/src/components/WorkspaceView.tsx`, `frontend/src/components/home/QuickActionCard.tsx`, `frontend/src/components/workspace/OutputsRoutinesPanel.tsx`, `frontend/src/components/workspace/WorkspaceOverviewPanel.tsx`, `frontend/src/components/workspace/ContinueDocumentModal.tsx`, `frontend/tests/document_continuation.test.tsx`

> تم الاحتفاظ بجميع الإصدارات والملفات السابقة على المستودع دون حذف أو تعديل (`v1.4.5`..`v1.4.15`).
