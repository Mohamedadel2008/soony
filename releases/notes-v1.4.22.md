## Soony v1.4.21 — حارس موارد تكيفي بدون أي لاج، واجهة Electron سلسة، وموجّه صوتي مستقر

### ما تم إضافته وإصلاحه (Added & Fixed):
- **حارس موارد تكيفي ذكي بدون لاج (`backend/resource_governor.py`, `backend/main.py`, `backend/logging_hub.py`):**
  - ترقية `ResourceGovernor` للتبديل اللحظي (`<0.2ms`) على نفس مقبض Windows Job Object بين `active_burst` (سرعة كاملة أثناء الإقلاع والتفاعل الفعلي) و`idle_1pct` (قفل `≤ 1%` CPU تلقائياً عند الخمول)، عبر `start_adaptive_governor(startup_burst_sec=12.0)`, `enter_active_burst`, و`engage_idle_cpu_cap` مع الحفاظ الكامل على توافق `apply_os_cpu_hard_cap`.
  - إزالة تقييد عمليات Electron/GPU بقفل `1%` CPU تماماً من `lifespan` ومن `POST /telemetry/electron` حتى تبقى واجهة Chromium سلسة بالكامل.
  - تفعيل `enter_active_burst(10.0)` في `_SoonySecurityMiddleware` لطلبات التفاعل الحقيقية (مع استثناء `/health` و`/telemetry/*`) و`enter_active_burst(15.0)` عبر `voice_mgr._on_user_activity` عند النداء أو الكلام الصوتي، ثم إعادة تفعيل قفل `1%` في `_resource_guard_loop` كل 10 ثوانٍ بعد انتهاء فترة النشاط.
  - رفع عتبات الذاكرة لتجنب الـ page-fault thrashing (`SOFT_RAM_TRIM_MB = 680.0`, `HARD_RAM_EVICT_MB = 820.0`, وفاصل أدنى `120s` لـ `EmptyWorkingSet` عبر `_last_ws_trim_ts`)، ومنع استدعاء `EmptyWorkingSet` أثناء الـ `soft` trim وقصره على `hard_triggered` أو `force_trim`.
  - تخطي إعادة فهرسة البرامج في `_background_app_catalog_warmup` عند الإقلاع إذا كانت قاعدة البيانات تحتوي بالفعل على `>= 30` تطبيقاً مفهرساً، وإضافة `governor_mode` في `/health`.
- **سلاسة واجهة Electron وReact (`frontend/electron/main.cjs`, `frontend/src/components/SoonyAvatar3D.tsx`, `frontend/src/components/home/OrbHeroCard.tsx`, `frontend/src/store/useSoonyStore.ts`, `frontend/src/components/LogsHealthView.tsx`):**
  - إزالة `--enable-low-end-device-mode` وضبط أعلام Chromium المتوازنة (`--max-old-space-size=256`, `renderer-process-limit=2`, `num-raster-threads=2`, `disk-cache-size=20971520`, `media-cache-size=8388608`) مع الإبقاء على `backgroundThrottling: true` و`proxy-bypass-list`.
  - الاكتفاء بإرسال `electron_rss_mb` فقط في `telemetryTimer` وتقييد `session.clearCache()` بعتبة `totalMb >= 740 || trim_memory === true` مع فاصل `120s`.
  - إزالة `filter: blur(...)` الديناميكي من `SoonyAvatar3D` لصالح هالة `radial-gradient` بدون بلور، وتقنين حركة الماوس (`>= 2px` + `requestAnimationFrame`)، وتغليف `SoonyAvatar3D` و`OrbHeroCard` بـ `React.memo` وتقييد انتقالات `SPECTRUM_BARS` بحالة النشاط.
  - تصفية `mic_level < 0.04` أثناء `standby` وتجنّب إعادة بناء كائن `health` في `useSoonyStore` عند عدم تغيّر القيم، وتحديث شارة حارس الموارد إلى `≤ 1% CPU خمول · سلس عند الاستخدام · < 1 GB RAM`.
- **استقرار موجّه Gemini الصوتي وأوامر المايك المحلية (`backend/router/llm_router.py`, `backend/audio/manager.py`):**
  - تقسيم فترات التبريد (`_record_model_cooldown`) بحيث يأخذ الـ timeout العابر `TRANSIENT_TIMEOUT_COOLDOWN_SEC = 18.0s` بدل `300s`، مع `RATE_LIMIT_COOLDOWN_SEC = 60.0s` و`DAILY_QUOTA_COOLDOWN_SEC = 1800.0s`.
  - إضافة `_recover_transient_timeout_candidates` لإعادة المحاولة السريعة على أسرع نماذج Gemini بدل الهبوط لـ Ollama عند استنفاد النماذج بسبب timeout عابر فقط، وتحديث مهلات `generate_from_voice_clip` (`3.6s` / `2.4s` / `4.8s`)، وتقييد `_call_ollama` بـ `num_thread: 2` و`timeout=12.0s`.
  - إضافة `match_mic_control_command` لمعالجة أوامر فتح/كتم المايك بالعربية والإنجليزية (`"افتحي المايك"`, `"اقفلي المايك"`, `"unmute mic"`, `"mute mic"`) محلياً في `<2ms` داخل `dispatch_direct_intent` دون إطلاق وكيل الشاشة.

### نتائج الاختبارات والبناء بعد التعديل النهائي:
- **Backend (`pytest -q`):** **146 passed** (`0` failures)، بما في ذلك اختبارات التبديل التكيفي (`active_burst` <-> `idle_1pct`)، ومنع `EmptyWorkingSet` في الـ soft trim، وعدم ربط `electron_pids` بالـ Job Object، والتبريد العابر (`18s`) مع استعادة Gemini، وأوامر المايك المحلية.
- **Frontend (`npm run typecheck` & `npm test`):** **0** أخطاء TypeScript، **9 files / 57 tests passed**.
- **Build (`scripts/build_all.ps1` + Electron NSIS):** `soony-backend.exe` (`25,754,410` bytes)، `Soony.exe` (`214,003,712` bytes)، و`Soony-Setup-1.4.21.exe` (`303,440,945` bytes).

> تم الاحتفاظ بجميع الإصدارات والملفات السابقة على المستودع دون حذف أو تعديل (`v1.4.5`..`v1.4.20`).
