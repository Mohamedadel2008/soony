## Soony v1.4.6 — ملخص التحديث

**العنوان:** feat(release): non-destructive cumulative GitHub releases with detailed changelog (v1.4.6)

### ما تم إضافته وتعديله:
- منع استبدال أو حذف أي إصدار أو وسم سابق على GitHub (إزالة --force والتحقق المسبق من عدم تكرار الوسم).
- توليد ملاحظات إصدار تفصيلية (eleases/notes-v1.4.6.md) توضح ما تم إضافته وتعديله والملفات المتأثرة وسجل الالتزامات تلقائياً في كل رفع.
- توثيق قواعد الإطلاق التراكمي وسجل التغييرات داخل .agents/rules/soony-verification.md وسكربتي scripts/sync_github_release.ps1 وscripts/github_release_helper.py.
- شمل الإصدار السابق كامل ترقيات v1.4: عزل تعليمات AI عن النطق (	ts.py، 4| cache)، تفعيل توليد الصور والفيديو العربي ومتعدد الجمل وعرضهما داخل الشات (skills.py، creative.py، cua.py، /media/file، ChatView.tsx)، محاكاة Fitts البشرية للماوس والكتابة (human_input.py، ui_auto.py)، قاعدة البيانات الموحدة الأونلاين (db.py، cloud_sync.py، soony_central_schema.sql)، والتعلم الذاتي اليومي >=60 دقيقة من GitHub (self_trainer.py، github_skills.py، scheduler.py).

### سجل الالتزامات منذ الإصدار السابق (v1.4.5):


### الملفات المضافة والمعدلة في هذا الإصدار:
- `M	.agents/rules/soony-verification.md`
- `A	.swarm-worktrees/ses_db4cf2fb1ffe8NAILczpbrR4RW/1.1`
- `M	releases/versions.json`
- `M	scripts/github_release_helper.py`
- `M	scripts/sync_github_release.ps1`

> تم الاحتفاظ بجميع الإصدارات والملفات السابقة على المستودع دون حذف أو تعديل.
