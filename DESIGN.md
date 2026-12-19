# DESIGN — نظام تصميم سوني

كل حاجة هنا مستخرجة من `frontend/src/index.css` و`frontend/tailwind.config.js` و`frontend/index.html` ومن استخدام الكمبوننتس الفعلي. لو حاجة هنا اختلفت مع الكود، الكود هو الصح وعدّل الملف ده.

## القاعدة الأولى

كل لون ومسافة وشكل بيتاخد من متغير CSS. مفيش hex مباشر في كمبوننت جديد، ومفيش مكتبة UI جديدة. السبب إن التطبيق فيه ٧ ثيمات بتبدّل نفس المتغيرات وقت التشغيل.

## الثيمات

الافتراضي `superdesign-void` (أسود + برتقالي). الثيم بيتحدد من `settings.theme` وبيتحول لكلاس `.theme-*` على الجذر.

| الثيم | `--accent` | `--accent-hover` | `--accent-text` | الخلفية |
| --- | --- | --- | --- | --- |
| `superdesign-void` (افتراضي) | `#FF4500` | `#ff5a1f` | `#ff7e4f` | `#050505` + تدرّج `#060403` |
| `aurora-light` | `#2563eb` | `#1d4ed8` | `#1d4ed8` | تدرّج أزرق فاتح |
| `midnight-dark` | `#6366f1` | `#818cf8` | `#a5b4fc` | بنفسجي غامق |
| `frutiger-aero` | `#0284c7` | `#0369a1` | `#0369a1` | أزرق/تركواز لامع |
| `emerald-crystal` | `#059669` | `#10b981` | `#34d399` | تركواز غامق |
| `pearl` | `#0f172a` | `#1e293b` | `#0f172a` | أبيض لبن |
| `grey` | `#38bdf8` | `#0ea5e9` | `#7dd3fc` | رمادي غامق |

المتغيرات المشتركة اللي كل ثيم بيعرّفها: `--accent`, `--accent-hover`, `--accent-soft`, `--accent-border`, `--accent-fg`, `--accent-text`, `--surface-hover`, `--badge-bg`, `--modal-bg`, `--input-bg`, `--input-border`, و`--color-ring`. الثيمات الغامقة كمان: `--glass-panel-bg`, `--glass-card-bg`, `--glass-subtle-bg`, `--glass-border`, `--glass-specular`, `--glass-shadow`.

خلفية `superdesign-void` (متعرّفة حرفياً في الثيم):

```css
background:
  radial-gradient(ellipse 68% 45% at 50% 98%, rgba(255, 102, 0, 0.24), transparent 65%),
  radial-gradient(ellipse 50% 38% at 50% 4%,  rgba(255, 92, 0, 0.14),  transparent 62%),
  radial-gradient(ellipse 40% 35% at 15% 40%, rgba(245, 120, 20, 0.06), transparent 60%),
  #060403;
```

## التايبوجرافي

- الأساسي: `"Cairo", "Segoe UI", Tahoma, system-ui, sans-serif` — متعرّف في `:root` وفي `tailwind.config.js` كـ `font-sans`.
- التحريري: `"Playfair Display", "Cairo", Georgia, serif` عبر كلاس `.font-editorial`.
- الاتنين بيتحملوا من Google Fonts في `frontend/index.html` (Cairo 400–800، Playfair 500–700).

| المتغير | القيمة | الاستخدام |
| --- | --- | --- |
| `--text-2xs` | `0.625rem` (10px) | ميتاداتا صغيرة وشارات حالة |
| `--text-xs` | `0.6875rem` (11px) | نص مساعد وتواريخ |
| `--text-sm` | `0.75rem` (12px) | بادجات وتسميات ثانوية |
| `--text-base` | `0.8125rem` (13px) | النص العادي والمدخلات |
| `--text-lg` | `0.9375rem` (15px) | عناوين كروت |
| `--text-xl` | `1.125rem` (18px) | عناوين أقسام |
| `--text-2xl` | `1.5rem` (24px) | عنوان شاشة |
| `--text-3xl` | `1.875rem` (30px) | الترحيب والمقاييس الكبيرة |

## المسافات والراديوس

