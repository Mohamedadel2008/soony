## Soony v1.4.6 — ملخص التحديث

**العنوان:** feat(release): non-destructive cumulative GitHub releases with detailed changelog (v1.4.6)

### ما تم إضافته وتعديله:
- منع حذف أو استبدال أي إصدار أو وسم أو ملفات مرفوعة سابقاً على GitHub (بدون --force وبأرقام إصدار متسلسلة تلقائياً).
- توليد وصف تفصيلي لكل تغيير في كل Commit وكل Release (eleases/notes-v1.4.6.md) يوضح ما أُضيف وما عُدّل والملفات المتأثرة.
- توثيق قواعد الإطلاق التراكمي وسجل التغييرات في .agents/rules/soony-verification.md وسكربتي scripts/sync_github_release.ps1 وscripts/github_release_helper.py مع استبعاد .swarm-worktrees/.
- حفظ كامل التعديلات السابقة سليمة: عزل تعليمات AI عن النطق (	ts.py)، صور وفيديو الشات وعرضهما (skills.py، creative.py، cua.py، ChatView.tsx)، محاكاة Fitts (human_input.py)، المزامنة السحابية (db.py، cloud_sync.py)، والتعلم الذاتي اليومي >=60د من GitHub (self_trainer.py).

### سجل الالتزامات منذ الإصدار السابق (v1.4.5):
- c581549 feat(release): non-destructive cumulative GitHub releases with detailed changelog (v1.4.6)

### الملفات المضافة والمعدلة في هذا الإصدار:
- `M	.gitignore`
- `D	.swarm-worktrees/ses_db4cf2fb1ffe8NAILczpbrR4RW/1.1`
- `M	releases/versions.json`
- `M	scripts/sync_github_release.ps1`

> تم الاحتفاظ بجميع الإصدارات والملفات السابقة على المستودع دون حذف أو تعديل.
