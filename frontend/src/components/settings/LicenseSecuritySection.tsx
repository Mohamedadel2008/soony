import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Copy,
  ExternalLink,
  Globe,
  KeyRound,
  Lock,
  RefreshCw,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import soonyOrbImg from "../../../assets/soony-icon.png";
import { apiFetch, apiJson, copyTextToClipboard, formatArabicNumber, openExternalUrl } from "../../utils/api";
import { isStandardUppercaseDisplay, prepareLicenseCodeInput } from "../LicenseGateOverlay";
import type { AppUpdateInfo, DbStatsSummary, LicenseActivateResult, LicenseStatus } from "../../types";
import { getSettingsErrorMsg } from "./settingsHelpers";

interface Props {
  isDark: boolean;
  cardCls: string;
  inputCls: string;
  licenseStatus?: LicenseStatus | null;
  onRefresh: () => Promise<void>;
  onRefreshLicense?: () => Promise<void> | void;
  onShowToast?: (msg: string) => void;
}

export function LicenseSecuritySection({
  isDark,
  cardCls,
  inputCls,
  licenseStatus,
  onRefresh,
  onRefreshLicense,
  onShowToast,
}: Props) {
  const [appsTotal, setAppsTotal] = useState<number | null>(null);
  const [dbStats, setDbStats] = useState<DbStatsSummary | null>(null);
  const [scanningApps, setScanningApps] = useState(false);

  const [updateInfo, setUpdateInfo] = useState<AppUpdateInfo | null>(null);
  const [checkingUpdates, setCheckingUpdates] = useState(false);
  const [updateError, setUpdateError] = useState("");

  const [localLicense, setLocalLicense] = useState<LicenseStatus | null>(null);
  const [licenseCodeInput, setLicenseCodeInput] = useState("");
  const [activatingLicense, setActivatingLicense] = useState(false);
  const [clearingAdmin, setClearingAdmin] = useState(false);
  const [refreshingLicense, setRefreshingLicense] = useState(false);
  const [licenseFeedback, setLicenseFeedback] = useState<LicenseActivateResult | null>(null);

  const effectiveLicense = localLicense ?? licenseStatus ?? null;

  useEffect(() => {
    if (licenseStatus) {
      setLocalLicense(licenseStatus);
    }
  }, [licenseStatus]);

  const loadLicenseStatus = useCallback(async (throwOnError = false): Promise<boolean> => {
    try {
      const d = await apiJson<LicenseStatus>("/license/status");
      if (d && typeof d === "object" && ("activated" in d || "current_ip" in d || "total_codes" in d)) {
        setLocalLicense(d);
      }
      return true;
    } catch (err) {
      if (throwOnError) throw err;
      return false;
    }
  }, []);

  useEffect(() => {
    void loadLicenseStatus();
  }, [loadLicenseStatus]);

  const handleCheckUpdates = async () => {
    if (checkingUpdates) return;
    setCheckingUpdates(true);
    setUpdateError("");
    try {
      const [updRes] = await Promise.allSettled([
        apiJson<AppUpdateInfo>("/app/check-updates"),
        Promise.resolve(onRefresh()),
      ]);
      if (updRes.status === "fulfilled" && updRes.value) {
        const d = updRes.value;
        setUpdateInfo(d);
        onShowToast?.(
          d.update_available
            ? `أحدث إصدار متاح: v${d.latest_version}`
            : `أنت على أحدث إصدار (v${d.current_version || "1.4.8"})`
        );
      } else if (updRes.status === "rejected") {
        const msg = getSettingsErrorMsg(updRes.reason, "تعذر الاتصال بخادم التحديثات الآن — جرب لاحقاً.");
        setUpdateError(msg);
        onShowToast?.(msg);
      }
    } catch (err) {
      const msg = getSettingsErrorMsg(err, "تعذر الاتصال بخادم التحديثات الآن.");
      setUpdateError(msg);
      onShowToast?.(msg);
    } finally {
      setCheckingUpdates(false);
    }
  };

  const handleScanApps = async () => {
    if (scanningApps) return;
    setScanningApps(true);
    try {
      const [sd, dbd] = await Promise.all([
        apiJson<{ total?: number }>("/apps/scan", { method: "POST" }),
        apiJson<DbStatsSummary>("/db/stats"),
      ]);
      if (typeof sd?.total === "number") setAppsTotal(sd.total);
      setDbStats(dbd);
      onShowToast?.("تم فحص البرامج المثبتة وإحصائيات قاعدة البيانات ✓");
    } catch (err) {
      onShowToast?.(getSettingsErrorMsg(err, "تعذر فحص البرامج المثبتة حالياً"));
    } finally {
      setScanningApps(false);
    }
  };

  const handleCopyWhatsapp = async () => {
    const handle = licenseFeedback?.whatsapp || "@mo7amed3dl";
    await copyTextToClipboard(
      handle,
      onShowToast,
      `تم نسخ حساب واتساب ${handle}`,
      `تعذر النسخ التلقائي — انسخ الحساب يدوياً: ${handle}`
    );
  };

  const handleRefreshLicense = async () => {
    if (refreshingLicense) return;
    setRefreshingLicense(true);
    try {
      await loadLicenseStatus(true);
      await Promise.resolve(onRefreshLicense?.());
      onShowToast?.("تم تحديث حالة التفعيل ✓");
    } catch (err) {
      onShowToast?.(getSettingsErrorMsg(err, "تعذر تحديث حالة التفعيل حالياً"));
    } finally {
      setRefreshingLicense(false);
    }
  };

  const handleActivateLicense = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = prepareLicenseCodeInput(licenseCodeInput);
    if (activatingLicense) return;
    if (cleaned.replace(/\s+/g, "").length < 8) {
      const msg = "أدخل كود تفعيل من 8 حروف أو رموز على الأقل أو كود الأدمن الخاص.";
      setLicenseFeedback({
        ok: false,
        activated: false,
        attempt: effectiveLicense?.mismatch_attempts || 0,
        error_code: "invalid_format",
        message: msg,
      });
      onShowToast?.(msg);
      return;
    }

    setActivatingLicense(true);
    try {
      const res = await apiFetch("/license/activate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: cleaned }),
      });
      const rawData = (await res.json().catch(() => null)) as
        | (LicenseActivateResult & { detail?: string; error?: string })
        | null;
      if (!res.ok) {
        const msg = rawData?.message || rawData?.detail || rawData?.error || `تعذر تفعيل الكود (رمز ${res.status}).`;
        const nextAttempt = rawData?.attempt ?? effectiveLicense?.mismatch_attempts ?? 0;
        const lockedNow = Boolean(rawData?.app_locked || rawData?.locked || res.status === 403 || nextAttempt >= 3);
        setLicenseFeedback({
          ...(rawData || {}),
          ok: false,
          activated: false,
          locked: lockedNow,
          app_locked: lockedNow,
          attempt: nextAttempt,
          whatsapp: rawData?.whatsapp || (lockedNow || nextAttempt >= 2 ? "@mo7amed3dl" : undefined),
          message: msg,
        });
        onShowToast?.(msg);
        await Promise.allSettled([loadLicenseStatus(), Promise.resolve(onRefreshLicense?.())]);
        return;
      }

      if (rawData) {
        setLicenseFeedback(rawData);
        if ((rawData.ok && rawData.activated) || rawData.admin_active) {
          setLicenseCodeInput("");
          onShowToast?.(rawData.message || "تم تفعيل النسخة بنجاح!");
        } else if (rawData.message) {
          onShowToast?.(rawData.message);
        }
      }
      await Promise.allSettled([loadLicenseStatus(), Promise.resolve(onRefreshLicense?.())]);
    } catch (err) {
      const msg = getSettingsErrorMsg(err, "تعذر الاتصال بخدمة التفعيل المحلية.");
      setLicenseFeedback({
        ok: false,
        activated: false,
        attempt: effectiveLicense?.mismatch_attempts || 0,
        message: msg,
      });
      onShowToast?.(msg);
    } finally {
      setActivatingLicense(false);
    }
  };

  const handleClearAdminCode = async () => {
    if (clearingAdmin) return;
    setClearingAdmin(true);
    try {
      const res = await apiFetch("/license/admin/clear", { method: "POST" });
      const data = (await res.json().catch(() => null)) as
        | (LicenseStatus & { detail?: string; error?: string; message?: string })
        | null;
      if (!res.ok) {
        const msg = data?.message || data?.detail || data?.error || `تعذر مسح كود الأدمن (رمز ${res.status}).`;
        onShowToast?.(msg);
        return;
      }
      setLicenseCodeInput("");
      setLicenseFeedback(null);
      if (data && typeof data === "object" && ("needs_activation" in data || "admin_active" in data || "activated" in data)) {
        setLocalLicense(data);
      } else {
        await loadLicenseStatus();
      }
      await Promise.resolve(onRefreshLicense?.());
      onShowToast?.("تم مسح كود الأدمن من هذا الجهاز فوراً ✓");
    } catch (err) {
      onShowToast?.(getSettingsErrorMsg(err, "تعذر مسح كود الأدمن حالياً"));
    } finally {
      setClearingAdmin(false);
    }
  };

  const adminMinutesLeft = Math.max(1, Math.ceil((effectiveLicense?.admin_remaining_sec ?? 3600) / 60));

  return (
    <section className={`p-8 rounded-[24px] border flex flex-col items-center justify-center text-center gap-4 ${cardCls}`}>
      <div className="relative w-36 h-36 flex items-center justify-center">
        <span aria-hidden="true" className="absolute inset-0 rounded-full border border-[#ff8c24]/18" />
        <span aria-hidden="true" className="absolute inset-4 rounded-full border border-[#ff8c24]/28" />
        <span
          aria-hidden="true"
          className="absolute inset-8 rounded-full"
          style={{ background: "radial-gradient(circle, rgba(255,115,20,0.32) 0%, transparent 72%)" }}
        />
        <img
          src={soonyOrbImg}
          alt=""
          draggable={false}
          className="relative z-10 w-16 h-16 object-contain drop-shadow-[0_0_24px_rgba(255,105,0,0.65)]"
        />
      </div>

      <div className="space-y-1">
        <div className="font-editorial italic font-bold text-3xl tracking-tight">Soony Ai</div>
        <div className="text-xs opacity-70">
          الإصدار {updateInfo?.current_version || effectiveLicense?.version || "1.4.19"} · ويندوز x64
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-center gap-2.5 pt-1 text-xs">
        <button
          type="button"
          disabled={checkingUpdates}
          onClick={() => void handleCheckUpdates()}
          className="px-5 py-2.5 rounded-full btn-accent font-extrabold inline-flex items-center gap-2 shadow disabled:opacity-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${checkingUpdates ? "animate-spin" : ""}`} aria-hidden="true" />
          {checkingUpdates ? "جاري فحص التحديثات..." : "التحقق من التحديثات"}
        </button>
        <button
          type="button"
          disabled={scanningApps}
          onClick={() => void handleScanApps()}
          className="px-4 py-2.5 rounded-full chip-neutral font-bold inline-flex items-center gap-2 hover:opacity-90 disabled:opacity-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 text-accent ${scanningApps ? "animate-spin" : ""}`} aria-hidden="true" />
          {scanningApps ? "جاري فحص البرامج..." : "فحص البرامج المثبتة"}
        </button>
        <span className="px-5 py-2.5 rounded-full chip-neutral font-bold inline-flex items-center gap-2">
          <Globe className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
          مساعد محلي مفتوح المصدر (&lt; 1 جيجابايت)
        </span>
      </div>

      {(updateInfo || updateError) && (
        <div className="w-full max-w-xl p-3.5 rounded-2xl border border-white/15 bg-black/20 flex flex-wrap items-center justify-between gap-2 text-xs text-right">
          {updateInfo ? (
            <>
              <div className="flex items-center gap-2">
                <span
                  className={`px-3 py-1 rounded-full font-extrabold ${
                    updateInfo.update_available
                      ? "bg-amber-500/20 text-amber-300 border border-amber-400/40"
                      : "bg-emerald-500/20 text-emerald-300 border border-emerald-400/40"
                  }`}
                >
                  {updateInfo.update_available ? `أحدث إصدار متاح: v${updateInfo.latest_version}` : "أنت على أحدث إصدار"}
                </span>
                <span className="opacity-80">{updateInfo.message}</span>
              </div>
              {updateInfo.release_url && (
                <a
                  href={updateInfo.release_url}
                  target="_blank"
                  rel="noreferrer"
                  onClick={(e) => {
                    e.preventDefault();
                    void openExternalUrl(updateInfo.release_url, onShowToast);
                  }}
                  className="px-3 py-1.5 rounded-full btn-accent font-bold inline-flex items-center gap-1.5"
                >
                  <ExternalLink className="w-3.5 h-3.5" aria-hidden="true" />
                  صفحة الإصدار على GitHub
                </a>
              )}
            </>
          ) : (
            <span className="text-amber-300 font-semibold">{updateError}</span>
          )}
        </div>
      )}

      {(appsTotal !== null || dbStats) && (
        <div className="flex flex-wrap items-center justify-center gap-2 text-[11px] opacity-80">
          {appsTotal !== null && (
            <span className="px-3 py-1 rounded-full chip-neutral font-bold">
              برامج الجهاز المفهرسة: {formatArabicNumber(appsTotal)}
            </span>
          )}
          {dbStats && (
            <span className="px-3 py-1 rounded-full chip-neutral font-bold">
              محرك FTS5: {dbStats.fts5_enabled ? "مفعل" : "متاح"} · ذاكرة {formatArabicNumber(dbStats.memories ?? 0)}
            </span>
          )}
        </div>
      )}

      {/* License Activation & Status Card */}
      <div
        className={`w-full max-w-2xl p-5 rounded-2xl border text-right space-y-3.5 ${
          isDark ? "border-white/15 bg-black/25" : "border-slate-200 bg-white/75"
        }`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 font-extrabold text-sm">
            {effectiveLicense?.app_locked ? (
              <Lock className="w-4 h-4 text-rose-400" aria-hidden="true" />
            ) : (
              <KeyRound className="w-4 h-4 text-accent" aria-hidden="true" />
            )}
            <span>التفعيل والترخيص · 100 كود سحابي أونلاين · IP واحد لكل كود</span>
          </div>
          <span
            className={`px-3 py-1 rounded-full text-[11px] font-bold border ${
              effectiveLicense?.app_locked
                ? "bg-rose-500/15 border-rose-500/35 text-rose-400"
                : effectiveLicense?.admin_active
                ? "bg-amber-500/15 border-amber-400/40 text-amber-300"
                : effectiveLicense?.activated
                ? "bg-emerald-500/15 border-emerald-500/35 text-emerald-400"
                : "bg-amber-500/15 border-amber-500/35 text-amber-400"
            }`}
          >
            {effectiveLicense?.app_locked
              ? "مقفل (@mo7amed3dl)"
              : effectiveLicense?.admin_active
              ? "وضع الأدمن نشط"
              : effectiveLicense?.activated
              ? "مفعّل على هذا الجهاز ✓"
              : "يحتاج تفعيل"}
          </span>
        </div>

        {effectiveLicense?.admin_active && (
          <div
            data-testid="admin-session-card"
            className={`p-3.5 rounded-xl border flex flex-wrap items-center justify-between gap-3 text-xs ${
              isDark
                ? "bg-amber-500/15 border-amber-400/40 text-amber-100"
                : "bg-amber-50 border-amber-300 text-amber-950"
            }`}
          >
            <div className="space-y-1">
              <div className="flex items-center gap-2 font-extrabold">
                <ShieldCheck className="w-4 h-4 text-amber-400 shrink-0" aria-hidden="true" />
                <span>جلسة الأدمن المؤقتة نشطة على هذا الجهاز</span>
              </div>
              <div className="flex items-center gap-1.5 opacity-90 text-[11px]">
                <Clock className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
                <span>
                  المتبقي قبل المسح التلقائي عند الخمول:{" "}
                  <strong className="font-mono" dir="ltr">
                    {adminMinutesLeft}
                  </strong>{" "}
                  دقيقة (ساعة بدون أوامر)
                </span>
              </div>
            </div>
            <button
              type="button"
              data-testid="clear-admin-code-btn"
              disabled={clearingAdmin}
              onClick={() => void handleClearAdminCode()}
              className="px-4 py-2 rounded-xl bg-rose-500 hover:bg-rose-400 text-white font-extrabold inline-flex items-center gap-1.5 shadow disabled:opacity-50 transition-colors"
            >
              <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
              {clearingAdmin ? "جاري المسح..." : "مسح كود الأدمن الآن"}
            </button>
          </div>
        )}

        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-[11px]">
          <div className="p-2.5 rounded-xl glass-subtle border border-white/10">
            <div className="opacity-65">IP الجهاز الحالي</div>
            <div className="font-mono font-bold mt-0.5" dir="ltr">
              {effectiveLicense?.current_ip || "—"}
            </div>
          </div>
          <div className="p-2.5 rounded-xl glass-subtle border border-white/10">
            <div className="opacity-65">IP المسجّل بالكود</div>
            <div className="font-mono font-bold mt-0.5" dir="ltr">
              {effectiveLicense?.bound_ip || "غير مربوط"}
            </div>
          </div>
          <div className="p-2.5 rounded-xl glass-subtle border border-white/10">
            <div className="opacity-65">الكود النشط</div>
            <div className="font-mono font-bold mt-0.5" dir="ltr">
              {effectiveLicense?.activated_code || "—"}
            </div>
          </div>
          <div className="p-2.5 rounded-xl glass-subtle border border-white/10">
            <div className="opacity-65">محاولات المخالفة</div>
            <div className="font-mono font-bold mt-0.5" dir="ltr">
              {effectiveLicense?.mismatch_attempts ?? 0} / 3 ({effectiveLicense?.total_codes ?? 100} كود)
            </div>
          </div>
        </div>

        <div className="text-[11px] opacity-85 flex flex-wrap items-center gap-x-4 gap-y-1" dir="rtl" data-testid="license-codes-telemetry">
          <span className="font-bold text-accent">100 كود سحابي أونلاين · IP واحد لكل كود</span>
          <span>إجمالي الأكواد: {formatArabicNumber(effectiveLicense?.total_codes ?? 100)}</span>
          <span>أونلاين سحابي: {formatArabicNumber(effectiveLicense?.online_codes ?? 100)}</span>
          <span>محلي: {formatArabicNumber(effectiveLicense?.standard_codes ?? 0)}</span>
        </div>

        <form onSubmit={(e) => void handleActivateLicense(e)} className="flex flex-wrap items-center gap-2 text-xs">
          <input
            value={licenseCodeInput}
            disabled={activatingLicense}
            onChange={(e) => setLicenseCodeInput(prepareLicenseCodeInput(e.target.value))}
            maxLength={24}
            dir={licenseCodeInput ? "ltr" : "rtl"}
            spellCheck={false}
            autoComplete="off"
            aria-label="كود التفعيل اليدوي"
            placeholder="أدخل كود التفعيل (8 رموز) أو كود الأدمن الخاص"
            className={`flex-1 min-w-[200px] px-3.5 py-2 rounded-xl border outline-none ${
              !licenseCodeInput
                ? "tracking-normal normal-case font-medium"
                : isStandardUppercaseDisplay(licenseCodeInput)
                ? "font-mono font-bold tracking-widest uppercase"
                : "font-mono font-bold tracking-normal normal-case"
            } ${inputCls}`}
          />
          <button
            type="submit"
            disabled={activatingLicense}
            className="px-5 py-2 rounded-xl btn-accent font-extrabold inline-flex items-center gap-1.5 disabled:opacity-50"
          >
            <KeyRound className="w-3.5 h-3.5" aria-hidden="true" />
            {activatingLicense ? "جاري التفعيل..." : "تفعيل النسخة"}
          </button>
          <button
            type="button"
            disabled={refreshingLicense}
            onClick={() => void handleRefreshLicense()}
            className="px-4 py-2 rounded-xl chip-neutral font-bold inline-flex items-center gap-1.5 disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${refreshingLicense ? "animate-spin" : ""}`} aria-hidden="true" />
            تحديث حالة التفعيل
          </button>
        </form>

        {(effectiveLicense?.app_locked || licenseFeedback?.app_locked || licenseFeedback?.locked || (licenseFeedback?.attempt ?? 0) >= 3) && (
          <div role="alert" className="p-3 rounded-xl border bg-rose-500/15 border-rose-500/35 text-rose-300 text-xs font-bold space-y-1">
            <div>تم قفل التطبيق نهائياً بعد 3 محاولات مخالفة. تواصل مع @mo7amed3dl.</div>
            {licenseFeedback?.message && <div className="font-normal opacity-95">{licenseFeedback.message}</div>}
          </div>
        )}

        {licenseFeedback && !(licenseFeedback.app_locked || licenseFeedback.locked || (licenseFeedback.attempt ?? 0) >= 3) && (
          <div
            className={`p-3 rounded-xl border text-xs flex items-start gap-2 ${
              licenseFeedback.ok && licenseFeedback.activated
                ? "bg-emerald-500/15 border-emerald-500/35 text-emerald-300"
                : licenseFeedback.error_code === "contact_author" || (licenseFeedback.attempt ?? 0) >= 2
                ? "bg-orange-500/15 border-orange-500/40 text-orange-200"
                : "bg-amber-500/15 border-amber-500/35 text-amber-200"
            }`}
          >
            {licenseFeedback.ok ? (
              <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
            ) : (
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" aria-hidden="true" />
            )}
            <div className="space-y-0.5">
              {!licenseFeedback.ok && (licenseFeedback.error_code === "ip_mismatch" || licenseFeedback.attempt === 1) && (
                <div className="font-extrabold">تحذير المحاولة 1 / 3 — اختلاف عنوان IP</div>
              )}
              {!licenseFeedback.ok && (licenseFeedback.error_code === "contact_author" || (licenseFeedback.attempt ?? 0) === 2) && (
                <div className="font-extrabold">تحذير المحاولة 2 / 3 — ابعت اسكرين شوت لـ @mo7amed3dl</div>
              )}
              <div>{licenseFeedback.message}</div>
              {(licenseFeedback.whatsapp || (licenseFeedback.attempt ?? 0) >= 2) && (
                <div className="opacity-85">
                  واتساب الدعم للمراجعة:{" "}
                  <span className="font-mono font-bold" dir="ltr">
                    {licenseFeedback.whatsapp || "@mo7amed3dl"}
                  </span>
                </div>
              )}
            </div>
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-white/10 text-[11px]">
          <span className="opacity-75">
            الدعم وتفعيل الأكواد عبر واتساب:{" "}
            <span className="font-mono font-bold text-accent" dir="ltr">
              {licenseFeedback?.whatsapp || "@mo7amed3dl"}
            </span>
          </span>
          <button
            type="button"
            onClick={() => void handleCopyWhatsapp()}
            className="px-3 py-1 rounded-lg chip-neutral font-bold inline-flex items-center gap-1.5"
          >
            <Copy className="w-3 h-3" aria-hidden="true" />
            نسخ حساب واتساب @mo7amed3dl
          </button>
        </div>
      </div>

      <p className="text-[11px] opacity-55 max-w-md pt-1">
        حول التطبيق · كل بياناتك وذاكرتك محفوظة محلياً بأمان
      </p>
    </section>
  );
}
