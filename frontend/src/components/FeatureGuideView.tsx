import { useState } from "react";
import { BookOpen, Bot, Globe, Keyboard, Languages, Layers, Mic, Monitor, Search, Sparkles, X, Zap } from "lucide-react";
import { isDarkTheme } from "./Sidebar";
import type { SoonySettings } from "../types";

interface Props {
  settings: SoonySettings | null;
  onTryPrompt: (prompt: string) => void;
  onShowCharacter?: () => void;
}

const GUIDE_SECTIONS = [
  {
    id: "voice",
    title: "النداء الصوتي والمحادثة المستمرة",
    icon: Mic,
    badge: "Ctrl+Shift+Space",
    tips: [
      "قولي «سوني» مباشرة (أو Soony) أو اضغطي Ctrl+Shift+Space، هتسمعي ردها الفوري «معاك يا حبي» بصوت بنت مصرية رقيق وحيوي ومؤثرات صوتية خفيفة.",
      "بتفهم وترد بكل لغات العالم (مصري قاهري كافتراضي + إنجليزي، فرنساوي، ألماني، إسباني، ياباني، إلخ) مع هزار مصري خفيف وقت الدردشة.",
      "لو اتكلمتي بأي صوت عادي وسوني بترد، هتسكت فوراً وتسمعك (Barge-in).",
      "لإنهاء الجلسة قولي «خلاص» أو «شكراً» أو اضغطي زر الإنهاء الواضح أعلى الجزيرة العائمة.",
    ],
    examples: ["سوني عاملة إيه؟", "فكريني بعد 10 دقايق أشرب مياه", "افتكري إني بفضل الردود المختصرة"],
  },
  {
    id: "skills",
    title: "محرك المهارات الفورية وحزمة GitHub العملاقة (145 مهارة)",
    icon: Zap,
    badge: "Ctrl+K + المهارات",
    tips: [
      "145 مهارة حقيقية بالصوت أو من تبويب «المهارات» أو مباشرة من البحث الشامل (Ctrl+K) — سوني نموذج ذكاء اصطناعي مستقل من برمجة تيم M.A.M (المؤسس باشمهندس محمد عادل).",
      "توليد الصور بالذكاء الاصطناعي + الكاميرا الحية: ارسمي صوراً جديدة بالذكاء الاصطناعي أو بصّي من الكاميرا واحلّل أي شيء قدامها.",
      "قراءة الأكواد والألعاب والنظام: فحص وتعديل الأكواد البرمجية، التحكم في الألعاب المباشر DirectInput ScanCode، وأدوات GitHub وarXiv وMarkItDown وJina وMem0.",
      "ربط حساباتك الـ 15: GitHub، Gmail، Telegram، Discord، Slack، Notion، وجلسات المتصفح الدائمة (YouTube / Drive / WhatsApp / X / Canva).",
    ],
    examples: ["صممي بوستر على فوتوشوب", "اعملي عرض باوربوينت عن الذكاء الاصطناعي", "افتحي وورد واكتبي تقرير", "شغلي PowerShell وهاتلي حالة الشبكة"],
  },
  {
    id: "transform",
    title: "تحويل النص الفوري ومخططات Mermaid",
    icon: Languages,
    badge: "الرئيسية + المحادثة",
    tips: [
      "بطاقة «تحويل النص الفوري» في الرئيسية تتيح لصق أي نص وترجمته أو تلخيصه أو تصحيحه إملائياً بضغطة واحدة.",
      "دعم رسم مخططات Mermaid التفاعلية تلقائياً داخل المحادثة (Flowchart / Mindmap / Sequence / Gantt).",
      "تقدر تنسخ كود أي مخطط Mermaid أو تكمل شغلك عليه داخل المحادثة.",
    ],
    examples: ["ارسم مخطط Mermaid لمراحل تطوير تطبيق ويب", "لخصيلي الفكرة دي في 3 نقط"],
  },
  {
    id: "island",
    title: "الجزيرة العائمة، حوض المهام، وإحاطة الأوضاع",
    icon: Layers,
    badge: "Desktop Island",
    tips: [
      "الجزيرة العائمة أعلى الشاشة تعرض شخصية سوني 3D وحالة الاستماع مع زر «إنهاء» دائم وواضح.",
      "زر المؤشر على الجزيرة يلتقط ويشرح العنصر اللي تحت الماوس فوراً بضغطة واحدة.",
      "عند تشغيل أي عادة (وضع الشغل / المذاكرة / البرمجة / اللعب) تظهر بطاقة إحاطة الوضع بالمهام والتوجيه النشط.",
    ],
    examples: ["شغّلي وضع الشغل", "شغّلي وضع البرمجة"],
  },
  {
    id: "screen",
    title: "إدراك الشاشة والوضع الصامت وتطبيقاتك",
    icon: Monitor,
    badge: "Alt+Shift+S",
    tips: [
      "لقطة الشاشة النشطة بتتبعت تلقائياً مع كل سؤال (مع اقتراحات ذكية حسب التطبيق المفتوح أمامك).",
      "اضغطي Alt+Shift+S لفتح شريط السؤال الصامت واستخدمي Tab للتبديل بين (الشاشة / تحت الماوس / عام / وكيل / قص).",
      "قولي «ترجم ده» أو «يعني إيه ده» وسوني هتركز على المنطقة اللي عند مؤشر الماوس.",
      "قائمة الخصوصية تحجب تلقائياً برامج الباسورد والبنوك والتصفح الخفي.",
    ],
    examples: ["لخصيلي اللي قدامي على الشاشة", "ترجمي ده", "حوّلي اللي على الشاشة لمهام"],
  },
  {
    id: "agent",
    title: "التحكم المباشر في الويندوز وبوابة الأمان",
    icon: Bot,
    badge: "Enter / Esc",
    tips: [
      "سوني بيفهم المهمة المركبة ويرسم خطة خطواتها قبل البدء: يفتح Google Chrome ويبحث، ثم يفتح Word أو Excel أو PowerShell قدامك بالماوس والكيبورد.",
      "لو التطبيق مش متثبت، تستأذنك لتثبيته أو تفتحلك بديل في المتصفح (Google Sheets / Docs).",
      "أي إجراء حساس (حذف، PowerShell، تثبيت، مهارة خطرة) يظهر لك نافذة تأكيد (Enter موافقة / Esc رفض).",
    ],
    examples: ["افتح جوجل كروم وابحث عن الذكاء الاصطناعي واكتبه في Word", "افتح PowerShell قدامي", "افتحي Excel واكتبي جدول مصروفات شهرية قدامي"],
  },
  {
    id: "workspace",
    title: "مساحة العمل، الذاكرة، والبحث الحي",
    icon: Globe,
    badge: "Ctrl+K",
    tips: [
      "قول «سوني شغّلي وضع الشغل» أو «وضع البرمجة» أو «وضع اللعب» من عاداتك.",
      "اسحبي ملفات PDF أو Word أو Excel أو صور جوه المحادثة، وصدّري الردود كملفات حقيقية.",
      "قولي «هو ده حقيقي؟» أو ابحثي من الرئيسية للحصول على إجابة حية بمصادر موثقة.",
      "اضغطي Ctrl+K للبحث الفوري في المحادثات، الذاكرة، المهام، والمخرجات.",
    ],
    examples: ["هو الخبر ده حقيقي؟", "ملخص اليوم"],
  },
];

