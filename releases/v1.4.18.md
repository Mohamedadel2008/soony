## Soony v1.4.18 — نظام الـ 100 كود الجديد، إلغاء الأكواد القديمة نهائياً، ووضع الأدمن المؤقت بالمسح الفوري وخمول الساعة

### ما تم إضافته (Added):
- **نظام التفعيل الجديد بـ 100 كود فقط (`v2-1.4.18`) وإلغاء جميع الـ 150 كود القديمة نهائياً:**
  - توليد 100 كود حتمي جديد من 8 رموز (`_LICENSE_SALT`, `LICENSE_COHORT_VERSION = "v2-1.4.18"`, `LICENSE_STANDARD_CODES = 50` [1..50 `standard`] + `LICENSE_ONLINE_CODES = 50` [51..100 `cloud_online`]) عبر `_generate_cohort_codes` و`is_valid_cohort_license_code` في `backend/storage/db.py`.
  - إضافة هجرة تلقائية شاملة في `ensure_license_codes_seeded(100)` لحذف كل صفوف `license_codes` القديمة، مسح أي تفعيل قديم (`license_activated_code` / `license_bound_ip` / `license_device_fingerprint` / `license_activated_version`) ليطلب التطبيق التفعيل من جديد، تنظيف `sync_outbox` المعلقة للأكواد الملغاة، ووضع علم `license_cloud_purge_pending = 'true'`.
  - تحصين `apply_remote_snapshot` (`db.py`), `CloudSyncManager` (`_sync_supabase` / `_sync_postgres_sync`), `remote_license_binding_lookup` و`remote_license_binding_push` (`cloud_sync.py`)، وترحيل `soony_central_schema.sql` (`soony_schema_meta` + أعمدة `tier`, `code_hash`, `cohort_version`) لحذف الأكواد القديمة سحابياً ومنع إعادة إحيائها نهائياً.
- **وضع الأدمن المؤقت المشفّر (`ADMIN_IDLE_TIMEOUT_SEC = 3600`) بدون أي كود نصي في الكود أو DB أو UI:**
  - التحقق الزمني الثابت via `hmac.compare_digest` وبصمة SHA-256 مملحة (`_ADMIN_CODE_SALT`, `_ADMIN_CODE_DIGEST`) في `is_admin_license_code` مع الحفاظ التام على حالة الأحرف والرموز.
  - إضافة `enforce_admin_idle_expiry`, `is_admin_session_active`, `touch_admin_order_activity`, و`clear_admin_session` في `backend/storage/db.py`: يفتح وضع الأدمن من أي IP وحتى على النسخ المقفولة `app_locked=True` بدون ربط IP وبدون حفظ أي سر نصي في DB أو ملفات التصدير أو الشات/LLM، ويعود فوراً لحالة التفعيل أو القفل الأصلي بعد المسح.
- **نقاط المسح الفوري والإدخال من أي مكان في الواجهة وAPI (`backend/main.py`, `backend/audio/manager.py`, `backend/agent/skills.py`, `frontend/src/**`):**
  - إضافة `POST /license/admin/clear` و`DELETE /license/admin` عبر `_clear_admin_session_and_broadcast` مع بث WebSocket فوري `license_updated`.
  - إضافة `_maybe_handle_inline_admin_command` في `POST /chat`, `POST /chat/stream`, و`POST /agent/run` قبل `_raise_if_app_locked()` و`db.create_session` لتفعيل أو مسح وضع الأدمن محلياً (`provider="soony-system"`, `model_used="admin-session"`, `license_updated=True`) بدون تخزين أو إرسال للـ LLM، مع تنظيف رسالة الإدخال المؤقتة فوراً في `useSoonyStore.ts`.
  - إضافة `_record_user_order_activity()` في مسارات الأوامر الفعلية فقط (16 مسار أوامر + `_process_voice_turn_async` في `backend/audio/manager.py`) دون فحوصات الحالة (`/health`, `/license/status`, `/logs`)، ومهمة الخمول الخلفية `_admin_idle_reaper()` داخل `lifespan` كل 20 ثانية.
  - إضافة `prepareLicenseCodeInput` في `LicenseGateOverlay.tsx` و`LicenseSecuritySection.tsx` للحفاظ على الأحرف المختلطة والرموز دون تدميرها، وبطاقة حالة الأدمن وزر **`مسح كود الأدمن الآن`** (`data-testid="clear-admin-code-btn"`), وشارة الرأس السريعة + نافذة الاختصار **`Ctrl+Shift+L`** (`data-testid="quick-license-modal"`, `data-testid="quick-clear-admin-btn"`) وتحديث `licenseTick` الفوري في `App.tsx` و`useSoonyStore.ts`.

### ما تم تعديله وإصلاحه (Modified & Fixed):
- تحديث `_export_license_codes_to_file` في `backend/main.py` للتصدير إلى `license_codes_100.txt` وحذف `license_codes_50.txt` و`license_codes_150.txt` تلقائياً مع استبعاد وضع الأدمن، وإصلاح `POST /license/activate` بإزالة `.upper()` المبكر وتخطي السحابة لكود الأدمن، وتحديث مهارة `license.status` في `backend/agent/skills.py`.
- تحديث وكتابة اختبارات `backend/tests/test_skills_and_parity.py` (`test_v1418_license_100_cohort_migration_and_admin_session`) و`frontend/tests/button_audit_and_license.test.tsx` و`frontend/tests/parity_features.test.tsx` لتغطية الهجرة من 150 إلى 100 كود، فتح النسخة المقفولة، عدم ربط IP، المسح اليدوي وعبر الشات، وانتهاء ساعة الخمول (`3600s`) وتجديدها بالأوامر فقط.
- ترقية رقم الإصدار إلى `1.4.18` في `VERSION`, `backend/config.py`, `frontend/package.json`, `scripts/build_all.ps1` وتحديث `README.md`.
- **نتائج الاختبارات والبناء بعد التعديل النهائي:**
  - Backend (`pytest -q`): **135 passed** (`0` failures).
  - Frontend (`npm run typecheck` & `npm test`): **0** أخطاء TypeScript، **9 files / 56 tests passed**.
  - Build (`scripts/build_all.ps1`): `soony-backend.exe` (`25,705,624` bytes), `Soony.exe` (`214,003,712` bytes), و`Soony-Setup-1.4.18.exe` (`303,549,898` bytes).

### الملفات المضافة والمعدلة:
- `VERSION`, `README.md`, `scripts/build_all.ps1`, `releases/v1.4.18.md`, `releases/notes-v1.4.18.md`, `releases/versions.json`
- `backend/config.py`, `backend/main.py`, `backend/audio/manager.py`, `backend/agent/skills.py`, `backend/storage/db.py`, `backend/storage/cloud_sync.py`, `backend/storage/soony_central_schema.sql`
- `backend/tests/test_skills_and_parity.py`
- `frontend/package.json`, `frontend/src/types.ts`, `frontend/src/store/useSoonyStore.ts`, `frontend/src/components/LicenseGateOverlay.tsx`, `frontend/src/components/settings/LicenseSecuritySection.tsx`, `frontend/src/App.tsx`, `frontend/tests/button_audit_and_license.test.tsx`, `frontend/tests/parity_features.test.tsx`

> تم الاحتفاظ بجميع الإصدارات والملفات السابقة على المستودع دون حذف أو تعديل (`v1.4.5`..`v1.4.17`).
