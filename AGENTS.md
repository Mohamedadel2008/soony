---
description: قواعد الشغل على سوني — اسأل قبل ما تبدأ، استأذن قبل أي أمر مدمّر، اكتب من دوكيومنتيشن النسخ اللي في المشروع، اتبع التصميم الموجود، وقول إيه اللي اتغير وإزاي أتأكد.
---

# AGENTS.md — قواعد الشغل على سوني

سوني مساعد ذكي على سطح مكتب ويندوز، عربي مصري أولاً: واجهة **Electron + React** فوق باك إند **Python / FastAPI** بيشتغل كـ sidecar محلي.

الملف ده بيتقرا في كل دور. اقراه كله قبل أول سطر كود.

## خمس قواعد مفيش استثناء

**١. اسأل قبل ما تبدأ، وماتنفذش غير لما أقول "يلا".**
قبل أي كود لازم يبقى عندك أربع حاجات: إيه الموجود دلوقتي، إيه المطلوب بالظبط، إيه الممنوع، وشكل الناتج اللي أنا مستنيه. لو واحدة منهم ناقصة اسأل أسئلة محددة (٣ أسئلة كتير) واستنى الرد. ممنوع تبدأ تنفيذ على تخمين، وممنوع تعدل ملفات قبل ما أقول "ابدأ".

**٢. أي أمر مدمّر أو صعب الرجوع فيه: اكتبه الأول واستنى موافقتي.**
اكتب الأمر بصيغته النهائية في الشات، وقول هو بيعمل إيه، واستنى. ده يشمل على الأقل: `git push` و`git reset --hard` و`git checkout --`، حذف أو نقل أي ملف، إعادة توليد أو تدوير أكواد التفعيل أو كود الأدمن، مسح أو استبدال أي حاجة جوه `data/`، تغيير الاعتماديات، وأي `powershell` أو سكربت بيلمس ملفات. ممنوع تشغل حاجة منهم "عشان تجرب".

**٣. اكتب من الدوكيومنتيشن الحقيقية للنسخ اللي في المشروع، وماتخترعش API.**
قبل ما تستخدم دالة أو باراميتر، افتح الملف اللي فيه أو الدوكس الرسمية للنسخة المكتوبة في `backend/pyproject.toml` و`frontend/package.json`. لو مش متأكد من اسم أو سلوك: قول **"مش متأكد"** واسأل، أو اقرا المصدر. التخمين الواثق غلط أغلى من "مش عارف".

**٤. أي واجهة جديدة تمشي على الموجود، مش على مزاجك.**
الألوان والمسافات والأشكال كلها من متغيرات CSS في `frontend/src/index.css` ومن `DESIGN.md`. استخدم الكمبوننتس الموجودة: `.glass-card`، `.glass-subtle`، `.chip-neutral`، `.pill-accent`، `.btn-accent`، `.surface-modal`، `.field-modern`، `.soony-range`. ممنوع hex جديد برة الثيم، وممنوع مكتبة UI جديدة، وممنوع تغيير اسم كلاس موجود عشان "يبقى أنضف".

**٥. بعد كل تعديل، قول إيه اللي اتغير وإزاي أتأكد بنفسي.**
كل رد فيه تعديل لازم ينتهي بحاجتين: (أ) لستة الملفات اللي اتغيرت، سطر واحد لكل ملف بيقول إيه اللي اتغير فيه؛ (ب) خطوات أعملها بنفسي: أمر أشغله، شاشة أفتحها، وإيه اللي المفروض أشوفه. من غير الجزء ده التعديل مش خلص.

## المشروع

| الطبقة | التقنية | النسخة (من ملف المشروع) |
| --- | --- | --- |
| الواجهة | Electron | `40.10.2` (`frontend/package.json`) |
| الواجهة | React / TypeScript | `18.3.1` / `5.6.3` |
| الواجهة | Vite / Tailwind / Vitest | `5.4.11` / `3.4.15` / `2.1.9` |
| الباك إند | Python | `>=3.11,<3.13` (`backend/pyproject.toml`) — الـ CI بيستخدم `3.12` |
| الباك إند | FastAPI / uvicorn / pydantic | `>=0.115` / `>=0.32` / `>=2.9` |
| الباك إند | إدارة البيئة | `uv` (`backend/uv.lock`) |
| التغليف | PyInstaller / electron-builder | `6.22.3` / `26.18.0` |
| التخزين | SQLite (stdlib) | ٢٦ جدول في `backend/storage/db.py` |
| الإصدار الحالي | من ملف `VERSION` | `1.4.21` |