export function FeatureGuideView({ settings, onTryPrompt, onShowCharacter }: Props) {
  const [query, setQuery] = useState("");
  const [catFilter, setCatFilter] = useState("all");
  const [pageIdx, setPageIdx] = useState(0);
  const isDark = isDarkTheme(settings?.theme);
  const card = "glass-card";
  const inputCls = isDark
    ? "bg-[#16100c]/80 border-white/10 text-white placeholder-white/40"
    : "bg-white border-sky-200 text-slate-900";

  const q = query.trim().toLowerCase();
  const isFiltered = catFilter !== "all" || Boolean(q);
  const visibleAll = GUIDE_SECTIONS.filter(
    (s) =>
      (catFilter === "all" || s.id === catFilter) &&
      (!q ||
        s.title.toLowerCase().includes(q) ||
        s.tips.some((t) => t.toLowerCase().includes(q)) ||
        s.examples.some((e) => e.toLowerCase().includes(q)))
  );

  const visible = isFiltered ? visibleAll : GUIDE_SECTIONS.slice(pageIdx * 2, pageIdx * 2 + 2);
  const showHotkeys = pageIdx === 3 || isFiltered;

  return (
    <div className="h-full overflow-y-auto p-5 md:p-6 view-enter" dir="rtl">
      <div className="max-w-5xl mx-auto space-y-4 card-stagger">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <span className="w-10 h-10 rounded-full pill-accent border flex items-center justify-center shrink-0">
            <BookOpen className="w-5 h-5 text-accent" aria-hidden="true" />
          </span>
          <div>
            <h2 className="text-xl font-black">دليل الميزات والاختصارات · Soony</h2>
            <p className="text-xs opacity-70 mt-0.5">كل اللي تقدر تعمله سوني بالصوت أو الكيبورد مع أمثلة للتجربة الفورية</p>
          </div>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          {!isFiltered && (
            <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full chip-neutral text-xs font-mono">
              <button
                type="button"
                onClick={() => setPageIdx((p) => (p > 0 ? p - 1 : 3))}
                aria-label="الصفحة السابقة"
                className="px-1.5 hover:text-accent"
              >
                ‹
              </button>
              <span className="font-bold">{pageIdx + 1} / 4</span>
              <button
                type="button"
                onClick={() => setPageIdx((p) => (p < 3 ? p + 1 : 0))}
                aria-label="الصفحة التالية"
                className="px-1.5 hover:text-accent"
              >
                ›
              </button>
            </div>
          )}
          {onShowCharacter && (
            <button
              type="button"
              onClick={onShowCharacter}
              className="px-3.5 py-2 rounded-full text-xs font-bold border pill-accent inline-flex items-center gap-1.5 transition-colors hover:brightness-110"
            >
              <Sparkles className="w-3.5 h-3.5" aria-hidden="true" />
              عرض شخصية الشرح
            </button>
          )}
          <div className={`flex items-center gap-2 px-4 py-2 rounded-full border w-64 ${inputCls}`}>
            <Search className="w-4 h-4 opacity-60 shrink-0" aria-hidden="true" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              aria-label="بحث في دليل الميزات"
              placeholder="ابحث عن ميزة أو أمر..."
              className="w-full bg-transparent text-xs focus:outline-none"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery("")}
                aria-label="مسح البحث"
                className="opacity-70 hover:opacity-100"
              >
                <X className="w-3.5 h-3.5" aria-hidden="true" />
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Spread Selector + Category Pills */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap gap-1.5">
          {[
            { id: "all", label: "الكل" },
            { id: "voice", label: "الصوت والنداء" },
            { id: "skills", label: "المهارات (145)" },
            { id: "transform", label: "التحويل والرسوم" },
            { id: "island", label: "الجزيرة والأوضاع" },
            { id: "screen", label: "الشاشة والوضع الصامت" },
            { id: "agent", label: "وكيل الويندوز" },
            { id: "workspace", label: "مساحة العمل والذاكرة" },
          ].map((pill) => (
            <button
              key={pill.id}
              type="button"
              aria-pressed={catFilter === pill.id}
              onClick={() => setCatFilter(pill.id)}
              className={`px-3 py-1 rounded-full font-bold border transition-all ${
                catFilter === pill.id
                  ? "btn-accent shadow-sm"
                  : "chip-neutral opacity-80 hover:opacity-100"
              }`}
            >
              {pill.label}
            </button>
          ))}
        </div>

        {!isFiltered && (
          <div className="flex items-center gap-1">
            {[0, 1, 2, 3].map((p) => (
              <button
                key={p}
                type="button"
                onClick={() => setPageIdx(p)}
                className={`w-7 h-7 rounded-full text-[11px] font-mono font-bold border transition-colors ${
                  pageIdx === p ? "btn-accent" : "chip-neutral opacity-75 hover:opacity-100"
                }`}
              >
                {p + 1}
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {visible.map((sec) => {
          const Icon = sec.icon;
          const badge = sec.badge;
          return (
            <div key={sec.id} className={`p-5 rounded-[22px] border flex flex-col justify-between gap-4 ${card}`}>
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="font-extrabold text-sm flex items-center gap-2.5">
                    <span className="w-8 h-8 rounded-full pill-accent border flex items-center justify-center shrink-0">
                      <Icon className="w-4 h-4 text-accent" aria-hidden="true" />
                    </span>
                    {sec.title}
                  </div>
                  <span className="px-2.5 py-0.5 rounded-full border text-[10px] font-mono font-bold pill-accent shrink-0">
                    {badge}
                  </span>
                </div>
                <ul className="space-y-2 text-xs opacity-85 list-disc pr-4 marker:text-[#ff7a18]">
                  {sec.tips.map((tip, i) => (
                    <li key={i}>{tip}</li>
                  ))}
                </ul>
              </div>
              <div className="p-2.5 rounded-xl glass-subtle border border-current/10 flex flex-wrap gap-1.5">
                {sec.examples.map((ex, i) => (
                  <button
                    key={i}
                    type="button"
                    onClick={() => onTryPrompt(ex)}
                    className="px-2.5 py-1 rounded-full text-[11px] font-semibold inline-flex items-center gap-1 chip-neutral hover:border-accent"
                  >
                    <Sparkles className="w-3 h-3 shrink-0 text-accent" aria-hidden="true" />
                    {ex}
                  </button>
                ))}
              </div>
            </div>
          );
        })}

        {showHotkeys && (
          <div className={`p-5 rounded-[22px] border space-y-3 text-xs ${card} ${isFiltered ? "md:col-span-2" : ""}`}>
            <div className="flex items-center justify-between">
              <div className="font-extrabold text-sm flex items-center gap-2">
                <span className="w-8 h-8 rounded-full pill-accent border flex items-center justify-center shrink-0">
                  <Keyboard className="w-4 h-4 text-accent" aria-hidden="true" />
                </span>
                الاختصارات العالمية على الويندوز
              </div>
            </div>
            <div className="space-y-2">
              {[
                { key: settings?.hotkeys?.wake || "CommandOrControl+Shift+Space", desc: "نداء سوني فوراً" },
                { key: settings?.hotkeys?.silent_ask || "Alt+Shift+S", desc: "فتح شريط السؤال الصامت" },
                { key: "Ctrl+K", desc: "البحث الشامل السريع" },
                { key: settings?.hotkeys?.incognito || "CommandOrControl+Shift+P", desc: "تفعيل / إيقاف الوضع الخفي" },
                { key: settings?.hotkeys?.mute_mic || "CommandOrControl+Shift+M", desc: "كتم / فتح المايك" },
                { key: settings?.hotkeys?.gaming_mode || "CommandOrControl+Shift+G", desc: "تفعيل / إيقاف وضع اللعب" },
              ].map((hk) => (
                <div
                  key={hk.desc}
                  className="px-3.5 py-2 rounded-xl glass-subtle border border-current/10 flex items-center justify-between gap-2"
                >
                  <span className="font-semibold opacity-90">{hk.desc}</span>
                  <kbd className="px-2.5 py-1 rounded-lg chip-neutral font-mono text-[10.5px] opacity-85">
                    {hk.key}
                  </kbd>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
      </div>
    </div>
  );
}
