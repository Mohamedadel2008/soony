import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  Cloud,
  Database,
  Download,
  GitBranch,
  HardDriveDownload,
  Pause,
  Play,
  RefreshCw,
  Upload,
} from "lucide-react";
import { apiFetch, apiJson, formatArabicNumber } from "../../utils/api";
import type { SoonySettings } from "../../types";
import { getSettingsErrorMsg, triggerFileDownload } from "./settingsHelpers";

interface Props {
  settings: SoonySettings;
  isDark: boolean;
  cardCls: string;
  inputCls: string;
  showCloudAndLearning: boolean;
  showBackup: boolean;
  onRefresh: () => Promise<void>;
  onShowToast?: (msg: string) => void;
}

export function SystemStorageSection({
  settings,
  isDark,
  cardCls,
  inputCls,
  showCloudAndLearning,
  showBackup,
  onRefresh,
  onShowToast,
}: Props) {
  const [cloudStatus, setCloudStatus] = useState<Record<string, any> | null>(null);
  const [cloudProvider, setCloudProvider] = useState("auto");
  const [cloudUrl, setCloudUrl] = useState("");
  const [cloudKey, setCloudKey] = useState("");
  const [cloudRepo, setCloudRepo] = useState("");
  const [cloudMsg, setCloudMsg] = useState("");
  const [syncingCloud, setSyncingCloud] = useState(false);

  const [learningStatus, setLearningStatus] = useState<Record<string, any> | null>(null);
  const [learningBusy, setLearningBusy] = useState(false);
  const [directivesList, setDirectivesList] = useState<any[]>([]);
  const [reposList, setReposList] = useState<any[]>([]);

  const [gitStatus, setGitStatus] = useState<Record<string, any> | null>(null);
  const [gitBusy, setGitBusy] = useState(false);
  const [gitMsg, setGitMsg] = useState("");
  const [refreshingStatus, setRefreshingStatus] = useState(false);

  const [exportingBackup, setExportingBackup] = useState(false);
  const [importingBackup, setImportingBackup] = useState(false);
  const [pendingRestoreFile, setPendingRestoreFile] = useState<File | null>(null);
  const [backupMsg, setBackupMsg] = useState("");
  const fileInputRef = useRef<HTMLInputElement>(null);

  const loadCloudLearningGit = useCallback(async () => {
    try {
      const [cRes, lRes, dRes, rRes, gRes] = await Promise.allSettled([
        apiJson<Record<string, any>>("/cloud-db/status"),
        apiJson<Record<string, any>>("/learning/status"),
        apiJson<{ directives?: any[] }>("/learning/directives?limit=8"),
        apiJson<{ repos?: any[] }>("/learning/repos?limit=8"),
        apiJson<Record<string, any>>("/git/status"),
      ]);
      if (cRes.status === "fulfilled" && cRes.value) {
        const cd = cRes.value;
        setCloudStatus(cd);
        if (cd?.provider && cd.provider !== "unconfigured") setCloudProvider(cd.provider);
        if (cd?.cloud_sync_repo) setCloudRepo(cd.cloud_sync_repo);
      }
      if (lRes.status === "fulfilled" && lRes.value) setLearningStatus(lRes.value);
      if (dRes.status === "fulfilled" && Array.isArray(dRes.value?.directives)) {
        setDirectivesList(dRes.value.directives);
      }
      if (rRes.status === "fulfilled" && Array.isArray(rRes.value?.repos)) {
        setReposList(rRes.value.repos);
      }
      if (gRes.status === "fulfilled" && gRes.value) setGitStatus(gRes.value);
    } catch {
      // Optional in offline unit tests
    }
  }, []);

  useEffect(() => {
    void loadCloudLearningGit();
  }, [loadCloudLearningGit]);

  const handleExportBackup = async () => {
    if (exportingBackup) return;
    setExportingBackup(true);
    setBackupMsg("");
    try {
      const res = await apiFetch("/backup/export");
      if (!res.ok) {
        const errData = (await res.json().catch(() => null)) as { detail?: string; error?: string } | null;
        throw new Error(errData?.detail || errData?.error || `تعذر تصدير النسخة الاحتياطية (رمز ${res.status})`);
      }
      const blob = await res.blob();
      const stamp = new Date().toISOString().slice(0, 10);
      triggerFileDownload(blob, `soony-backup-${stamp}.zip`);
      const msg = "تم تصدير النسخة الاحتياطية الكاملة بنجاح ✓";
      setBackupMsg(msg);
      onShowToast?.(msg);
    } catch (err) {
      const msg = getSettingsErrorMsg(err, "تعذر تصدير النسخة الاحتياطية");
      setBackupMsg(msg);
      onShowToast?.(msg);
    } finally {
      setExportingBackup(false);
    }
  };

  const handleConfirmRestoreBackup = async () => {
    if (!pendingRestoreFile || importingBackup) return;
    setImportingBackup(true);
    setBackupMsg("");
    try {
      const formData = new FormData();
      formData.append("file", pendingRestoreFile);
      const res = await apiJson<{ ok?: boolean; message?: string }>("/backup/import", {
        method: "POST",
        body: formData,
      });
      const msg = res?.message || "تمت استعادة النسخة الاحتياطية بنجاح ✓";
      setBackupMsg(msg);
      onShowToast?.(msg);
      setPendingRestoreFile(null);
      await onRefresh();
    } catch (err) {
      const msg = getSettingsErrorMsg(err, "تعذر استعادة النسخة الاحتياطية — تأكد من سلامة الملف");
      setBackupMsg(msg);
      onShowToast?.(msg);
    } finally {
      setImportingBackup(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handleCloudSync = async () => {
    if (syncingCloud) return;
    setSyncingCloud(true);
    try {
      await apiJson("/cloud-db/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          provider: cloudProvider,
          ...(cloudUrl.trim() ? { url: cloudUrl.trim() } : {}),
          ...(cloudKey.trim() ? { key: cloudKey.trim() } : {}),
          ...(cloudRepo.trim() ? { repo: cloudRepo.trim() } : {}),
        }),
      });
      const sd = await apiJson<{ ok?: boolean; pushed?: number; message?: string; status?: string }>(
        "/cloud-db/sync",
        { method: "POST" }
      );
      const msg =
        sd?.message ||
        (sd?.ok ? `تمت المزامنة: مرفوع ${sd.pushed ?? 0}` : sd?.status || "تم الحفظ في الطابور المحلي.");
      setCloudMsg(msg);
      onShowToast?.(msg);
      await loadCloudLearningGit();
    } catch (err) {
      const msg = getSettingsErrorMsg(err, "تعذر الاتصال بالخادم الخلفي.");
      setCloudMsg(msg);
      onShowToast?.(msg);
    } finally {
      setSyncingCloud(false);
    }
  };

  const handleManualStatusRefresh = async () => {
    if (refreshingStatus) return;
    setRefreshingStatus(true);
    try {
      await loadCloudLearningGit();
      onShowToast?.("تم تحديث حالة المزامنة والتعلم الذاتي ✓");
    } finally {
      setRefreshingStatus(false);
    }
  };

  const handleLearningAction = async (action: "start" | "stop" | "pause" | "resume") => {
    if (learningBusy) return;
    setLearningBusy(true);
    try {
      await apiJson(`/learning/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: action === "start" ? JSON.stringify({ force: true }) : undefined,
      });
      await loadCloudLearningGit();
      const labels: Record<typeof action, string> = {
        start: "تم تشغيل جلسة التعلم الذاتي ✓",
        stop: "تم إيقاف جلسة التعلم مؤقتاً",
        pause: "تم إيقاف الميزانية مؤقتاً",
        resume: "تم استئناف التعلم الذاتي ✓",
      };
      onShowToast?.(labels[action]);
    } catch (err) {
      onShowToast?.(getSettingsErrorMsg(err, "تعذر تحديث حالة التعلم الذاتي"));
    } finally {
      setLearningBusy(false);
    }
  };

  const handleGitSync = async () => {
    if (gitBusy) return;
    setGitBusy(true);
    try {
      const d = await apiJson<{ message?: string }>("/git/sync", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: "chore(soony): sync updates" }),
      });
      setGitMsg(d?.message || "تمت المزامنة ✓");
      onShowToast?.(d?.message || "تمت مزامنة المستودع ✓");
      await loadCloudLearningGit();
    } catch (err) {
      const msg = getSettingsErrorMsg(err, "تعذر فحص أو مزامنة Git.");
      setGitMsg(msg);
      onShowToast?.(msg);
    } finally {
      setGitBusy(false);
    }
  };

  const subCardCls = isDark ? "border-white/10 bg-black/20" : "border-slate-200 bg-white/60";

  return (
    <>
      {/* Full Database Backup Export & Import (#50) */}
      {showBackup && (
        <section className={`p-5 rounded-[22px] border space-y-3.5 ${cardCls}`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="flex items-center gap-2 font-extrabold text-sm">
                <HardDriveDownload className="w-4 h-4 text-accent" aria-hidden="true" />
                النسخ الاحتياطي واستعادة قاعدة البيانات والإعدادات
              </div>
              <p className="text-[11px] opacity-65 mt-0.5">
                احفظ نسخة كاملة مضغوطة (.zip) تحتوي على قاعدة البيانات وإعداداتك أو استعدها بأمان عند الحاجة
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 text-xs">
            <button
              type="button"
              disabled={exportingBackup || importingBackup}
              onClick={() => void handleExportBackup()}
              className="px-4 py-2 rounded-full btn-accent font-extrabold inline-flex items-center gap-1.5 disabled:opacity-50"
            >
              <Download className="w-3.5 h-3.5" aria-hidden="true" />
              {exportingBackup ? "جاري إنشاء النسخة..." : "تصدير نسخة احتياطية كاملة"}
            </button>

            <input
              ref={fileInputRef}
              type="file"
              accept=".zip,application/zip"
              aria-label="اختيار ملف نسخة احتياطية للاستعادة"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0] || null;
                if (file) setPendingRestoreFile(file);
              }}
            />
            <button
              type="button"
              disabled={importingBackup || exportingBackup}
              onClick={() => fileInputRef.current?.click()}
              className="px-4 py-2 rounded-full chip-neutral font-bold inline-flex items-center gap-1.5 disabled:opacity-50"
            >
              <Upload className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
              {importingBackup ? "جاري الاستعادة..." : "استعادة نسخة احتياطية"}
            </button>

            {backupMsg && <span className="text-[11px] font-semibold opacity-85">{backupMsg}</span>}
          </div>

          {pendingRestoreFile && (
            <div
              role="alertdialog"
              aria-modal="true"
              aria-label="تأكيد استعادة النسخة الاحتياطية"
              className="fixed inset-0 z-50 bg-slate-950/70 backdrop-blur-sm flex items-center justify-center p-4"
            >
              <div className="w-full max-w-md rounded-[22px] surface-modal border-amber-500/45 p-5 space-y-3 text-xs view-enter">
                <div className="flex items-center gap-2 text-amber-400 font-extrabold text-sm">
                  <AlertTriangle className="w-5 h-5 shrink-0" aria-hidden="true" />
                  <span>تحذير استبدال البيانات عند الاستعادة</span>
                </div>
                <p className="leading-relaxed opacity-90">
                  استعادة النسخة الاحتياطية من الملف <strong dir="ltr">{pendingRestoreFile.name}</strong> ستقوم
                  باستبدال قاعدة البيانات الحالية والإعدادات المحفوظة بالكامل. تأكد أنك احتفظت بنسخة من بياناتك الحالية
                  قبل المتابعة.
                </p>
                <div className="flex justify-end gap-2 pt-1 font-bold">
                  <button
                    type="button"
                    disabled={importingBackup}
                    onClick={() => {
                      setPendingRestoreFile(null);
                      if (fileInputRef.current) fileInputRef.current.value = "";
                    }}
                    className="px-3.5 py-1.5 rounded-xl chip-neutral"
                  >
                    إلغاء
                  </button>
                  <button
                    type="button"
                    disabled={importingBackup}
                    onClick={() => void handleConfirmRestoreBackup()}
                    className="px-4 py-1.5 rounded-xl bg-amber-500 hover:bg-amber-600 text-slate-950 font-extrabold disabled:opacity-50"
                  >
                    {importingBackup ? "جاري الاستعادة..." : "تأكيد الاستعادة والاستبدال"}
                  </button>
                </div>
              </div>
            </div>
          )}
        </section>
      )}

      {/* Unified Cloud DB, Self-Learning & GitHub Sync */}
      {showCloudAndLearning && (
        <section className={`${cardCls} p-6 space-y-5`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 font-extrabold text-sm">
              <Database className="w-4 h-4 text-accent" aria-hidden="true" />
              قاعدة البيانات الموحدة الأونلاين + التعلم الذاتي من GitHub (60+ دقيقة يومياً)
            </div>
            <button
              type="button"
              disabled={refreshingStatus}
              onClick={() => void handleManualStatusRefresh()}
              className="px-3 py-1 rounded-full chip-neutral text-[11px] font-bold inline-flex items-center gap-1 disabled:opacity-50"
            >
              <RefreshCw className={`w-3 h-3 ${refreshingStatus ? "animate-spin" : ""}`} aria-hidden="true" />
              تحديث الحالة
            </button>
          </div>

          {/* 1. Unified Central Online DB Sync */}
          <div className={`p-4 rounded-2xl border space-y-3 ${subCardCls}`}>
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-bold">
              <span className="inline-flex items-center gap-1.5">
                <Cloud className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
                ربط كل نسخ Soony بقاعدة بيانات سحابية واحدة
              </span>
              <span className="text-[11px] opacity-75">
                معرّف النسخة: {cloudStatus?.device_id || "محلي"} · في طابور Outbox:{" "}
                {formatArabicNumber(cloudStatus?.pending_count ?? 0)} · مرفوع:{" "}
                {formatArabicNumber(cloudStatus?.synced_count ?? 0)}
              </span>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 text-xs">
              <select
                value={cloudProvider}
                onChange={(e) => setCloudProvider(e.target.value)}
                className={`rounded-xl px-3 py-2 border ${inputCls}`}
                aria-label="نوع قاعدة البيانات السحابية"
              >
                <option value="auto">تلقائي (Supabase / PostgreSQL / HTTPS / GitHub)</option>
                <option value="supabase">Supabase PostgREST</option>
                <option value="postgres">PostgreSQL URI (Neon / RDS)</option>
                <option value="http">HTTPS JSON Sync Hub</option>
                <option value="github">GitHub Sync Repository</option>
              </select>
              <input
                type="text"
                value={cloudUrl}
                onChange={(e) => setCloudUrl(e.target.value)}
                aria-label="رابط قاعدة البيانات السحابية"
                placeholder={settings.cloud_db_url || "https://xxxx.supabase.co أو postgresql://..."}
                dir="ltr"
                className={`rounded-xl px-3 py-2 border ${inputCls}`}
              />
              <input
                type="password"
                value={cloudKey}
                onChange={(e) => setCloudKey(e.target.value)}
                aria-label="مفتاح قاعدة البيانات السحابية"
                placeholder={
                  settings.cloud_db_key_configured
                    ? "مفتاح API / Anon Key محفوظ (اتركه أو حدّثه)"
                    : "Supabase Anon/Service Key أو Sync Bearer"
                }
                dir="ltr"
                className={`rounded-xl px-3 py-2 border ${inputCls}`}
              />
              <input
                type="text"
                value={cloudRepo}
                onChange={(e) => setCloudRepo(e.target.value)}
                aria-label="مستودع مزامنة GitHub"
                placeholder="owner/soony-sync-brain (اختياري لمزامنة GitHub)"
                dir="ltr"
                className={`rounded-xl px-3 py-2 border ${inputCls}`}
              />
            </div>
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button
                type="button"
                disabled={syncingCloud}
                onClick={() => void handleCloudSync()}
                className="px-4 py-1.5 rounded-full btn-accent text-xs font-extrabold inline-flex items-center gap-1.5 disabled:opacity-50"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${syncingCloud ? "animate-spin" : ""}`} aria-hidden="true" />
                {syncingCloud ? "جاري المزامنة..." : "حفظ ومزامنة قاعدة البيانات الآن"}
              </button>
              {cloudMsg && <span className="text-[11px] opacity-80">{cloudMsg}</span>}
            </div>
          </div>

          {/* 2. Autonomous Self-Learning & Budget Cap */}
          <div className={`p-4 rounded-2xl border space-y-3 ${subCardCls}`}>
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-bold">
              <span className="inline-flex items-center gap-1.5">
                <BookOpen className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
                التعلم الذاتي والتصفح التلقائي لـ GitHub (ساعة فأكثر يومياً)
              </span>
              <span className="text-[11px] opacity-80">
                اليوم: {formatArabicNumber(learningStatus?.active_minutes ?? 0)} /{" "}
                {formatArabicNumber(learningStatus?.target_minutes ?? 60)} دقيقة (
                {formatArabicNumber(learningStatus?.progress_pct ?? 0)}%)
              </span>
            </div>
            <div className="w-full h-2 rounded-full bg-white/10 overflow-hidden">
              <div
                className="h-full bg-[#FF4500] transition-all"
                style={{ width: `${Math.min(100, Number(learningStatus?.progress_pct || 0))}%` }}
              />
            </div>

            {typeof learningStatus?.daily_requests === "number" && (
              <div className="text-[11px] opacity-75 flex flex-wrap items-center gap-2">
                <span>
                  الاستهلاك اليومي: {formatArabicNumber(learningStatus.daily_requests)} /{" "}
                  {formatArabicNumber(learningStatus.max_daily_requests ?? 60)} طلب
                </span>
                {typeof learningStatus.daily_tokens === "number" && (
                  <span>
                    · التوكنز: {formatArabicNumber(learningStatus.daily_tokens)} /{" "}
                    {formatArabicNumber(learningStatus.max_daily_tokens ?? 200000)}
                  </span>
                )}
                {learningStatus.paused && (
                  <span className="px-2 py-0.5 rounded-full bg-amber-500/20 text-amber-300 font-bold">
                    متوقف مؤقتاً ({learningStatus.paused_reason || "يدوي"})
                  </span>
                )}
              </div>
            )}

            <div className="flex flex-wrap items-center gap-2 text-xs">
              <button
                type="button"
                disabled={learningBusy}
                onClick={() => void handleLearningAction(learningStatus?.running ? "stop" : "start")}
                className="px-4 py-1.5 rounded-full chip-neutral font-bold hover:opacity-90 disabled:opacity-50"
              >
                {learningStatus?.running ? "إيقاف جلسة التعلم مؤقتاً" : "تشغيل جلسة تصفح وتعلم GitHub الآن"}
              </button>

              {learningStatus?.paused ? (
                <button
                  type="button"
                  disabled={learningBusy}
                  onClick={() => void handleLearningAction("resume")}
                  className="px-3 py-1.5 rounded-full pill-accent border font-bold inline-flex items-center gap-1 disabled:opacity-50"
                >
                  <Play className="w-3 h-3" aria-hidden="true" />
                  استئناف التعلم
                </button>
              ) : (
                <button
                  type="button"
                  disabled={learningBusy}
                  onClick={() => void handleLearningAction("pause")}
                  className="px-3 py-1.5 rounded-full chip-neutral font-bold inline-flex items-center gap-1 disabled:opacity-50"
                >
                  <Pause className="w-3 h-3" aria-hidden="true" />
                  إيقاف مؤقت للميزانية
                </button>
              )}

              <span className="text-[11px] opacity-75">
                مستودعات محمّلة: {learningStatus?.total_learned_repos ?? reposList.length} · تعليمات ذاتية:{" "}
                {learningStatus?.total_directives ?? directivesList.length}
              </span>
            </div>

            {directivesList.length > 0 && (
              <div className="text-[11px] space-y-1 opacity-80 max-h-24 overflow-y-auto pt-1">
                {directivesList.slice(0, 4).map((d) => (
                  <div key={d.id} className="truncate">
                    • {d.directive || d.directive_text || d.title}
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* 3. GitHub Repo `soony` Sync */}
          <div className={`p-4 rounded-2xl border space-y-2 ${subCardCls}`}>
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-bold">
              <span className="inline-flex items-center gap-1.5">
                <GitBranch className="w-3.5 h-3.5 text-accent" aria-hidden="true" />
                مستودع المشروع `soony` على GitHub
              </span>
              <span className="text-[11px] opacity-75" dir="ltr">
                {gitStatus?.initialized ? `${gitStatus.branch || "main"} · dirty: ${gitStatus.dirty_count ?? 0}` : "Git المحلي"}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <button
                type="button"
                disabled={gitBusy}
                onClick={() => void handleGitSync()}
                className="px-4 py-1.5 rounded-full chip-neutral font-bold hover:opacity-90 disabled:opacity-50"
              >
                {gitBusy ? "جاري المزامنة..." : "حفظ ورفع آخر تعديل إلى GitHub"}
              </button>
              {gitMsg && <span className="text-[11px] opacity-80">{gitMsg}</span>}
            </div>
          </div>
        </section>
      )}
    </>
  );
}