الحجم: ٦٣ موديول بايثون (حوالي ٦٠ ألف سطر) + ٤٠ كمبوننت React (حوالي ١٨ ألف سطر) + ١٢٧ مسار FastAPI + ١٧٣ skill.

## تشغيل محلي

```powershell
# الباك إند
cd backend
uv sync
uv run python run_server.py          # 127.0.0.1:8765، ولو مشغول ياخد بورت فاضي تلقائي

# الواجهة (Vite على 5179 + Electron)
cd frontend
npm ci
npm run dev
```

الباك إند بيكتب `<data_dir>/.runtime.json` فيه `port` و`token` و`pid`. كل طلب غير `/health` محتاج الهيدر `X-Soony-Token`. بيانات التشغيل بتتحل بالترتيب: `SOONY_DATA_DIR` → `<exe_dir>/data` (نسخة محمولة) → `<repo>/data` (شغل من الريبو) → `%LOCALAPPDATA%\Soony\data`.

## الاختبارات

```powershell
cd backend
uv run pytest tests -v --tb=short --disable-warnings

cd ../frontend
npx tsc --noEmit
npx vitest run
```

`backend/tests/conftest.py` بيحوّل `SOONY_DATA_DIR` لمجلد مؤقت، فالاختبارات مابتلمسش بياناتي الحقيقية. جزء من اختبارات الباك إند ويندوز-فقط؛ اللي بيعدي على لينكس في الـ CI هو `tests/test_privacy.py` و`tests/test_router.py` بس.

## البناء والتغليف

```powershell
powershell -ExecutionPolicy Bypass -File scripts/build_all.ps1
```

الترتيب إجباري: PyInstaller الأول من `backend/soony-backend.spec` (الناتج `backend/dist/soony-backend/`)، بعد كده `npm run pack:dir` و`npm run pack:installer` (الناتج `release-app/` و`Soony-Setup-<version>.exe`). `frontend/electron/beforePack.cjs` بيبني الباك إند لوحده لو مش موجود. اقفل أي `Soony.exe` أو `soony-backend` شغال قبل البناء، وإلا PyInstaller وelectron-builder هيفشلوا على ملفات مقفولة.

## المجلدات المهمة

| المسار | مسؤوليته |
| --- | --- |
| `backend/main.py` | تطبيق FastAPI وكل المسارات و WebSocket `/ws` |
| `backend/config.py` | إعدادات pydantic + حل مسار البيانات + نسخة التطبيق |
| `backend/storage/db.py` | SQLite، الجداول، الترخيص، التزامن السحابي |
| `backend/router/` | توجيه الموديلات (Gemini / Groq / OpenRouter / Ollama) وتصنيف تعقيد الطلب |
| `backend/agent/` | حلقة الوكيل، `safety.py` (بوابة التأكيد)، الـ ١٧٣ skill، البحث، الأتمتة |
| `backend/audio/` | wake word، VAD، STT، TTS |
| `backend/vision/` | التقاط الشاشة، الـ privacy blacklist، الكاميرا |
| `backend/workspace/` | الذاكرة، التذكيرات، الروتين، توليد الملفات |
| `frontend/electron/` | العملية الرئيسية، preload، نوافذ الـ overlay، تشغيل الباك إند |
| `frontend/src/components/` | الشاشات والـ overlays (٤٠ كمبوننت) |
| `frontend/src/index.css` | كل متغيرات التصميم والكلاسات الأساسية |
| `scripts/release.py` | الإصدار: commit + tag + GitHub Release + zip |

## أوامر ممنوع تشغلها من غير موافقة صريحة مني

- `git push --force` / `-f` / `--force-with-lease`، و`git commit --amend`، وحذف أو استبدال أي tag أو release موجود.
- `python scripts/release.py` بأي شكل — بيعمل commit وtag ويرفع Release على GitHub.
- أي حاجة بتمسح أو بتعيد كتابة `data/`: `soony.db`، `settings.json`، `.api_token`، `license_codes_*.txt`، `outputs/`، `logs/`.
- إعادة توليد أو تدوير أكواد التفعيل أو كود الأدمن.
- `uv add`، `uv lock --upgrade`، `npm install <package>`، `npm update` — أي تغيير في الاعتماديات بيكبّر الإصدار وبيزوّد مخاطر البناء.
- `Remove-Item -Recurse`، `format`، `diskpart`، `reg delete`، `taskkill /F` على عمليات مش بتاعتك.
- تشغيل نسخة `release-app` على بياناتي الحقيقية وأنت بتجرب.

## الهوية

الاسم في الواجهة والمستندات: **Soony / سوني** و**M.A.M**. مفيش أي اسم أو شعار لموديل أو أداة أو شركة تانية في الواجهة أو النصوص اللي المستخدم بيشوفها.
