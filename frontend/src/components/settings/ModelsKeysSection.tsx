import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, ExternalLink, Key, Link2, RefreshCw, Trash2 } from "lucide-react";
import { apiJson } from "../../utils/api";
import { ToggleSwitch } from "../ToggleSwitch";
import type { ConnectedAccount, SoonySettings } from "../../types";
import { getSettingsErrorMsg, type UpdateSettingsFn } from "./settingsHelpers";

interface Props {
  settings: SoonySettings;
  cardCls: string;
  inputCls: string;
  showAiKeys: boolean;
  showAccounts: boolean;
  onUpdateSettings: UpdateSettingsFn;
  onRefresh: () => Promise<void>;
  onShowToast?: (msg: string) => void;
}

export function ModelsKeysSection({
  settings,
  cardCls,
  inputCls,
  showAiKeys,
  showAccounts,
  onUpdateSettings,
  onRefresh,
  onShowToast,
}: Props) {
  const [geminiKey, setGeminiKey] = useState("");
  const [groqKey, setGroqKey] = useState("");
  const [openrouterKey, setOpenrouterKey] = useState("");
  const [gmailAppPw, setGmailAppPw] = useState("");
  const [savingKeys, setSavingKeys] = useState(false);
  const [savingGmailPw, setSavingGmailPw] = useState(false);
  const [testResults, setTestResults] = useState<Record<string, any> | null>(null);
  const [testError, setTestError] = useState("");
  const [testing, setTesting] = useState(false);

  const [accounts, setAccounts] = useState<ConnectedAccount[]>([]);
  const [accountsLoading, setAccountsLoading] = useState(true);
  const [accountsError, setAccountsError] = useState("");
  const [acctDrafts, setAcctDrafts] = useState<Record<string, Record<string, string>>>({});
  const [acctMsg, setAcctMsg] = useState<Record<string, string>>({});
  const [acctBusy, setAcctBusy] = useState<string>("");
  const [confirmDisconnect, setConfirmDisconnect] = useState<ConnectedAccount | null>(null);

  const loadAccounts = useCallback(async () => {
    setAccountsLoading(true);
    setAccountsError("");
    try {
      const d = await apiJson<{ accounts?: ConnectedAccount[] }>("/accounts");
      if (Array.isArray(d?.accounts)) setAccounts(d.accounts);
    } catch (err) {
      setAccountsError(getSettingsErrorMsg(err, "تعذر تحميل كتالوج الحسابات المربوطة"));
    } finally {
      setAccountsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAccounts();
  }, [loadAccounts]);

  const safePatch = async (patch: Partial<SoonySettings>, fallbackMsg: string) => {
    try {
      await onUpdateSettings(patch);
      return true;
    } catch (err) {
      onShowToast?.(getSettingsErrorMsg(err, fallbackMsg));
      return false;
    }
  };

  const saveKeys = async () => {
    if (savingKeys) return;
    const patch: Partial<SoonySettings> = {};
    if (geminiKey.trim()) patch.gemini_api_key = geminiKey.trim();
    if (groqKey.trim()) patch.groq_api_key = groqKey.trim();
    if (openrouterKey.trim()) patch.openrouter_api_key = openrouterKey.trim();
    if (Object.keys(patch).length === 0) return;

    setSavingKeys(true);
    try {
      const ok = await safePatch(patch, "تعذر حفظ مفاتيح الـ API");
      if (ok) {
        setGeminiKey("");
        setGroqKey("");
        setOpenrouterKey("");
        onShowToast?.("تم حفظ مفاتيح الذكاء بأمان ✓");
      }
    } finally {
      setSavingKeys(false);
    }
  };

  const runTest = async () => {
    if (testing) return;
    setTesting(true);
    setTestError("");
    try {
      const data = await apiJson<Record<string, any>>("/keys/test", { method: "POST" });
      setTestResults(data);
    } catch (err) {
      const msg = getSettingsErrorMsg(err, "تعذر اختبار الاتصال بمفاتيح الذكاء");
      setTestError(msg);
      onShowToast?.(msg);
    } finally {
      setTesting(false);
    }
  };

  const saveGmailPassword = async () => {
    if (!gmailAppPw.trim() || savingGmailPw) return;
    setSavingGmailPw(true);
    try {
      const ok = await safePatch({ gmail_app_password: gmailAppPw.trim() }, "تعذر حفظ كلمة مرور Gmail");
      if (ok) {
        setGmailAppPw("");
        onShowToast?.("تم حفظ كلمة مرور Gmail ✓");
      }
    } finally {
      setSavingGmailPw(false);
    }
  };

  const handleConnectAccount = async (acct: ConnectedAccount, draft: Record<string, string>) => {
    if (acctBusy) return;
    setAcctBusy(acct.provider);
    setAcctMsg((m) => ({ ...m, [acct.provider]: "جاري الحفظ والتشفير..." }));
    try {
      const d = await apiJson<{ ok?: boolean; error?: string }>("/accounts/connect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider: acct.provider, creds: draft }),
      });
      if (d?.ok) {
        setAcctMsg((m) => ({ ...m, [acct.provider]: "تم الربط والتشفير بنجاح ✓" }));
        setAcctDrafts((prev) => ({ ...prev, [acct.provider]: {} }));
        onShowToast?.(`تم ربط حساب ${acct.display_name} ✓`);
        await loadAccounts();
        await onRefresh();
      } else {
        const msg = d?.error || "تعذر حفظ بيانات الحساب";
        setAcctMsg((m) => ({ ...m, [acct.provider]: msg }));
        onShowToast?.(msg);
      }
    } catch (err) {
      const msg = getSettingsErrorMsg(err, "تعذر ربط الحساب الآن");
      setAcctMsg((m) => ({ ...m, [acct.provider]: msg }));
      onShowToast?.(msg);
    } finally {
      setAcctBusy("");
    }
  };

  const handleTestAccount = async (acct: ConnectedAccount) => {
    if (acctBusy) return;
    setAcctBusy(acct.provider);
    setAcctMsg((m) => ({ ...m, [acct.provider]: "جاري اختبار الاتصال..." }));
    try {
      const d = await apiJson<{ ok?: boolean; detail?: string; error?: string }>(`/accounts/${acct.provider}/test`, {
        method: "POST",
      });
      const msg = d?.ok ? `✓ ${d.detail || "متصل"}` : `تعذر التحقق: ${d?.detail || d?.error || ""}`;
      setAcctMsg((m) => ({ ...m, [acct.provider]: msg }));
      onShowToast?.(msg);
      await loadAccounts();
    } catch (err) {
      const msg = getSettingsErrorMsg(err, "تعذر اختبار الحساب");
      setAcctMsg((m) => ({ ...m, [acct.provider]: msg }));
      onShowToast?.(msg);
    } finally {
      setAcctBusy("");
    }
  };

  const handleOpenBrowserLogin = async (acct: ConnectedAccount) => {
    if (acctBusy) return;
    setAcctBusy(acct.provider);
    setAcctMsg((m) => ({ ...m, [acct.provider]: "جاري فتح متصفح سوني الدائم..." }));
    try {
      const d = await apiJson<{ ok?: boolean; message?: string; error?: string }>(
        `/accounts/${acct.provider}/open-login`,
        { method: "POST" }
      );
      const msg = d?.ok ? d.message || "تم فتح المتصفح ✓" : d?.error || "تعذر فتح المتصفح";
      setAcctMsg((m) => ({ ...m, [acct.provider]: msg }));
      onShowToast?.(msg);
      await loadAccounts();
    } catch (err) {
      const msg = getSettingsErrorMsg(err, "تعذر فتح المتصفح");
      setAcctMsg((m) => ({ ...m, [acct.provider]: msg }));
      onShowToast?.(msg);
    } finally {
      setAcctBusy("");
    }
  };

  const handleDisconnectAccount = async (acct: ConnectedAccount) => {
    if (acctBusy) return;
    setAcctBusy(acct.provider);
    try {
      await apiJson(`/accounts/${acct.provider}`, { method: "DELETE" });
      setConfirmDisconnect(null);
      setAcctMsg((m) => ({ ...m, [acct.provider]: "تم فصل الحساب" }));
      onShowToast?.(`تم فصل حساب ${acct.display_name}`);
      await loadAccounts();
      await onRefresh();
    } catch (err) {
      onShowToast?.(getSettingsErrorMsg(err, "تعذر فصل الحساب الآن"));
    } finally {
      setAcctBusy("");
    }
  };

  return (
    <>
      {showAiKeys && (
        <section className={`p-5 rounded-[22px] border space-y-4 ${cardCls}`}>
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 font-extrabold text-sm">
              <Key className="w-4 h-4 text-accent" aria-hidden="true" />
              الذكاء ومفاتيح الـ API وربط Gmail
            </div>
            <button
              type="button"
              onClick={() => void runTest()}
              disabled={testing}
              className="px-3.5 py-1.5 rounded-xl border pill-accent text-xs font-bold hover:brightness-110 disabled:opacity-50"
            >
              {testing ? "جاري الفحص..." : "اختبار الاتصال"}
            </button>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
            <div>
              <label className="block font-semibold mb-1">
                Google Gemini API Key{" "}
                {settings.gemini_api_key_configured && (
                  <span className="text-emerald-400">({settings.gemini_api_key}) ✓</span>
                )}
              </label>
              <input
                type="password"
                value={geminiKey}
                disabled={savingKeys}
                onChange={(e) => setGeminiKey(e.target.value)}
                placeholder="الصق مفتاح Google AI Studio هنا..."
                className={`w-full px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
              />
            </div>

            <div>
              <label className="block font-semibold mb-1">
                Groq API Key{" "}
                {settings.groq_api_key_configured && (
                  <span className="text-emerald-400">({settings.groq_api_key}) ✓</span>
                )}
              </label>
              <input
                type="password"
                value={groqKey}
                disabled={savingKeys}
                onChange={(e) => setGroqKey(e.target.value)}
                placeholder="gsk_..."
                className={`w-full px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
              />
            </div>

            <div>
              <label className="block font-semibold mb-1">
                OpenRouter API Key{" "}
                {settings.openrouter_api_key_configured && (
                  <span className="text-emerald-400">({settings.openrouter_api_key}) ✓</span>
                )}
              </label>
              <input
                type="password"
                value={openrouterKey}
                disabled={savingKeys}
                onChange={(e) => setOpenrouterKey(e.target.value)}
                placeholder="sk-or-..."
                className={`w-full px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
              />
            </div>

            <div>
              <label className="block font-semibold mb-1">Ollama أوفلاين (يفرغ الرام فوراً keep_alive=0)</label>
              <div className="flex gap-2">
                <input
                  value={settings.ollama_model}
                  onChange={(e) => void safePatch({ ollama_model: e.target.value }, "تعذر تحديث نموذج Ollama")}
                  aria-label="نموذج Ollama المحلي"
                  className={`flex-1 px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
                />
                <button
                  type="button"
                  onClick={() =>
                    void safePatch({ ollama_enabled: !settings.ollama_enabled }, "تعذر تغيير حالة Ollama")
                  }
                  className={`px-3.5 rounded-xl font-bold transition-colors ${
                    settings.ollama_enabled ? "bg-emerald-500 text-white" : "chip-neutral"
                  }`}
                >
                  {settings.ollama_enabled ? "مفعّل" : "معطّل"}
                </button>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <button
              type="button"
              disabled={savingKeys || (!geminiKey.trim() && !groqKey.trim() && !openrouterKey.trim())}
              onClick={() => void saveKeys()}
              title={!geminiKey.trim() && !groqKey.trim() && !openrouterKey.trim() ? "أدخل مفتاح API واحداً على الأقل للحفظ" : "حفظ المفاتيح"}
              className="px-4 py-2 rounded-xl btn-accent text-xs font-bold disabled:opacity-50"
            >
              {savingKeys ? "جاري الحفظ..." : "حفظ المفاتيح"}
            </button>

            {testError && <span className="text-xs text-rose-400 font-bold">{testError}</span>}

            {testResults && (
              <div className="flex flex-wrap gap-2 text-xs">
                {Object.entries(testResults).map(([k, v]) => (
                  <span
                    key={k}
                    className={`px-2.5 py-1 rounded-lg font-bold inline-flex items-center gap-1 ${
                      v.ok ? "bg-emerald-500/20 text-emerald-400" : "bg-rose-500/20 text-rose-400"
                    }`}
                  >
                    <CheckCircle2 className="w-3.5 h-3.5" aria-hidden="true" />
                    {k}: {v.ok ? "متصل" : v.error || v.status}
                  </span>
                ))}
              </div>
            )}
          </div>

          {/* Optional Gmail Awareness */}
          <div className="pt-3 border-t border-current/10 grid grid-cols-1 md:grid-cols-3 gap-3 text-xs items-center">
            <div className="p-2.5 rounded-xl glass-subtle">
              <ToggleSwitch
                checked={Boolean(settings.gmail_enabled)}
                onChange={(v) => void safePatch({ gmail_enabled: v }, "تعذر تحديث وعي Gmail")}
                label="تفعيل وعي Gmail (العناوين فقط)"
              />
            </div>
            <input
              value={settings.gmail_email || ""}
              onChange={(e) => void safePatch({ gmail_email: e.target.value }, "تعذر تحديث بريد Gmail")}
              aria-label="بريد Gmail"
              placeholder="بريد Gmail..."
              className={`px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
            />
            <div className="flex gap-1.5">
              <input
                type="password"
                value={gmailAppPw}
                disabled={savingGmailPw}
                onChange={(e) => setGmailAppPw(e.target.value)}
                aria-label="كلمة مرور تطبيق Gmail"
                placeholder={settings.gmail_app_password_configured ? "App Password ✓" : "App Password..."}
                className={`flex-1 px-3.5 py-2 rounded-xl border outline-none ${inputCls}`}
              />
              <button
                type="button"
                disabled={savingGmailPw || !gmailAppPw.trim()}
                onClick={() => void saveGmailPassword()}
                className="px-3.5 py-2 rounded-xl btn-accent font-bold disabled:opacity-50"
              >
                {savingGmailPw ? "..." : "حفظ"}
              </button>
            </div>
          </div>
        </section>
      )}

      {showAccounts && (
        <section className={`p-5 rounded-[22px] border space-y-4 ${cardCls}`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="flex items-center gap-2 font-extrabold text-sm">
                <Link2 className="w-4 h-4 text-accent" aria-hidden="true" />
                ربط حساباتك وتنفيذ مهام عليها تلقائياً ({accounts.filter((a) => a.connected).length}/
                {accounts.length || 15} متصل)
              </div>
              <p className="text-[11px] opacity-65 mt-0.5">
                كل المفاتيح والرموز بتتخزن محلياً بتشفير Windows DPAPI، وجلسات المتصفح بتتفتح جوه ملف Chrome الدائم لسوني.
              </p>
            </div>
            <button
              type="button"
              disabled={accountsLoading}
              onClick={() => void loadAccounts()}
              aria-label="تحديث الحسابات المربوطة"
              className="px-3 py-1.5 rounded-xl glass-subtle text-xs font-bold flex items-center gap-1.5 hover:opacity-90 disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${accountsLoading ? "animate-spin" : ""}`} aria-hidden="true" />
              تحديث الحسابات
            </button>
          </div>

          {accountsLoading && accounts.length === 0 ? (
            <div className="p-3 rounded-xl glass-subtle text-xs opacity-70 animate-pulse">
              جاري تحميل كتالوج الحسابات المربوطة...
            </div>
          ) : accountsError && accounts.length === 0 ? (
            <div className="p-3.5 rounded-xl border border-rose-500/35 bg-rose-500/10 flex items-center justify-between gap-2 text-xs">
              <span className="text-rose-300 font-bold">{accountsError}</span>
              <button
                type="button"
                onClick={() => void loadAccounts()}
                className="px-3 py-1 rounded-full btn-accent font-bold"
              >
                إعادة المحاولة
              </button>
            </div>
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 text-xs">
              {accounts.map((acct) => {
                const draft = acctDrafts[acct.provider] || {};
                const isBusy = acctBusy === acct.provider;
                return (
                  <div
                    key={acct.provider}
                    className="p-3.5 rounded-2xl glass-subtle border border-current/10 space-y-2.5 flex flex-col justify-between"
                  >
                    <div>
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-extrabold text-sm">{acct.display_name}</span>
                        <span
                          className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${
                            acct.connected
                              ? "bg-emerald-500/15 text-emerald-400 border-emerald-500/35"
                              : "chip-neutral opacity-75"
                          }`}
                        >
                          {acct.status === "browser_linked"
                            ? "جلسة متصفح ✓"
                            : acct.connected
                            ? `متصل ✓ ${acct.account_label ? `(${acct.account_label})` : ""}`
                            : "غير مربوط"}
                        </span>
                      </div>
                      <p className="text-[11px] opacity-70 mt-1">{acct.capabilities_ar}</p>
                    </div>

                    {acct.fields.length > 0 && (
                      <div className="space-y-1.5">
                        {acct.fields.map((f) => {
                          const currentMask = acct.masked_fields?.[f.key] || "";
                          const val = draft[f.key] ?? (!f.secret ? currentMask : "");
                          return (
                            <input
                              key={f.key}
                              type={f.secret ? "password" : "text"}
                              disabled={isBusy}
                              value={val}
                              onChange={(e) =>
                                setAcctDrafts((prev) => ({
                                  ...prev,
                                  [acct.provider]: { ...(prev[acct.provider] || {}), [f.key]: e.target.value },
                                }))
                              }
                              placeholder={
                                f.secret && currentMask
                                  ? `${f.label}: محفوظ (${currentMask})`
                                  : `${f.label} (${f.placeholder})`
                              }
                              className={`w-full px-3 py-1.5 rounded-xl border text-xs outline-none ${inputCls}`}
                            />
                          );
                        })}
                      </div>
                    )}

                    {acctMsg[acct.provider] && (
                      <div className="text-[11px] text-accent font-semibold">{acctMsg[acct.provider]}</div>
                    )}

                    <div className="flex flex-wrap items-center gap-1.5 pt-1">
                      {acct.fields.length > 0 && (
                        <>
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => void handleConnectAccount(acct, draft)}
                            className="px-3 py-1.5 rounded-xl btn-accent font-bold text-[11px] disabled:opacity-50"
                          >
                            {isBusy ? "جاري الربط..." : "ربط وحفظ"}
                          </button>
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => void handleTestAccount(acct)}
                            className="px-3 py-1.5 rounded-xl glass-card border border-current/15 font-bold text-[11px] disabled:opacity-50"
                          >
                            اختبار الاتصال
                          </button>
                        </>
                      )}

                      {acct.login_url && (
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => void handleOpenBrowserLogin(acct)}
                          className="px-3 py-1.5 rounded-xl glass-card border border-current/15 font-bold text-[11px] flex items-center gap-1 disabled:opacity-50"
                        >
                          <ExternalLink className="w-3 h-3" aria-hidden="true" />
                          {acct.fields.length === 0 ? "تسجيل دخول في متصفح سوني" : "فتح في المتصفح"}
                        </button>
                      )}

                      {acct.connected && (
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => setConfirmDisconnect(acct)}
                          aria-label={`فصل حساب ${acct.display_name}`}
                          title="فصل الحساب"
                          className="px-2.5 py-1.5 rounded-xl text-rose-400 hover:bg-rose-500/15 text-[11px] font-bold flex items-center gap-1 disabled:opacity-50"
                        >
                          <Trash2 className="w-3 h-3" aria-hidden="true" />
                          فصل
                        </button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {confirmDisconnect && (
            <div
              role="alertdialog"
              aria-modal="true"
              aria-label={`فصل حساب ${confirmDisconnect.display_name}`}
              className="fixed inset-0 z-50 bg-slate-950/65 backdrop-blur-sm flex items-center justify-center p-4"
            >
              <div className="w-full max-w-sm rounded-[22px] surface-modal border-rose-500/40 p-5 space-y-3 text-xs view-enter">
                <div className="flex items-center gap-2 text-sm font-extrabold text-rose-400">
                  <AlertTriangle className="w-4 h-4 shrink-0" aria-hidden="true" />
                  <span>فصل حساب {confirmDisconnect.display_name}؟</span>
                </div>
                <p className="opacity-85 leading-relaxed">
                  سيتم حذف بيانات الربط المخزنة محلياً لهذا الحساب. يمكنك إعادة ربطه في أي وقت.
                </p>
                <div className="flex justify-end gap-2 font-bold">
                  <button
                    type="button"
                    disabled={Boolean(acctBusy)}
                    onClick={() => setConfirmDisconnect(null)}
                    className="px-3.5 py-1.5 rounded-xl chip-neutral"
                  >
                    إلغاء
                  </button>
                  <button
                    type="button"
                    disabled={Boolean(acctBusy)}
                    onClick={() => void handleDisconnectAccount(confirmDisconnect)}
                    className="px-4 py-1.5 rounded-xl bg-rose-600 hover:bg-rose-700 text-white disabled:opacity-50"
                  >
                    {acctBusy ? "جاري الفصل..." : "تأكيد الفصل"}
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
