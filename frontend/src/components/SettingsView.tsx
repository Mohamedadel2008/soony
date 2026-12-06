import { useState } from "react";
import {
  Bot,
  ChevronLeft,
  Gamepad2,
  Key,
  Layers,
  Link2,
  Mic,
  Palette,
  RefreshCw,
  Search,
  Shield,
  SlidersHorizontal,
} from "lucide-react";
import { isDarkTheme } from "./Sidebar";
import type { LicenseStatus, SoonySettings } from "../types";
import { AppearancePersonaSection } from "./settings/AppearancePersonaSection";
import { VoiceAudioSection } from "./settings/VoiceAudioSection";
import { ModelsKeysSection } from "./settings/ModelsKeysSection";
import { LicenseSecuritySection } from "./settings/LicenseSecuritySection";
import { SystemStorageSection } from "./settings/SystemStorageSection";
import { HotkeysPrivacySection } from "./settings/HotkeysPrivacySection";
import type { SettingsCat, UpdateSettingsFn } from "./settings/settingsHelpers";

interface Props {
  settings: SoonySettings | null;
  micLevel: number;
  audioDevices: { input_name: string; output_name: string };
  onUpdateSettings: UpdateSettingsFn;
  onRefresh: () => Promise<void>;
  onReplayTours?: () => void;
  licenseStatus?: LicenseStatus | null;
  onRefreshLicense?: () => Promise<void> | void;
  onShowToast?: (msg: string) => void;
}

const CATEGORIES: { id: SettingsCat; label: string; sub: string; icon: any }[] = [
  { id: "all", label: "كل الإعدادات", sub: "عرض شامل لكل الأقسام", icon: Layers },
  { id: "appearance", label: "المظهر والجزيرة", sub: "7 ثيمات والجزيرة", icon: Palette },
  { id: "ai", label: "الذكاء وGmail", sub: "المفاتيح وOllama", icon: Key },
  { id: "accounts", label: "ربط الحسابات", sub: "جيت هاب، تليجرام، واتساب...", icon: Link2 },
  { id: "assistant", label: "الشخصية والجولات", sub: "النبرة والجولات", icon: Bot },
  { id: "voice", label: "الصوت والاختصارات", sub: "اختبار المايك والحساسية", icon: Mic },
  { id: "gaming", label: "وضع اللعب HUD", sub: "التشغيل التلقائي والـ HUD", icon: Gamepad2 },
  { id: "privacy", label: "الخصوصية والمجلدات", sub: "الاستثناءات وأذونات الوكيل", icon: Shield },
  { id: "about", label: "حول التطبيق", sub: "الإصدار والتحديثات", icon: RefreshCw },
];