| المتغير | القيمة | | المتغير | القيمة |
| --- | --- | --- | --- | --- |
| `--space-xs` | `0.25rem` | | `--radius-sm` | `0.5rem` |
| `--space-sm` | `0.5rem` | | `--radius-md` | `0.75rem` |
| `--space-md` | `0.75rem` | | `--radius-lg` | `1rem` |
| `--space-lg` | `1rem` | | `--radius-xl` | `1.25rem` |
| `--space-xl` | `1.5rem` | | `--radius-2xl` | `1.5rem` |
| `--space-2xl` | `2rem` | | `--radius-full` | `9999px` |

عملياً: الأزرار بتستخدم `rounded-xl` أو `rounded-full`، والكروت `rounded-2xl`، والـ shell بتاع سطح المكتب `24px` (`.void-shell`).

## الحركة

| المتغير | القيمة |
| --- | --- |
| `--ease-spring` | `cubic-bezier(0.34, 1.56, 0.64, 1)` |
| `--ease-smooth` | `cubic-bezier(0.4, 0, 0.2, 1)` |
| `--duration-fast` | `150ms` |
| `--duration-normal` | `220ms` |
| `--duration-slow` | `350ms` |

الأنيميشنز الموجودة: `.animate-orb-breathe` (3.2s)، `.soony-edge-frame` (1.8s)، `.soony-wave-bar` (0.8s)، `.view-enter` (0.32s صعود 6px)، `.card-stagger` (0.35s مع تأخير 60ms لكل ابن)، `.status-dot-pulse` (2s). كلهم بيتوقفوا مع `prefers-reduced-motion: reduce`، وكل الحركة بتتقفل لما نافذة Electron تبقى مخفية (`html.soony-doc-hidden`).

## الكمبوننتس

### الأسطح الزجاجية

```css
.glass-card {   /* 13 ملف بيستخدموه */
  background: var(--glass-card-bg);
  border: 1px solid var(--glass-border);
  box-shadow: inset 0 1px 0 var(--glass-specular), var(--glass-shadow);
}
.glass-subtle { /* 12 ملف */ background: var(--glass-subtle-bg); border: 1px solid var(--glass-border); }
.glass-interactive { /* 2 ملف */ /* زي glass-card + hover */ }
.glass-interactive:hover:not(:disabled) { transform: translateY(-2px); border-color: var(--accent-border); }
.glass-interactive:active:not(:disabled) { transform: translateY(0) scale(0.985); }
```

### الأزرار

الأساسي `.btn-accent`:

```css
.btn-accent { background-color: var(--accent); color: var(--accent-fg); border: 1px solid transparent; }
.btn-accent:hover:not(:disabled) { background-color: var(--accent-hover); }
.btn-accent:active:not(:disabled) { transform: scale(0.96); }

/* في ثيم superdesign-void بالتحديد: تدرّج بدل لون مسطّح */
.theme-superdesign-void .btn-accent {
  background: linear-gradient(180deg, #ff8f28 0%, #ff5a00 100%);
  border: 1px solid rgba(255, 195, 125, 0.36);
  box-shadow: 0 6px 22px -4px rgba(255, 94, 0, 0.55), inset 0 1px 0 rgba(255, 255, 255, 0.34);
}
```

الشكل المستخدم فعلياً في الشاشات: `className="px-4 py-1.5 rounded-xl btn-accent"` — الحشو من Tailwind، واللون من الكلاس.

### الشيبس والبادجات

- `.chip-neutral` (٢٧ ملف): خلفية `--badge-bg`، بوردر `--glass-border`، hover بيغيّر البوردر لـ `--accent-border` + ظل خفيف.
- `.pill-accent` (٢٤ ملف): خلفية `--accent-soft`، لون `--accent-text`، بوردر `--accent-border`.
- `.text-accent` / `.border-accent` / `.bar-accent` للون النص والبوردر والشريط.

### المدخلات

```css
.field-modern { background: var(--input-bg); border: 1px solid var(--input-border); }
.field-modern:focus { border-color: var(--accent); }
input:focus, textarea:focus, select:focus { box-shadow: 0 0 0 3px var(--accent-soft); }
```

`.field-modern` متعرّف بس مستخدم في ملف واحد؛ أغلب المدخلات في التطبيق بتعمل نفس الشكل بـ Tailwind مباشرة. أي مدخل جديد ياخد `--input-bg` و`--input-border` ونفس الـ glow.

### المودالات

