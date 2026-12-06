import { Keyboard, X } from "lucide-react";
import type { SoonySettings } from "../types";

interface Props {
  open: boolean;
  onClose: () => void;
  settings?: SoonySettings | null;
}

const APP_SHORTCUTS = [
  { keys: "Alt + 1", label: "الانتقال إلى الرئيسية" },
  { keys: "Alt + 2", label: "الانتقال إلى المحادثة الذكية" },
  { keys: "Alt + 3", label: "الانتقال إلى مساحة العمل (لوحتي)" },
  { keys: "Alt + 4", label: "الانتقال إلى المهارات" },
  { keys: "Alt + 5", label: "الانتقال إلى خريطة الذاكرة" },
  { keys: "Alt + 6", label: "الانتقال إلى دليل الميزات" },
  { keys: "Alt + 7", label: "الانتقال إلى الصحة والسجل" },
  { keys: "Alt + 8", label: "الانتقال إلى الإعدادات" },
  { keys: "Ctrl + K", label: "فتح البحث الشامل والأوامر" },
  { keys: "?", label: "عرض أو إخفاء قائمة الاختصارات" },
  { keys: "Esc", label: "إغلاق النوافذ أو القوائم المفتوحة" },
];

export function ShortcutHelpModal({ open, onClose, settings }: Props) {
  if (!open) return null;
  const hk = settings?.hotkeys;

  const globalHotkeys = [
    { keys: hk?.wake || "Ctrl + Shift + Space", label: "مناداة سوني صوتياً" },
    { keys: hk?.silent_ask || "Alt + Shift + S", label: "فتح السؤال الصامت" },
    { keys: hk?.toggle_window || "Ctrl + Shift + H", label: "إظهار / إخفاء النافذة" },
    { keys: hk?.mute_mic || "Ctrl + Shift + M", label: "كتم / فتح المايك" },
    { keys: hk?.incognito || "Ctrl + Shift + P", label: "تبديل الوضع الخفي" },
    { keys: hk?.gaming_mode || "Ctrl + Shift + G", label: "تبديل وضع اللعب" },
  ];

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="اختصارات لوحة المفاتيح"
      onClick={onClose}
      className="fixed inset-0 z-50 bg-slate-950/65 backdrop-blur-sm flex items-center justify-center p-4"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-xl rounded-[24px] surface-modal border-accent p-5 space-y-4 view-enter max-h-[85vh] overflow-y-auto"
      >
        <div className="flex items-center justify-between gap-2 border-b border-current/10 pb-3">
          <div className="flex items-center gap-2 text-sm font-extrabold text-accent">
            <Keyboard className="w-4 h-4 shrink-0" aria-hidden="true" />
            <span>اختصارات لوحة المفاتيح</span>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="إغلاق قائمة الاختصارات"
            className="p-1.5 rounded-xl hover:bg-current/10 opacity-75 hover:opacity-100 transition-colors"
          >
            <X className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
          <div className="space-y-2">
            <h4 className="font-extrabold opacity-85">تنقل التطبيق السريع</h4>
            <ul className="space-y-1.5">
              {APP_SHORTCUTS.map((item) => (
                <li
                  key={item.keys}
                  className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-xl bg-current/5"
                >
                  <span className="opacity-90">{item.label}</span>
                  <kbd
                    dir="ltr"
                    className="px-2 py-0.5 rounded-md bg-white/10 font-mono text-[10.5px] font-bold shrink-0"
                  >
                    {item.keys}
                  </kbd>
                </li>
              ))}
            </ul>
          </div>

          <div className="space-y-2">
            <h4 className="font-extrabold opacity-85">الاختصارات العالمية في ويندوز</h4>
            <ul className="space-y-1.5">
              {globalHotkeys.map((item) => (
                <li
                  key={item.label}
                  className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-xl bg-current/5"
                >
                  <span className="opacity-90">{item.label}</span>
                  <kbd
                    dir="ltr"
                    className="px-2 py-0.5 rounded-md bg-white/10 font-mono text-[10.5px] font-bold shrink-0"
                  >
                    {item.keys}
                  </kbd>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </div>
  );
}
