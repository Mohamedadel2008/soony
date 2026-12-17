import { useCallback, useEffect, useState } from "react";
import { apiJson, formatArabicTime } from "../utils/api";
import { isDarkTheme, isVoidTheme, type NavTab } from "./Sidebar";
import type {
  AgentClarification,
  AgentLastResult,
  AgentPlanState,
  ConnectionState,
  OutputDocumentEntry,
  SoonyPhase,
  SoonySettings,
  SystemHealth,
  TtsLipState,
  WorkspaceAffordanceState,
} from "../types";
import { OrbHeroCard } from "./home/OrbHeroCard";
import { QuickActionCard } from "./home/QuickActionCard";
import { StatusMetricsGrid } from "./home/StatusMetricsGrid";
import { getHomeErrorMessage, resolveHomeInputClass } from "./home/homeHelpers";

interface Props {
  settings: SoonySettings | null;
  health: SystemHealth | null;
  phase: SoonyPhase;
  phaseDetail: string;
  micLevel: number;
  lipSync?: TtsLipState;
  audioDevices: { input_name: string; output_name: string };
  connectionState?: ConnectionState;
  isOnline?: boolean;
  agentPlan?: AgentPlanState | null;
  agentStepText?: string;
  agentCurrentStep?: number;
  agentLastResult?: AgentLastResult | null;
  agentClarification?: AgentClarification | null;
  onWake: () => void;
  onCancel: () => void;
  onCancelAgent?: () => void;
  onDismissAgentResult?: () => void;
  onRespondClarification?: (reply: string) => void;
  onUpdateSettings: (patch: Partial<SoonySettings>) => Promise<void>;
  onRefreshHealth: () => Promise<void>;
  onRetryConnection?: () => void;
  onRunAgent: (goal: string) => Promise<void>;
  onQuickPrompt?: (prompt: string) => void;
  onNavigateTab?: (tab: NavTab) => void;
  onShowToast?: (msg: string) => void;
}

export function HomeView({
  settings,
  health,
  phase,
  phaseDetail,
  micLevel,
  lipSync,
  audioDevices,
  connectionState,
  isOnline,
  agentPlan = null,
  agentStepText = "",
  agentCurrentStep = 0,
  agentLastResult = null,
  agentClarification = null,
  onWake,
  onCancel,
  onCancelAgent,
  onDismissAgentResult,
  onRespondClarification,
  onUpdateSettings,
  onRefreshHealth,
  onRetryConnection,
  onRunAgent,
  onQuickPrompt,
  onNavigateTab,
  onShowToast,
}: Props) {
  const [affordance, setAffordance] = useState<WorkspaceAffordanceState | null>(null);
  const [recentDocs, setRecentDocs] = useState<OutputDocumentEntry[]>([]);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<Date>(() => new Date());
  const [nowClock, setNowClock] = useState<string>(() => formatArabicTime());
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const loadAffordances = useCallback(async () => {
    try {
      const d = await apiJson<WorkspaceAffordanceState>("/affordances/current");
      if (Array.isArray(d?.suggestions)) {
        setAffordance(d);
      }
      setLastUpdatedAt(new Date());
      setLoadError(null);
    } catch {
      // Affordances endpoint may be unavailable during early startup or tests
    }
  }, []);

  const loadRecentDocs = useCallback(async () => {
    try {
      const d = await apiJson<{ documents?: OutputDocumentEntry[] } | OutputDocumentEntry[]>(
        "/outputs/documents?limit=4"
      );
      if (Array.isArray(d)) {
        setRecentDocs(d);
      } else if (d && Array.isArray(d.documents)) {
        setRecentDocs(d.documents);
      }
    } catch {
      // Documents endpoint may be unavailable during early startup or mocked tests
    }
  }, []);

  // Pause 30s background polling & clock ticks while tab/window is hidden (#31)
  useEffect(() => {
    void loadAffordances();
    void loadRecentDocs();
    const tick = () => {
      if (typeof document !== "undefined" && document.hidden) return;
      setNowClock(formatArabicTime());
      void loadAffordances();
    };
    const iv = setInterval(tick, 30000);
    const onVisibility = () => {
      if (!document.hidden) {
        setNowClock(formatArabicTime());
        void loadAffordances();
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      clearInterval(iv);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [loadAffordances, loadRecentDocs]);

  const handleManualRefresh = useCallback(async () => {
    if (refreshing) return;
    setRefreshing(true);
    setLoadError(null);
    try {
      await Promise.all([loadAffordances(), loadRecentDocs(), onRefreshHealth()]);
      setLastUpdatedAt(new Date());
      setNowClock(formatArabicTime());
      onShowToast?.("تم تحديث حالة سوني والمقترحات ✓");
    } catch (err) {
      const msg = getHomeErrorMessage(err, "تعذر تحديث البيانات حالياً");
      setLoadError(msg);
      onShowToast?.(msg);
    } finally {
      setRefreshing(false);
    }
  }, [refreshing, loadAffordances, loadRecentDocs, onRefreshHealth, onShowToast]);

  const isDark = isDarkTheme(settings?.theme);
  const isVoid = isVoidTheme(settings?.theme);
  const inputCls = resolveHomeInputClass(isDark, isVoid);
  const lastUpdatedText = formatArabicTime(lastUpdatedAt);

  return (
    <div className="h-full overflow-y-auto px-4 md:px-6 pt-3 pb-6 view-enter" dir="rtl">
      <div className="max-w-5xl mx-auto flex flex-col gap-6 card-stagger">
        <OrbHeroCard
          settings={settings}
          health={health}
          phase={phase}
          phaseDetail={phaseDetail}
          micLevel={micLevel}
          lipSync={lipSync}
          audioDevices={audioDevices}
          isDark={isDark}
          isVoid={isVoid}
          nowClock={nowClock}
          lastUpdatedText={lastUpdatedText}
          refreshing={refreshing}
          onManualRefresh={() => void handleManualRefresh()}
          onWake={onWake}
          onCancel={onCancel}
          onUpdateSettings={onUpdateSettings}
          onRefreshHealth={onRefreshHealth}
          onQuickPrompt={onQuickPrompt}
          onNavigateTab={onNavigateTab}
          onShowToast={onShowToast}
        />

        <QuickActionCard
          inputCls={inputCls}
          agentPlan={agentPlan}
          agentStepText={agentStepText}
          agentCurrentStep={agentCurrentStep}
          agentLastResult={agentLastResult}
          agentClarification={agentClarification}
          affordance={affordance}
          recentDocs={recentDocs}
          onRefreshDocs={loadRecentDocs}
          onRunAgent={onRunAgent}
          onCancelAgent={onCancelAgent}
          onDismissAgentResult={onDismissAgentResult}
          onRespondClarification={onRespondClarification}
          onQuickPrompt={onQuickPrompt}
          onShowToast={onShowToast}
        />

        <StatusMetricsGrid
          settings={settings}
          health={health}
          connectionState={connectionState}
          isOnline={isOnline}
          lastUpdatedText={lastUpdatedText}
          refreshing={refreshing}
          loadError={loadError}
          onManualRefresh={() => void handleManualRefresh()}
          onRetryConnection={onRetryConnection}
          onUpdateSettings={onUpdateSettings}
          onShowToast={onShowToast}
        />
      </div>
    </div>
  );
}

export default HomeView;
