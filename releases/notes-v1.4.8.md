## Soony v1.4.8 — ملخص التحديث

**العنوان:** feat(soony): v1.4.8 security, reliability, UX, portable paths & release hardening

### ما تم إضافته وتعديله:
تحديث شامل لـ Soony v1.4.8 يغطي جميع بنود المراجعة الأمنية والمعمارية وتجربة المستخدم (50 تحسيناً وإصلاحاً):

1. الأمن والمصادقة وحماية Electron:
- فرض رمز مصادقة محلي (X-Soony-Token / Bearer / ?token=) على كافة مسارات HTTP وWebSocket (/ws يغلق بـ 4401/4403) مع إبقاء /health عاماً بدون أي مفاتيح أو أسرار.
- تقييد CORS على النطاقات المحلية فقط (127.0.0.1 / localhost / file:// / app://-) وحظر المصادر الخارجية بـ HTTP 403 بدون wildcard.
- حماية تفعيل الوضع التلقائي الكامل (full_autonomous) في PATCH /settings برأس تأكيد صريح X-Soony-Confirm: user-ui (HTTP 403 بدونه)، وتعزيز بوابة الأمان ضد أوامر PowerShell الخطرة.
- تطبيق حد حجم 24MB للطلبات و15MB للمرفقات (HTTP 413)، وتعقيم مخططات Mermaid SVG عبر DOMPurify وقائمة وسوم مسموحة + DOMParser وإزالة dangerouslySetInnerHTML نهائياً.
- تشديد نوافذ Electron الخمس (sandbox: true، contextIsolation: true، nodeIntegration: false، webSecurity: true، ترويسة CSP، ومنع التنقل/الفتح الخارجي غير الآمن).

2. الاستقرار والموثوقية والبث المباشر والنسخ الاحتياطي:
- تفعيل البث المباشر للردود POST /chat/stream (SSE) والإلغاء الفوري POST /chat/cancel مع زر إيقاف الرد واستعادة المسودة والمرفق عند الخطأ.
- تحسين WebSocket بآلية exponential backoff ومراعاة إخفاء النافذة، وتسلسل حفظ الإعدادات ومنع النقر المزدوج عبر حالات الانتظار والتعطيل.
- تسجيل مستمر دوّار في soony.log (5×5MB) مع GET /logs/export، وتصدير واستعادة نسخة احتياطية كاملة (GET /backup/export وPOST /backup/import) مع التحقق عبر PRAGMA integrity_check.
- إضافة سقف ميزانية يومي لمحرك التعلم الذاتي (budget_cap و429 rate_limit) ومسارات /learning/pause و/learning/resume.

3. تجربة المستخدم والتفكيك والتعريب:
- حالة اتصال حقيقية (متصل / جاري الاتصال / غير متصل) مع شريط إعادة الاتصال ومؤشر آخر تحديث، ومؤقت تركيز عالمي مستمر عبر التبويبات.
- نوافذ تأكيد صريحة للحذف والمهارات الخطرة واستعادة النسخة الاحتياطية، ونافذة اختصارات لوحة المفاتيح (? وAlt+1..8 وCtrl+K وEsc).
- تفكيك HomeView وWorkspaceView وSettingsView لمكونات أصغر مع React.lazy وSuspense وmanualChunks، وتوحيد التعريب RTL، وتحديث دليل التصميم (Obsidian + Warm Tangerine).

4. المسارات المحمولة وبناء الإصدار وCI:
- إزالة المسارات الثابتة D:\Soony باستخدام دوال config.py الديناميكية، ودعم المنفذ الديناميكي وملف .runtime.json، وحارس electron/beforePack.cjs، وسكربت scripts/build_all.ps1.
- إضافة ملف VERSION (1.4.8)، ورخصة MIT (LICENSE)، ومسار GitHub Actions CI لنظامي Windows وLinux، وتوحيد scripts/release.py التراكمي الآمن (هيكل soony-v1.4.8/ بدون تسطيح، UTF-8 بدون BOM، وحماية الأسرار في .gitignore).

5. الاختبارات والتحقق الشامل:
- تحديث conftest.py للتحقق عبر X-Soony-Token وإضافة test_security_audit.py وsecurity_and_ux.test.tsx واجتياز جميع الاختبارات الخلفية والأمامية والتحقق الحي للتطبيق المجمّع.

### سجل الالتزامات منذ الإصدار السابق (v1.4.7):
- (initial / squashed changes)

### الملفات المضافة والمعدلة في هذا الإصدار:
- `M	.agents/rules/soony-verification.md`
- `A	.github/workflows/ci.yml`
- `M	.gitignore`
- `A	LICENSE`
- `M	README.md`
- `A	VERSION`
- `M	backend/agent/chrome_cdp.py`
- `M	backend/agent/creative.py`
- `M	backend/agent/cua.py`
- `M	backend/agent/deep_research.py`
- `M	backend/agent/safety.py`
- `M	backend/agent/self_trainer.py`
- `M	backend/agent/skills.py`
- `M	backend/audio/devices.py`
- `M	backend/audio/manager.py`
- `M	backend/audio/tts.py`
- `M	backend/audio/vad.py`
- `M	backend/config.py`
- `M	backend/logging_hub.py`
- `M	backend/main.py`
- `M	backend/router/llm_router.py`
- `M	backend/run_server.py`
- `M	backend/soony-backend.spec`
- `M	backend/tests/conftest.py`
- `A	backend/tests/test_security_audit.py`
- `M	backend/tests/test_skills_and_parity.py`
- `M	backend/vision/capture.py`
- `M	backend/vision/privacy.py`
- `M	backend/workspace/accounts_hub.py`
- `M	frontend/design-system/soony/MASTER.md`
- `A	frontend/electron/beforePack.cjs`
- `M	frontend/electron/main.cjs`
- `M	frontend/electron/preload.cjs`
- `M	frontend/index.html`
- `M	frontend/package-lock.json`
- `M	frontend/package.json`
- `M	frontend/src/App.tsx`
- `M	frontend/src/components/ChatView.tsx`
- `M	frontend/src/components/CommandPalette.tsx`
- `M	frontend/src/components/HomeView.tsx`
- `M	frontend/src/components/LicenseGateOverlay.tsx`
- `M	frontend/src/components/LogsHealthView.tsx`
- `M	frontend/src/components/MemoryMapView.tsx`
- `M	frontend/src/components/SettingsView.tsx`
- `A	frontend/src/components/ShortcutHelpModal.tsx`
- `M	frontend/src/components/Sidebar.tsx`
- `M	frontend/src/components/SkillsView.tsx`
- `M	frontend/src/components/SoonyCharacterGuide.tsx`
- `M	frontend/src/components/WorkspaceView.tsx`
- `A	frontend/src/components/home/OrbHeroCard.tsx`
- `A	frontend/src/components/home/QuickActionCard.tsx`
- `A	frontend/src/components/home/StatusMetricsGrid.tsx`
- `A	frontend/src/components/home/homeHelpers.ts`
- `A	frontend/src/components/settings/AppearancePersonaSection.tsx`
- `A	frontend/src/components/settings/HotkeysPrivacySection.tsx`
- `A	frontend/src/components/settings/LicenseSecuritySection.tsx`
- `A	frontend/src/components/settings/ModelsKeysSection.tsx`
- `A	frontend/src/components/settings/SystemStorageSection.tsx`
- `A	frontend/src/components/settings/VoiceAudioSection.tsx`
- `A	frontend/src/components/settings/settingsHelpers.ts`

> تم الاحتفاظ بجميع الإصدارات والملفات السابقة على المستودع دون حذف أو تعديل.
