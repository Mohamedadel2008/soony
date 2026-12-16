import { useState } from "react";
import { AlertTriangle, Keyboard, Monitor, Shield } from "lucide-react";
import { ToggleSwitch } from "../ToggleSwitch";
import type { SoonySettings } from "../../types";
import { getSettingsErrorMsg, type UpdateSettingsFn } from "./settingsHelpers";

interface Props {
  settings: SoonySettings;
  cardCls: string;
  inputCls: string;
  showHotkeys: boolean;
  showPrivacy: boolean;
  onUpdateSettings: UpdateSettingsFn;
  onShowToast?: (msg: string) => void;
}

export function HotkeysPrivacySection({
  settings,
  cardCls,
  inputCls,
  showHotkeys,
  showPrivacy,
  onUpdateSettings,
  onShowToast,
}: Props) {
  const [blacklistInput, setBlacklistInput] = useState("");
  const [allowedDirInput, setAllowedDirInput] = useState("");
  const [confirmAutonomousModal, setConfirmAutonomousModal] = useState(false);
  const [savingAutonomous, setSavingAutonomous] = useState(false);

  const safePatch = (patch: Partial<SoonySettings>, opts?: { confirmAutonomous?: boolean }) => {
    void Promise.resolve(onUpdateSettings(patch, opts)).catch((err) => {
      onShowToast?.(getSettingsErrorMsg(err, "تعذر حفظ إعدادات الخصوصية"));
    });
  };

  const addBlacklistItem = () => {
    const v = blacklistInput.trim();
    if (!v) return;
    if (settings.privacy_blacklist.includes(v)) {
      onShowToast?.("موجود بالفعل في قائمة الاستثناء");
      return;
    }
    safePatch({ privacy_blacklist: [...settings.privacy_blacklist, v] });
    setBlacklistInput("");
  };

  const addAllowedDir = () => {
    const v = allowedDirInput.trim();
    if (!v) return;
    const cur = settings.allowed_directories || [];
    if (cur.includes(v)) {
      onShowToast?.("المسار مضاف بالفعل");
      return;
    }
    safePatch({ allowed_directories: [...cur, v] });
    setAllowedDirInput("");
  };

  const handleConfirmAutonomous = async () => {
    if (savingAutonomous) return;
    setSavingAutonomous(true);
    try {
      await onUpdateSettings({ agent_confirm_mode: "full_autonomous" }, { confirmAutonomous: true });
      setConfirmAutonomousModal(false);
      onShowToast?.("تم تفعيل التحكم الكامل المباشر للوكيل ✓");
    } catch (err) {
      onShowToast?.(getSettingsErrorMsg(err, "تعذر تفعيل الوضع التلقائي الكامل"));
    } finally {
      setSavingAutonomous(false);
    }
  };

  return (
    <>
      {showHotkeys && (
        <section className={`p-5 rounded-[22px] border space-y-3 ${cardCls}`}>
          <div className="flex items-center gap-2 font-extrabold text-sm">
            <Keyboard className="w-4 h-4 text-accent" aria-hidden="true" />
            اختصارات لوحة المفاتيح
          </div>
          <div className="grid grid-cols-2 md:grid-cols-3 gap-2.5 text-xs">
            {(
              [
                { k: "toggle_window", label: "فتح/إخفاء سوني" },
                { k: "wake", label: "اختصار النداء" },
                { k: "silent_ask", label: "السؤال الصامت" },
                { k: "incognito", label: "الوضع الخفي" },
                { k: "mute_mic", label: "كتم المايك" },
                { k: "gaming_mode", label: "وضع اللعب" },
              ] as const
            ).map((h) => (
              <div key={h.k}>
                <label className="block opacity-75 mb-1 font-semibold">{h.label}</label>
                <input
                  value={(settings.hotkeys as Record<string, string> | undefined)?.[h.k] || ""}
                  onChange={(e) =>
                    safePatch({
                      hotkeys: { ...(settings.hotkeys || {}), [h.k]: e.target.value } as SoonySettings["hotkeys"],
                    })
                  }
                  aria-label={h.label}
                  className={`w-full px-3 py-1.5 rounded-xl border font-mono outline-none ${inputCls}`}
                />
              </div>
            ))}
          </div>
        </section>
      )}

      {showPrivacy && (
        <section className={`p-5 rounded-[22px] border space-y-4 ${cardCls}`}>
          <div className="flex items-center gap-2 font-extrabold text-sm">
            <Shield className="w-4 h-4 text-emerald-500" aria-hidden="true" />
            الإدراك والخصوصية والمجلدات المسموح بها
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
            <div className="p-3 rounded-xl glass-subtle">
              <ToggleSwitch
                checked={settings.activity_tracking_enabled !== false}
                onChange={(v) => safePatch({ activity_tracking_enabled: v })}
                label="تتبع النشاط المحلي (30 يوماً)"
                accentColor="emerald"
              />
            </div>
            <div className="p-3 rounded-xl glass-subtle">
              <ToggleSwitch
                checked={settings.auto_memory_extraction !== false}
                onChange={(v) => safePatch({ auto_memory_extraction: v })}
                label="استخراج الذكريات تلقائياً"
                accentColor="emerald"
              />
            </div>
            <div className="p-3 rounded-xl glass-subtle">
              <ToggleSwitch
                checked={settings.hover_lookup_enabled !== false}
                onChange={(v) => safePatch({ hover_lookup_enabled: v })}
                label="شرح ما تحت المؤشر"
                accentColor="emerald"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
            <div className="flex items-center gap-2">
              <Monitor className="w-4 h-4 text-accent shrink-0" aria-hidden="true" />
              <select
                aria-label="مستوى تحكم الوكيل في الجهاز"
                value={settings.agent_confirm_mode || "ask_important"}
                onChange={(e) => {
                  const val = e.target.value as SoonySettings["agent_confirm_mode"];
                  if (val === "full_autonomous" && settings.agent_confirm_mode !== "full_autonomous") {
                    setConfirmAutonomousModal(true);
                    return;
                  }
                  safePatch({ agent_confirm_mode: val });
                }}
                className={`flex-1 px-3 py-2 rounded-xl border ${inputCls}`}
              >
                <option value="ask_important">اسألني في الحاجات المهمة (Enter/Esc)</option>
                <option value="full_with_destructive_confirm">تحكم أوسع (مع تأكيد الحساس)</option>
                <option value="full_autonomous">تحكم كامل ومباشر بالكمبيوتر والملفات والويندوز</option>
              </select>
            </div>
            <div className="flex items-center gap-2">
              <span className="shrink-0 font-semibold">إخراج الاقتراحات:</span>
              <select
                aria-label="وضع الإخراج الاستباقي"
                value={settings.proactive_output_mode || "toast"}
                onChange={(e) =>
                  safePatch({ proactive_output_mode: e.target.value as SoonySettings["proactive_output_mode"] })
                }
                className={`flex-1 px-3 py-2 rounded-xl border ${inputCls}`}
              >
                <option value="toast">إشعار بصري</option>
                <option value="voice">نطق صوتي + إشعار</option>
                <option value="silent">سجل صامت في الخلفية</option>
              </select>
            </div>
          </div>

          {/* Blacklist */}
          <div className="space-y-2 pt-2 border-t border-current/10">
            <div className="text-xs font-bold">قائمة الاستثناء التلقائية للخصوصية:</div>
            <div className="flex flex-wrap gap-1.5">
              {settings.privacy_blacklist.map((item) => (
                <span
                  key={item}
                  className="px-2.5 py-1 rounded-full text-xs font-semibold inline-flex items-center gap-1.5 bg-emerald-500/15 text-emerald-400"
                >
                  {item}
                  <button
                    type="button"
                    onClick={() =>
                      safePatch({
                        privacy_blacklist: settings.privacy_blacklist.filter((x) => x !== item),
                      })
                    }
                    aria-label={`إزالة ${item} من قائمة الاستثناء`}
                    title={`إزالة ${item}`}
                    className="hover:text-rose-500 px-0.5"
                  >
                    ×
                  </button>
                </span>
              ))}
            </div>
            <div className="flex gap-2 max-w-md text-xs">
              <input
                value={blacklistInput}
                onChange={(e) => setBlacklistInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    addBlacklistItem();
                  }
                }}
                aria-label="إضافة كلمة أو برنامج لقائمة الاستثناء"
                placeholder="أضف كلمة أو برنامج..."
                className={`flex-1 px-3.5 py-1.5 rounded-xl border outline-none ${inputCls}`}
              />
              <button
                type="button"
                disabled={!blacklistInput.trim()}
                onClick={addBlacklistItem}
                title={!blacklistInput.trim() ? "اكتب اسم برنامج أو كلمة أولاً" : "إضافة"}
                className="px-4 py-1.5 rounded-xl bg-emerald-600 text-white font-bold disabled:opacity-50"
              >
                إضافة
              </button>
            </div>
          </div>

          {/* Allowed Directories */}
          <div className="pt-3 border-t border-current/10 space-y-2">
            <div className="font-bold text-xs">المجلدات المسموح للوكيل الوصول لها:</div>
            <div className="flex flex-wrap gap-1.5">
              {(settings.allowed_directories || []).map((dir) => (
                <span
                  key={dir}
                  className="px-2.5 py-1 rounded-full text-xs font-mono font-semibold inline-flex items-center gap-1.5 pill-accent border"
                >
                  {dir}
                  <button
                    type="button"
                    onClick={() =>
                      safePatch({
                        allowed_directories: (settings.allowed_directories || []).filter((x) => x !== dir),
                      })
                    }
                    aria-label={`إزالة المجلد ${dir}`}
                    title={`إزالة المجلد ${dir}`}
                    className="hover:text-rose-500 px-0.5"
                  >
                    ×
                  </button>
                </span>
              ))}
            </div>
            <div className="flex gap-2 max-w-md text-xs">
              <input
                value={allowedDirInput}
                onChange={(e) => setAllowedDirInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    addAllowedDir();
                  }
                }}
                aria-label="إضافة مسار مجلد مسموح"
                placeholder="أضف مسار مجلد مسموح..."
                className={`flex-1 px-3.5 py-1.5 rounded-xl border font-mono outline-none ${inputCls}`}
              />
              <button
                type="button"
                disabled={!allowedDirInput.trim()}
                onClick={addAllowedDir}
                title={!allowedDirInput.trim() ? "أدخل مسار المجلد أولاً" : "إضافة مسار"}
                className="px-4 py-1.5 rounded-xl btn-accent font-bold disabled:opacity-50"
              >
                إضافة مسار
              </button>
            </div>
          </div>

          {confirmAutonomousModal && (
            <div
              role="alertdialog"
              aria-modal="true"
              aria-label="تأكيد تفعيل الوضع التلقائي الكامل"
              className="fixed inset-0 z-50 bg-slate-950/70 backdrop-blur-sm flex items-center justify-center p-4"
            >
              <div className="w-full max-w-md rounded-[22px] surface-modal border-amber-500/45 p-5 space-y-3 text-xs view-enter">
                <div className="flex items-center gap-2 text-amber-400 font-extrabold text-sm">
                  <AlertTriangle className="w-5 h-5 shrink-0" aria-hidden="true" />
                  <span>تفعيل الوضع التلقائي الكامل؟</span>
                </div>
                <p className="opacity-90 leading-relaxed">
                  في وضع <strong>التحكم الكامل والمباشر</strong>، يستطيع الوكيل تنفيذ أوامر النظام والملفات مباشرة بدون
                  طلب تأكيد عند كل خطوة. هل أنت متأكد من تفعيل هذا الوضع؟
                </p>
                <div className="flex justify-end gap-2 pt-1 font-bold">
                  <button
                    type="button"
                    disabled={savingAutonomous}
                    onClick={() => setConfirmAutonomousModal(false)}
                    className="px-3.5 py-1.5 rounded-xl chip-neutral"
                  >
                    إلغاء
                  </button>
                  <button
                    type="button"
                    disabled={savingAutonomous}
                    onClick={() => void handleConfirmAutonomous()}
                    className="px-4 py-1.5 rounded-xl bg-amber-500 hover:bg-amber-600 text-slate-950 font-extrabold disabled:opacity-50"
                  >
                    {savingAutonomous ? "جاري التفعيل..." : "تأكيد التفعيل الكامل"}
                  </button>
                </div>
              </div>
            </div>
          )}
        </section>
      )}
    </>
  );
}