`.surface-modal` (١٣ ملف): خلفية `--modal-bg`، بوردر `--glass-border`، ظل `0 24px 60px -12px rgba(0,0,0,0.55)`. مودالات التأكيد لازم يكون فيها زرار سماح وزرار رفض واضحين، و`Enter` / `Esc`، وماتتقاطعش مع التوستات.

### التوجل والسلايدر

- `.toggle-track` بيغيّر الخلفية بـ 220ms، و`.toggle-thumb` بيتحرك بـ `--ease-spring`.
- `input[type="range"].soony-range`: مسار 6px مدوّر، والمقبض دايرة 16px بيضاء بحد `#ff8c24` وظل `rgba(255,115,0,0.75)`.

### السكرول بار

5px، شفاف، المقبض `rgba(100,116,139,0.18)`، وبيبقى `var(--accent)` عند الهوفر.

## الحالات

| الحالة | الشكل المعتمد |
| --- | --- |
| Hover على سطح تفاعلي | `translateY(-2px)` + بوردر `--accent-border` |
| ضغط زرار | `scale(0.97)` (`.btn-accent` بتبقى `0.96`) |
| معطّل | `disabled:opacity-50` — ٩٠ من ٩٥ استخدام، والباقي 40/45/60 للي أقل أهمية |
| فوكس مدخل | `box-shadow: 0 0 0 3px var(--accent-soft)` + بوردر `--accent` |
| فوكس كيبورد | `outline: 2px solid var(--color-ring)`، `outline-offset: 2px`، `border-radius: var(--radius-sm)` |
| خطأ | نصوص `text-rose-400` (٣٦ استخدام) و`rose-300` (١٨) — مفيش أحمر مخصص، rose هي عيلة الخطأ |
| نجاح / متصل | أخضر `#10b981` |
| تحذير / تذكير | كهرماني `#f59e0b` |

## RTL وقواعد الوصول

- `<html lang="ar" dir="rtl">` ثابت في `index.html`. ممنوع `dir="ltr"` على الهيدر أو الفوتر.
- استخدم الخصائص المنطقية: `ms-*` / `me-*` / `ps-*` / `pe-*` / `text-start` / `text-end`.
- أي زرار أيقونة لازم `aria-label` عربي و`title`.
- الأيقونات Lucide React بس — ممنوع إيموجي كأيقونة تنقّل أو أكشن أساسي.
- التباين على الخلفية الغامقة: `#f8fafc` للنص الأساسي، `#cbd5e1` / `#94a3b8` للثانوي، والهدف 4.5:1 على الأقل.
- كل زرار إرسال async لازم يبان عليه إنه شغال ويتمنع من الضغط التاني.

## البراند × الكود — اختلافات مسجّلة

البراند أسود + برتقالي، والكود في الأغلب ماشي على كده. الأماكن اللي فيها اختلاف أو بقايا، مسجّلة زي ما هي ومش متصلّحة لوحدها:

1. **`--accent` مكرر في `superdesign-void`:** `#FF5E00` في البلوك الأول و`#FF4500` في البلوك التاني؛ اللي بيفوز `#FF4500`. الفرق مش كبير بس المصدر مزدوج.
2. **`--bg: #050505` مقابل تدرّج بينتهي بـ `#060403`:** خلفيتين قريبتين مش نفس القيمة.
3. **بقايا أزرق في `:root`:** `--color-primary: #2563eb` و`--color-secondary: #0ea5e9`، والاتنين أزرق ومش من برتقالي البراند. `--color-ring` بس هو اللي بيتغيّر مع الثيم.
4. **`theme-grey` accent أزرق `#38bdf8`:** اسمه رمادي ولونه أزرق سماوي.
5. **خط Cairo من Google Fonts:** التطبيق بيدّعي إنه بيشتغل أوفلاين، بس الخط بيتحمّل من النت؛ لو مفيش نت بيرجع لـ Segoe UI وده بيغيّر شكل كل حاجة. القرار (تحميل الخط محلي) مش متاخد.
6. **`.field-modern` و`.glass-panel`:** متعرّفين في النظام بس شبه مش مستخدمين (0 و1 ملف)؛ المدخلات والأسطح بتتعمل بـ Tailwind مباشرة، فالستايل الفعلي فيه تكرار لازم يتوحّد لو هتكبر.