export function SettingsView({
  settings,
  micLevel,
  audioDevices,
  onUpdateSettings,
  onRefresh,
  onReplayTours,
  licenseStatus,
  onRefreshLicense,
  onShowToast,
}: Props) {
  const [cat, setCat] = useState<SettingsCat>("all");
  const [query, setQuery] = useState("");

  if (!settings) {
    return (
      <div className="h-full overflow-y-auto p-6 space-y-4 animate-pulse" dir="rtl" aria-label="جاري تحميل الإعدادات">
        <div className="h-10 w-64 rounded-full bg-current/10" />
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div className="h-64 rounded-[24px] glass-card" />
          <div className="md:col-span-2 h-64 rounded-[24px] glass-card" />
        </div>
      </div>
    );
  }

  const isDark = isDarkTheme(settings.theme);
  const card = "glass-card";
  const inputCls = isDark
    ? "bg-slate-950/70 border-white/15 text-white placeholder-slate-400"
    : "bg-white/95 border-slate-200/90 text-slate-900 placeholder-slate-400";

  const showSection = (sectionCat: SettingsCat, terms: string) => {
    const qMatch = !query.trim() || terms.toLowerCase().includes(query.trim().toLowerCase());
    if (query.trim()) return qMatch;
    return cat === "all" || cat === sectionCat;
  };

  const activeCatMeta = CATEGORIES.find((c) => c.id === cat) || CATEGORIES[0];

  const showAppearance = showSection(
    "appearance",
    "مظهر ثيم void superdesign frost horizon aero pearl grey جزيرة سطح مكتب ويندوز"
  );
  const showAssistant = showSection("assistant", "شخصية اسلوب مساعد ترحيب لغة جولة اسم مدينة نغمة");
  const showGaming = showSection("gaming", "وضع اللعب hud العاب لعبة موضع شفافية مؤقت");
  const showAiKeys = showSection("ai", "api gemini groq openrouter ollama gmail ايميل ذكاء مفتاح سرعات");
  const showAccounts = showSection(
    "accounts",
    "حسابات ربط حساباتي جيميل gmail جيت هاب github تليجرام telegram ديسكورد discord سلاك slack نوشن notion يوتيوب youtube درايف واتساب whatsapp تويتر لينكدإن فيسبوك انستجرام كانفا canva api"
  );
  const showVoice = showSection(
    "voice",
    "صوت مايك ميكروفون نداء حساسية معاك اختصار كيبورد أسلوب اسلوب تفاعل رقيق نبرة سرعة النطق طبقة الصوت درجة دفء دافئ ناعم قاهري مخملي leda sulafat laomedeia vindemiatrix autonoe despina pulcherrima zephyr aoede kore erinome puck salma edge gemini piper جرّب تجربة"
  );
  const showPrivacy = showSection("privacy", "خصوصية حظر بنوك باسورد مجلدات وكيل تحكم كامل تلقائي");
  const showAbout = showSection("about", "حول التطبيق اصدار تحديث مفتوح المصدر ترخيص تفعيل كود license ip حماية mo7amed3dl");
  const showCloudAndLearning = showSection(
    "ai",
    "سحابة قاعدة البيانات الموحدة التعلم الذاتي جيت هاب github cloud db sync outbox self learning"
  );
  const showBackup =
    showSection("privacy", "نسخة احتياطية استعادة تصدير backup database قاعدة بيانات تخزين") ||
    (!query.trim() && cat === "about");

  return (
    <div className="h-full flex flex-col overflow-hidden view-enter" dir="rtl">
      {/* Header & Search */}
      <header className="shrink-0 px-6 pt-3 pb-2 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <span className="w-9 h-9 rounded-full pill-accent border flex items-center justify-center shrink-0">
            <SlidersHorizontal className="w-4 h-4 text-accent" aria-hidden="true" />
          </span>
          <div>
            <h2 className="text-xl font-black tracking-tight">
              {cat === "all" ? "الإعدادات والتحكم الكامل" : activeCatMeta.label}
            </h2>
            <p className="text-[11px] opacity-65 mt-0.5">
              {cat === "all"
                ? "اضبط سوني على ذوقك — كل البيانات والمفاتيح محفوظة محلياً بأمان"
                : activeCatMeta.sub}
            </p>
          </div>
        </div>
        <div className={`flex items-center gap-2 px-4 py-1.5 rounded-full border w-64 max-w-full ${inputCls}`}>
          <Search className="w-4 h-4 opacity-50 shrink-0" aria-hidden="true" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="ابحث في الإعدادات"
            placeholder="ابحث في الإعدادات..."
            className="w-full bg-transparent text-xs focus:outline-none"
          />
        </div>
      </header>

      {/* Two-Column Settings Layout */}
      <div className="flex-1 overflow-hidden px-6 pb-4 flex flex-col md:flex-row gap-4">
        <aside className={`md:w-64 shrink-0 p-2.5 rounded-[24px] border overflow-y-auto ${card}`}>
          <nav aria-label="أقسام الإعدادات" className="flex md:flex-col gap-1.5 overflow-x-auto md:overflow-x-visible">
            {CATEGORIES.map((c) => {
              const Icon = c.icon;
              const active = cat === c.id && !query.trim();
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => {
                    setQuery("");
                    setCat(c.id);
                  }}
                  aria-current={active ? "page" : undefined}
                  className={`shrink-0 md:w-full px-3.5 py-2.5 rounded-2xl text-right flex items-center justify-between gap-2 transition-all border ${
                    active
                      ? "btn-accent border-transparent shadow-md"
                      : "border-transparent hover:bg-white/5 opacity-85 hover:opacity-100"
                  }`}
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    <Icon className="w-4 h-4 shrink-0" aria-hidden="true" />
                    <div className="min-w-0">
                      <div className="text-xs font-extrabold truncate">{c.label}</div>
                      <div className={`text-[10px] truncate hidden md:block ${active ? "opacity-90" : "opacity-60"}`}>
                        {c.sub}
                      </div>
                    </div>
                  </div>
                  {active && <ChevronLeft className="w-3.5 h-3.5 shrink-0 hidden md:block" aria-hidden="true" />}
                </button>
              );
            })}
          </nav>
        </aside>

        {/* Main Settings Content */}
        <div className="flex-1 overflow-y-auto pl-1">
          <div className="max-w-4xl mx-auto space-y-5 card-stagger">
            <AppearancePersonaSection
              settings={settings}
              cardCls={card}
              inputCls={inputCls}
              showAppearance={showAppearance}
              showAssistant={showAssistant}
              showGaming={showGaming}
              onUpdateSettings={onUpdateSettings}
              onReplayTours={onReplayTours}
              onShowToast={onShowToast}
            />

            {(showAiKeys || showAccounts) && (
              <ModelsKeysSection
                settings={settings}
                cardCls={card}
                inputCls={inputCls}
                showAiKeys={showAiKeys}
                showAccounts={showAccounts}
                onUpdateSettings={onUpdateSettings}
                onRefresh={onRefresh}
                onShowToast={onShowToast}
              />
            )}

            {showVoice && (
              <VoiceAudioSection
                settings={settings}
                micLevel={micLevel}
                audioDevices={audioDevices}
                cardCls={card}
                inputCls={inputCls}
                onUpdateSettings={onUpdateSettings}
                onRefresh={onRefresh}
                onShowToast={onShowToast}
              />
            )}

            {(showVoice || showPrivacy) && (
              <HotkeysPrivacySection
                settings={settings}
                cardCls={card}
                inputCls={inputCls}
                showHotkeys={showVoice}
                showPrivacy={showPrivacy}
                onUpdateSettings={onUpdateSettings}
                onShowToast={onShowToast}
              />
            )}

            {showAbout && (
              <LicenseSecuritySection
                isDark={isDark}
                cardCls={card}
                inputCls={inputCls}
                licenseStatus={licenseStatus}
                onRefresh={onRefresh}
                onRefreshLicense={onRefreshLicense}
                onShowToast={onShowToast}
              />
            )}

            {(showBackup || showCloudAndLearning) && (
              <SystemStorageSection
                settings={settings}
                isDark={isDark}
                cardCls={card}
                inputCls={inputCls}
                showCloudAndLearning={showCloudAndLearning}
                showBackup={showBackup}
                onRefresh={onRefresh}
                onShowToast={onShowToast}
              />
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

export default SettingsView;
