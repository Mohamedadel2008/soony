import { Bot, Gamepad2, Palette } from "lucide-react";
import { ToggleSwitch } from "../ToggleSwitch";
import type { SoonySettings, ThemeMode } from "../../types";
import { getSettingsErrorMsg, sliderBg, type UpdateSettingsFn } from "./settingsHelpers";

const THEME_CARDS: { id: ThemeMode; name: string; desc: string; previewCls: string; badge?: string }[] = [
  {
    id: "superdesign-void",
    name: "Superdesign Void",
    desc: "تصميم ستوديو داكن (#050505) بلمسات #FF4500 وأشعة WebGL التفاعلية",
    previewCls: "bg-[#050505] border-[#FF4500]/65 text-white",
    badge: "افتراضي",
  },
  {
    id: "aurora-light",
    name: "Soony Frost",
    desc: "زجاج أزرق جليدي مضيء بأشعة الأورورا",
    previewCls: "bg-gradient-to-br from-sky-100 via-blue-200 to-white border-sky-300 text-slate-900",
  },
  {
    id: "midnight-dark",
    name: "Soony Horizon",
    desc: "أفق ليلي بنفسجي/نيلي متدرج بتباين عالي",
    previewCls: "bg-gradient-to-br from-indigo-950 via-purple-900 to-slate-950 border-indigo-400 text-white",
  },
  {
    id: "frutiger-aero",
    name: "Frutiger Aero",
    desc: "ستايل زجاجي لامع كلاسيكي بالأزرق والأخضر",
    previewCls: "bg-gradient-to-br from-cyan-200 via-sky-300 to-emerald-200 border-cyan-400 text-slate-900",
    badge: "كلاسيك",
  },
  {
    id: "emerald-crystal",
    name: "Emerald Crystal",
    desc: "كريستال زمردي فيروزي هادئ ومريح",
    previewCls: "bg-gradient-to-br from-emerald-950 via-teal-900 to-slate-950 border-teal-400 text-white",
  },
  {
    id: "pearl",
    name: "Soony Pearl",
    desc: "لؤلؤي ناعم فاتح ببساطة عصرية",
    previewCls: "bg-gradient-to-br from-white via-slate-100 to-blue-50 border-slate-300 text-slate-900",
  },
  {
    id: "grey",
    name: "Soony Grey",
    desc: "رمادي استوديو محايد بدون تشتيت",
    previewCls: "bg-gradient-to-br from-slate-800 via-zinc-800 to-slate-900 border-slate-600 text-white",
  },
];

interface Props {
  settings: SoonySettings;
  cardCls: string;
  inputCls: string;
  showAppearance: boolean;
  showAssistant: boolean;
  showGaming: boolean;
  onUpdateSettings: UpdateSettingsFn;
  onReplayTours?: () => void;
  onShowToast?: (msg: string) => void;
}

export function AppearancePersonaSection({
  settings,
  cardCls,
  inputCls,
  showAppearance,
  showAssistant,
  showGaming,
  onUpdateSettings,
  onReplayTours,
  onShowToast,
}: Props) {
  const safePatch = (patch: Partial<SoonySettings>) => {
    void Promise.resolve(onUpdateSettings(patch)).catch((err) => {
      onShowToast?.(getSettingsErrorMsg(err, "تعذر حفظ الإعداد"));
    });
  };

  return (
    <>
      {showAppearance && (
        <section className={`p-5 rounded-[22px] border space-y-4 ${cardCls}`}>
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 font-extrabold text-sm">
              <Palette className="w-4 h-4 text-accent" aria-hidden="true" />
              المظهر (7 ثيمات — Superdesign Void &amp; Crystal)
            </div>
            <span className="text-[11px] opacity-65">تطبيق فوري على الواجهة والجزيرة</span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
            {THEME_CARDS.map((t) => {
              const selected = settings.theme === t.id;
              const isVoidCard = t.id === "superdesign-void";
              return (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => safePatch({ theme: t.id })}
                  aria-pressed={selected}
                  className={`p-3 rounded-2xl border text-right transition-all space-y-2 ${
                    selected
                      ? isVoidCard
                        ? "ring-2 ring-[#FF4500] border-[#FF4500]/70 shadow-md"
                        : "ring-2 ring-[var(--accent)] border-accent shadow-md"
                      : "border-current/15 hover:border-accent"
                  }`}
                >
                  <div className={`h-14 rounded-xl border p-2.5 flex flex-col justify-between ${t.previewCls}`}>
                    <div className="flex items-center justify-between">
                      <span
                        className={`w-3 h-3 rounded-full border border-white/80 ${
                          isVoidCard ? "bg-[#FF4500]" : "bg-blue-500/80"
                        }`}
                      />
                      {t.badge && (
                        <span
                          className={`text-[9.5px] font-bold px-2 py-0.5 rounded-full ${
                            isVoidCard ? "bg-[#FF4500] text-white" : "bg-white/75 text-slate-900"
                          }`}
                        >
                          {t.badge}
                        </span>
                      )}
                    </div>
                    <div className="h-2 w-2/3 rounded bg-current opacity-20" />
                  </div>
                  <div>
                    <div className="font-extrabold">{t.name}</div>
                    <div className="opacity-70 text-[11px] mt-0.5 leading-snug">{t.desc}</div>
                  </div>
                </button>
              );
            })}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 pt-3 border-t border-current/10">
            <div className="p-3 rounded-xl glass-subtle">
              <ToggleSwitch
                checked={settings.dynamic_island}
                onChange={(v) => safePatch({ dynamic_island: v })}
                label="الجزيرة الدائمة أعلى الشاشة"
              />
            </div>
            <div className="p-3 rounded-xl glass-subtle">
              <ToggleSwitch
                checked={settings.lite_mode}
                onChange={(v) => safePatch({ lite_mode: v })}
                label="الوضع الخفيف (تقليل الأنيميشن)"
              />
            </div>
            <div className="p-3 rounded-xl glass-subtle">
              <ToggleSwitch
                checked={settings.auto_launch ?? settings.startup_with_windows}
                onChange={(v) => safePatch({ startup_with_windows: v, auto_launch: v })}
                label="التشغيل تلقائياً مع الويندوز"
              />
            </div>
            <div className="p-3 rounded-xl glass-subtle">
              <ToggleSwitch
                checked={settings.background_mode ?? true}
                onChange={(v) => safePatch({ background_mode: v })}
                label="العمل الدائم في الخلفية (شريط المهام)"
              />
            </div>
          </div>
        </section>
      )}

      {showAssistant && (
        <section className={`p-5 rounded-[22px] border space-y-4 ${cardCls}`}>
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 font-extrabold text-sm">
              <Bot className="w-4 h-4 text-accent" aria-hidden="true" />
              المساعد والشخصية والجولات
            </div>
            {onReplayTours && (
              <button
                type="button"
                onClick={onReplayTours}
                className="px-3 py-1.5 rounded-xl border pill-accent text-xs font-bold hover:brightness-110"
              >
                عرض جولات الصفحات من جديد
              </button>
            )}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
            <div>
              <label className="block font-semibold mb-1">اسمك (تُناديك به سوني)</label>
              <input
                value={settings.user_name}
                onChange={(e) => safePatch({ user_name: e.target.value })}
                aria-label="اسمك"
                className={`w-full px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
              />
            </div>
            <div>
              <label className="block font-semibold mb-1">المدينة (لملخص اليوم والطقس)</label>
              <input
                value={settings.city || "Cairo"}
                onChange={(e) => safePatch({ city: e.target.value })}
                aria-label="المدينة"
                className={`w-full px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
              />
            </div>
            <div>
              <label className="block font-semibold mb-1">عبارة الرد الأساسية عند النداء</label>
              <input
                value={settings.wake_cue_text}
                onChange={(e) => safePatch({ wake_cue_text: e.target.value })}
                aria-label="عبارة الرد عند النداء"
                className={`w-full px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
              />
            </div>
          </div>

          <div className="text-xs">
            <label className="block font-semibold mb-1">
              عبارات الترحيب المتجددة تلقائياً (افصل بينها بفاصلة «،» أو «,» — بدون تكرار ثابت)
            </label>
            <input
              value={(
                settings.wake_cue_variants || [
                  "معاك يا حبي",
                  "أيوه، معاك يا حبي",
                  "جاهزة للشغل!",
                  "يلا بينا!",
                  "عيوني ليك يا حبي",
                ]
              ).join("، ")}
              onChange={(e) => {
                const arr = e.target.value
                  .split(/[,،]+/)
                  .map((s) => s.trim())
                  .filter(Boolean);
                safePatch({
                  wake_cue_variants: arr.length ? arr : ["معاك يا حبي"],
                });
              }}
              aria-label="عبارات الترحيب المتجددة"
              className={`w-full px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
            />
          </div>

          <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5 text-xs">
            {[
              { id: "friendly-egyptian", name: "ودودة ومصرية", desc: "بنت مصرية دافية وقريبة بدم خفيف" },
              { id: "chill-smart", name: "هادية وذكية", desc: "مختصرة ومباشرة بلطف بدون رغى" },
              { id: "excited-inventor", name: "مبدعة ومتحمسة", desc: "طاقة إيجابية وأفكار عملية ذكية" },
              { id: "lazy-sleepy", name: "رايقة ونعسانة", desc: "هادية وناعمة كأننا بالليل" },
            ].map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => safePatch({ persona: p.id as SoonySettings["persona"] })}
                aria-pressed={settings.persona === p.id}
                className={`p-3 rounded-xl border text-right transition ${
                  settings.persona === p.id ? "btn-accent shadow-sm" : "chip-neutral"
                }`}
              >
                <div className="font-bold">{p.name}</div>
                <div className="text-[10.5px] opacity-75 mt-0.5">{p.desc}</div>
              </button>
            ))}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div className="p-3 rounded-xl glass-subtle">
              <ToggleSwitch
                checked={settings.allow_casual_slang !== false}
                onChange={(v) => safePatch({ allow_casual_slang: v })}
                label="السماح بالكلام العامي العفوي الطبيعي"
              />
            </div>
            <div className="p-3 rounded-xl glass-subtle">
              <ToggleSwitch
                checked={settings.startup_briefing !== false}
                onChange={(v) => safePatch({ startup_briefing: v })}
                label="ملخص البداية تلقائياً عند التشغيل"
              />
            </div>
          </div>
        </section>
      )}

      {showGaming && (
        <section className={`p-5 rounded-[22px] border space-y-4 ${cardCls}`}>
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 font-extrabold text-sm">
              <Gamepad2 className="w-4 h-4 text-emerald-500" aria-hidden="true" />
              وضع اللعب والزاوية العائمة (HUD)
            </div>
            <button
              type="button"
              onClick={() => safePatch({ gaming_mode: !settings.gaming_mode })}
              className={`px-3.5 py-1.5 rounded-xl text-xs font-bold transition-colors ${
                settings.gaming_mode ? "bg-emerald-600 text-white" : "chip-neutral"
              }`}
            >
              {settings.gaming_mode ? "إيقاف وضع اللعب" : "تفعيل وضع اللعب الآن"}
            </button>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs items-center">
            <div>
              <label className="block font-semibold mb-1">مكان شارة اللعب</label>
              <select
                aria-label="مكان شارة اللعب"
                value={settings.hud_position || "top-left"}
                onChange={(e) => safePatch({ hud_position: e.target.value as "top-left" | "top-right" })}
                className={`w-full px-3 py-2 rounded-xl border ${inputCls}`}
              >
                <option value="top-left">أعلى اليسار</option>
                <option value="top-right">أعلى اليمين</option>
              </select>
            </div>
            <div>
              <label className="flex justify-between font-semibold mb-1.5">
                <span>شفافية شارة اللعب</span>
                <span className="font-mono text-accent">{Math.round((settings.hud_opacity ?? 0.85) * 100)}%</span>
              </label>
              <input
                type="range"
                min="0.45"
                max="1.0"
                step="0.05"
                aria-label="شفافية شارة اللعب"
                value={settings.hud_opacity ?? 0.85}
                onChange={(e) => safePatch({ hud_opacity: parseFloat(e.target.value) })}
                style={sliderBg((((settings.hud_opacity ?? 0.85) - 0.45) / 0.55) * 100)}
                className="w-full soony-range mt-1.5"
              />
            </div>
            <div className="space-y-2">
              <div className="p-2.5 rounded-xl glass-subtle">
                <ToggleSwitch
                  checked={settings.auto_detect_gaming !== false}
                  onChange={(v) => safePatch({ auto_detect_gaming: v })}
                  label="اكتشاف الألعاب تلقائياً"
                  accentColor="emerald"
                />
              </div>
              <div className="p-2.5 rounded-xl glass-subtle">
                <ToggleSwitch
                  checked={settings.show_gaming_timer !== false}
                  onChange={(v) => safePatch({ show_gaming_timer: v })}
                  label="عرض مؤقت الجلسة على الشارة"
                  accentColor="emerald"
                />
              </div>
            </div>
          </div>
        </section>
      )}
    </>
  );
}
