import { useCallback, useEffect, useRef, useState } from "react";
import type {
  AgentClarification,
  AgentLastResult,
  AgentPlanState,
  ChatMessage,
  ChatSession,
  ConnectionState,
  FocusMode,
  LogEntry,
  ModeBriefing,
  SoonyPhase,
  SoonySettings,
  SystemHealth,
  TtsLipState,
} from "../types";
import {
  apiFetch,
  apiJson,
  getApiBase,
  getApiToken,
  getWsBase,
  withTokenQuery,
  type RuntimeApiConfig,
} from "../utils/api";

export const API_BASE = getApiBase();
export { apiFetch, apiJson, getApiBase, getApiToken, getWsBase, withTokenQuery };
export type { ConnectionState, FocusMode };

export interface UpdateSettingsOptions {
  confirmAutonomous?: boolean;
}

declare global {
  interface Window {
    soonyDesktop?: {
      getRuntimeConfig?: () => RuntimeApiConfig;
      minimize: () => void;
      maximizeToggle: () => void;
      closeToTray: () => void;
      openDashboard: () => void;
      openSilentAsk: () => void;
      hideSilentAsk: () => void;
      openCrop: () => void;
      hideCrop: () => void;
      showConfirm: (payload: unknown) => void;
      hideConfirm: () => void;
      setOrbPosition: (x: number, y: number) => void;
      resizeOrb?: (width: number, height: number) => void;
      hideOrb?: () => void;
      showOrb?: () => void;
      syncPhase: (phase: string) => void;
      syncSettings: (settings: SoonySettings) => void;
      notifyReminder: (title: string) => void;
      openPath: (targetPath: string) => void;
      showInFolder: (targetPath: string) => void;
      openExternal?: (url: string) => void;
      quitApp: () => void;
    };
  }
}

export type StoreMode = "full" | "overlay" | "confirm";

const WS_BACKOFF_MS = [1000, 2000, 4000, 8000, 15000, 30000];
const HEALTH_POLL_INTERVAL_MS = 20000;

function extractErrMessage(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message.trim()) return err.message.trim();
  return fallback;
}

function isHealthPatchEqual(
  prev: SystemHealth | null,
  patch: Record<string, unknown> | null | undefined
): boolean {
  if (!prev || !patch || typeof patch !== "object") return false;
  const prevRec = prev as unknown as Record<string, unknown>;
  for (const key of Object.keys(patch)) {
    const nextVal = patch[key];
    const prevVal = prevRec[key];
    if (nextVal === prevVal) continue;
    if (
      nextVal &&
      prevVal &&
      typeof nextVal === "object" &&
      typeof prevVal === "object" &&
      !Array.isArray(nextVal) &&
      !Array.isArray(prevVal)
    ) {
      const nObj = nextVal as Record<string, unknown>;
      const pObj = prevVal as Record<string, unknown>;
      const nKeys = Object.keys(nObj);
      if (nKeys.length !== Object.keys(pObj).length) return false;
      for (const k of nKeys) {
        if (nObj[k] !== pObj[k]) return false;
      }
      continue;
    }
    return false;
  }
  return true;
}

export function useSoonyStore(mode: StoreMode = "full") {
  const [settings, setSettings] = useState<SoonySettings | null>(null);
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [connectionState, setConnectionState] = useState<ConnectionState>("connecting");
  const [phase, setPhase] = useState<SoonyPhase>("standby");
  const [phaseDetail, setPhaseDetail] = useState<string>("");
  const [micLevel, setMicLevel] = useState<number>(0);
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [audioDevices, setAudioDevices] = useState<{ input_name: string; output_name: string }>({
    input_name: "System Default",
    output_name: "System Default",
  });
  const [toast, setToast] = useState<string>("");
  const toastTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const [activeReminder, setActiveReminder] = useState<{ id: string; title: string } | null>(null);
  const [pendingConfirm, setPendingConfirm] = useState<{
    id: string;
    action_type: string;
    summary: string;
    detail: string;
  } | null>(null);
  const [agentStepText, setAgentStepText] = useState<string>("");
  const [agentPlan, setAgentPlan] = useState<AgentPlanState | null>(null);
  const [agentCurrentStep, setAgentCurrentStep] = useState<number>(0);
  const [agentLastResult, setAgentLastResult] = useState<AgentLastResult | null>(null);
  const [agentClarification, setAgentClarification] = useState<AgentClarification | null>(null);
  const activeAgentGoalRef = useRef<string>("");
  const [lipSync, setLipSync] = useState<TtsLipState>({ level: 0, open: 0, wide: 0, round: 0 });
  const [proactiveNudge, setProactiveNudge] = useState<{ window_title: string; suggestion: string } | null>(null);
  const [modeBriefing, setModeBriefing] = useState<ModeBriefing | null>(null);
  const [workspaceTick, setWorkspaceTick] = useState<number>(0);
  const [licenseTick, setLicenseTick] = useState<number>(0);

  // Chat streaming state & cancellation
  const [isStreamingChat, setIsStreamingChat] = useState<boolean>(false);
  const chatAbortRef = useRef<AbortController | null>(null);
  const activeStreamIdRef = useRef<string | null>(null);

  // Global timestamp-accurate Focus Timer (survives tab switches)
  const [focusMode, setFocusMode] = useState<FocusMode>(25);
  const [focusSecondsLeft, setFocusSecondsLeft] = useState<number>(25 * 60);
  const [focusRunning, setFocusRunning] = useState<boolean>(false);
  const [focusTargetEndMs, setFocusTargetEndMs] = useState<number | null>(null);

  // Connection tracking refs
  const wsRef = useRef<WebSocket | null>(null);
  const wsConnectedRef = useRef<boolean>(false);
  const healthOkRef = useRef<boolean>(false);
  const retryAttemptRef = useRef<number>(0);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const connectWsRef = useRef<(() => void) | null>(null);

  // Settings serialized queue refs
  const settingsRef = useRef<SoonySettings | null>(null);
  settingsRef.current = settings;
  const phaseRef = useRef<SoonyPhase>("standby");
  phaseRef.current = phase;
  const activeSessionRef = useRef<string | null>(null);
  activeSessionRef.current = activeSessionId;

  const queuedPatchRef = useRef<Partial<SoonySettings>>({});
  const queuedConfirmAutonRef = useRef<boolean>(false);
  const settingsFlushActiveRef = useRef<boolean>(false);
  const settingsMicrotaskScheduledRef = useRef<boolean>(false);
  const settingsWaitersRef = useRef<Array<() => void>>([]);

  const dismissToast = useCallback(() => {
    if (toastTimerRef.current) {
      clearTimeout(toastTimerRef.current);
      toastTimerRef.current = null;
    }
    setToast("");
  }, []);

  const showToast = useCallback((msg: string) => {
    if (toastTimerRef.current) {
      clearTimeout(toastTimerRef.current);
    }
    setToast(msg);
    toastTimerRef.current = setTimeout(() => {
      setToast("");
      toastTimerRef.current = null;
    }, 4500);
  }, []);

  // Focus timer timestamp ticker
  useEffect(() => {
    if (!focusRunning || focusTargetEndMs === null) return;
    const tick = () => {
      const remaining = Math.max(0, Math.ceil((focusTargetEndMs - Date.now()) / 1000));
      setFocusSecondsLeft(remaining);
      if (remaining <= 0) {
        setFocusRunning(false);
        setFocusTargetEndMs(null);
        setFocusSecondsLeft(focusMode * 60);
        showToast("انتهت جلسة التركيز! عاش يا بطل، خد راحة 5 دقايق");
        window.soonyDesktop?.notifyReminder("انتهت جلسة التركيز!");
        apiFetch("/voice/speak", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            text: "عاش يا بطل، خلصت جلسة التركيز بنجاح! خد خمس دقايق راحة.",
          }),
        }).catch(() => {});
      }
    };
    tick();
    const iv = setInterval(tick, 1000);
    return () => clearInterval(iv);
  }, [focusRunning, focusTargetEndMs, focusMode, showToast]);

  // Pause CSS animations/transitions when document is hidden for ~0% idle Renderer CPU
  useEffect(() => {
    if (typeof document === "undefined") return;
    const syncHiddenClass = () => {
      document.documentElement.classList.toggle("soony-doc-hidden", document.hidden);
    };
    syncHiddenClass();
    document.addEventListener("visibilitychange", syncHiddenClass);
    return () => {
      document.removeEventListener("visibilitychange", syncHiddenClass);
      document.documentElement.classList.remove("soony-doc-hidden");
    };
  }, []);

  const startFocusTimer = useCallback(() => {
    if (focusRunning) return;
    const secs = focusSecondsLeft > 0 ? focusSecondsLeft : focusMode * 60;
    setFocusTargetEndMs(Date.now() + secs * 1000);
    setFocusRunning(true);
  }, [focusRunning, focusSecondsLeft, focusMode]);

  const pauseFocusTimer = useCallback(() => {
    if (focusTargetEndMs !== null) {
      const remaining = Math.max(0, Math.ceil((focusTargetEndMs - Date.now()) / 1000));
      setFocusSecondsLeft(remaining);
    }
    setFocusRunning(false);
    setFocusTargetEndMs(null);
  }, [focusTargetEndMs]);

  const resetFocusTimer = useCallback(() => {
    setFocusRunning(false);
    setFocusTargetEndMs(null);
    setFocusSecondsLeft(focusMode * 60);
  }, [focusMode]);

  const switchFocusMode = useCallback((nextMode: FocusMode) => {
    setFocusRunning(false);
    setFocusTargetEndMs(null);
    setFocusMode(nextMode);
    setFocusSecondsLeft(nextMode * 60);
  }, []);

  const refreshAll = useCallback(async () => {
    try {
      const sPromise = apiFetch("/settings");
      if (mode === "overlay") {
        const sRes = await sPromise;
        if (sRes.ok) {
          setSettings(await sRes.json());
          setConnectionState("connected");
        } else {
          setConnectionState("offline");
        }
        return;
      }
      if (mode === "confirm") {
        const [sRes, pendRes] = await Promise.all([sPromise, apiFetch("/safety/pending")]);
        if (sRes.ok) {
          setSettings(await sRes.json());
          setConnectionState("connected");
        } else {
          setConnectionState("offline");
        }
        if (pendRes.ok) {
          const pendList = await pendRes.json();
          if (Array.isArray(pendList) && pendList.length > 0) {
            setPendingConfirm(pendList[0]);
          }
        }
        return;
      }

      const [sRes, hRes, sessRes, logRes, pendRes] = await Promise.all([
        sPromise,
        apiFetch("/health"),
        apiFetch("/sessions"),
        apiFetch("/logs"),
        apiFetch("/safety/pending"),
      ]);

      if (sRes.ok) {
        const s = await sRes.json();
        setSettings(s);
        window.soonyDesktop?.syncSettings?.(s);
      }

      if (hRes.ok) {
        const h = await hRes.json();
        setHealth(h);
        if (h?.audio_devices) setAudioDevices(h.audio_devices);
        healthOkRef.current = true;
        setConnectionState("connected");
      } else {
        healthOkRef.current = false;
        setConnectionState((cur) => (cur === "reconnecting" ? "reconnecting" : "offline"));
      }

      if (sessRes.ok) {
        const list = await sessRes.json();
        if (Array.isArray(list)) {
          setSessions(list);
          if (list.length > 0 && !activeSessionRef.current) {
            setActiveSessionId(list[0].id);
          }
        }
      }
      if (logRes.ok) {
        const l = await logRes.json();
        if (Array.isArray(l)) setLogs(l);
      }
      if (pendRes.ok) {
        const pendList = await pendRes.json();
        if (Array.isArray(pendList) && pendList.length > 0) {
          setPendingConfirm(pendList[0]);
        }
      }
      setWorkspaceTick((t) => t + 1);
    } catch {
      healthOkRef.current = false;
      setConnectionState((cur) => (cur === "reconnecting" ? "reconnecting" : "offline"));
    }
  }, [mode]);

  useEffect(() => {
    void refreshAll();
    let disposed = false;

    const clearReconnectTimer = () => {
      if (reconnectTimerRef.current) {
        clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
    };

    const scheduleReconnect = () => {
      if (disposed) return;
      clearReconnectTimer();
      const attempt = retryAttemptRef.current;
      const baseDelay = WS_BACKOFF_MS[Math.min(attempt, WS_BACKOFF_MS.length - 1)];
      const isHidden = typeof document !== "undefined" && document.hidden;
      const delay = isHidden ? Math.min(60000, baseDelay * 2) : baseDelay;
      retryAttemptRef.current = attempt + 1;
      setConnectionState(attempt >= 2 ? "offline" : "reconnecting");
      reconnectTimerRef.current = setTimeout(() => {
        if (!disposed) {
          connect();
        }
      }, delay);
    };

    const connect = () => {
      if (disposed) return;
      clearReconnectTimer();
      try {
        wsRef.current?.close();
      } catch {
        // ignore
      }

      try {
        const ws = new WebSocket(withTokenQuery(getWsBase()));
        wsRef.current = ws;

        ws.onopen = () => {
          if (disposed) return;
          wsConnectedRef.current = true;
          retryAttemptRef.current = 0;
          setConnectionState("connected");
        };

        ws.onmessage = (ev) => {
          try {
            const msg = JSON.parse(ev.data);
            if (msg.type === "phase") {
              phaseRef.current = msg.payload.phase;
              setPhase(msg.payload.phase);
              if (msg.payload.phase === "standby") {
                setLipSync({ level: 0, open: 0, wide: 0, round: 0 });
              } else if (mode !== "confirm") {
                window.soonyDesktop?.showOrb?.();
              }
              if (mode !== "confirm") {
                setPhaseDetail(msg.payload.detail || "");
              }
              if (mode === "full") {
                window.soonyDesktop?.syncPhase?.(msg.payload.phase);
              }
            } else if (msg.type === "tts_lip") {
              if (mode !== "confirm" && msg.payload) setLipSync(msg.payload);
            } else if (msg.type === "mic_level") {
              if (mode !== "confirm") {
                const lvl = Number(msg.payload?.level) || 0;
                if (phaseRef.current === "standby" && lvl < 0.04) {
                  setMicLevel((prev) => (prev === 0 ? prev : 0));
                } else {
                  setMicLevel((prev) => (Math.abs(prev - lvl) < 0.01 ? prev : lvl));
                }
              }
            } else if (msg.type === "settings") {
              setSettings(msg.payload);
              if (mode === "full") window.soonyDesktop?.syncSettings?.(msg.payload);
            } else if (msg.type === "agent_question") {
              if (mode !== "confirm") {
                setAgentClarification(msg.payload);
              }
            } else if (msg.type === "agent_clarification_cleared") {
              if (mode !== "confirm") {
                setAgentClarification(null);
              }
            } else if (msg.type === "agent_plan") {
              if (mode !== "confirm") {
                setAgentClarification(null);
                setAgentPlan(msg.payload);
                setAgentCurrentStep(1);
                setAgentLastResult(null);
                activeAgentGoalRef.current = msg.payload?.goal || activeAgentGoalRef.current;
              }
            } else if (msg.type === "agent_step") {
              if (mode !== "confirm") {
                if (typeof msg.payload?.step === "number") {
                  setAgentCurrentStep(msg.payload.step);
                }
                setAgentStepText(
                  `خطوة ${msg.payload.step}/${msg.payload.total}: ${msg.payload.description}`
                );
              }
            } else if (msg.type === "agent_finished") {
              if (mode !== "confirm") {
                setAgentStepText("");
                setAgentPlan(null);
                setAgentCurrentStep(0);
                if (msg.payload?.message) {
                  setAgentLastResult({
                    ok:
                      msg.payload.ok !== false &&
                      msg.payload.state !== "failed" &&
                      msg.payload.state !== "cancelled",
                    state: msg.payload.state,
                    goal: activeAgentGoalRef.current || undefined,
                    message: String(msg.payload.message),
                    output_path: msg.payload.output_path ? String(msg.payload.output_path) : undefined,
                    steps: Array.isArray(msg.payload.steps) ? msg.payload.steps : undefined,
                    finished_at: Date.now(),
                  });
                }
                activeAgentGoalRef.current = "";
              }
              if (mode === "full") {
                showToast(msg.payload.message || "انتهت مهمة الوكيل");
              }
            } else if (msg.type === "proactive_nudge") {
              if (mode !== "confirm") {
                setProactiveNudge(msg.payload);
              }
            } else if (msg.type === "confirm_action") {
              if (mode !== "overlay") setPendingConfirm(msg.payload);
              if (mode === "full") {
                window.soonyDesktop?.showConfirm?.(msg.payload);
              }
            } else if (msg.type === "confirm_resolved") {
              if (mode !== "overlay") {
                setPendingConfirm((cur) => (cur?.id === msg.payload.id ? null : cur));
              }
            } else if (msg.type === "app_quit") {
              window.soonyDesktop?.quitApp?.();
              return;
            } else if (mode !== "full") {
              return;
            } else if (msg.type === "health") {
              setHealth((prev) =>
                isHealthPatchEqual(prev, msg.payload) ? prev : { ...(prev || {}), ...msg.payload }
              );
            } else if (msg.type === "log") {
              setLogs((prev) => [msg.payload, ...prev].slice(0, 300));
            } else if (msg.type === "audio_devices") {
              setAudioDevices(msg.payload);
            } else if (msg.type === "privacy_notice" || msg.type === "toast") {
              showToast(msg.payload.reason || msg.payload.text);
            } else if (msg.type === "reminder_fired") {
              setActiveReminder({ id: msg.payload.id, title: msg.payload.title });
              window.soonyDesktop?.notifyReminder?.(msg.payload.title);
              setWorkspaceTick((t) => t + 1);
            } else if (msg.type === "workspace_updated") {
              setWorkspaceTick((t) => t + 1);
            } else if (msg.type === "license_updated") {
              setLicenseTick((t) => t + 1);
              const expiredReason = msg.payload?.admin_expired_reason ?? msg.admin_expired_reason;
              if (expiredReason === "idle_1h") {
                showToast("انتهت ساعة خمول وضع الأدمن — تم مسح كود الأدمن تلقائياً");
              }
            } else if (msg.type === "mode_briefing") {
              setModeBriefing(msg.payload);
            } else if (msg.type === "chat_message") {
              const incoming: ChatMessage = msg.payload;
              setMessages((prev) => {
                if (prev.some((m) => m.id === incoming.id)) return prev;
                // Deduplicate against optimistic temp messages when matching role/content
                const tempIdx = prev.findIndex(
                  (m) =>
                    m.id.startsWith("temp-") &&
                    m.role === incoming.role &&
                    (m.role === "user" ? m.content === incoming.content : Boolean(activeStreamIdRef.current))
                );
                if (tempIdx >= 0 && incoming.role === "user") {
                  const next = [...prev];
                  next[tempIdx] = incoming;
                  return next;
                }
                if (incoming.role === "assistant" && activeStreamIdRef.current) {
                  // Stream completion handler reconciles the final assistant message
                  return prev;
                }
                return [...prev, incoming];
              });
              setActiveSessionId((cur) => cur || incoming.session_id);
            }
          } catch {
            // ignore malformed WS frames
          }
        };

        ws.onerror = () => {
          wsConnectedRef.current = false;
        };

        ws.onclose = () => {
          wsConnectedRef.current = false;
          scheduleReconnect();
        };
      } catch {
        wsConnectedRef.current = false;
        scheduleReconnect();
      }
    };

    connectWsRef.current = connect;
    connect();

    // Periodic health verification + visibility/network listeners (full mode only)
    let healthTimer: ReturnType<typeof setInterval> | null = null;
    const onVisibility = () => {
      if (typeof document !== "undefined" && !document.hidden && !wsConnectedRef.current) {
        retryAttemptRef.current = 0;
        setConnectionState("connecting");
        connect();
        void refreshAll();
      }
    };
    const onNetOnline = () => {
      retryAttemptRef.current = 0;
      setConnectionState("connecting");
      connect();
      void refreshAll();
    };
    const onNetOffline = () => {
      wsConnectedRef.current = false;
      healthOkRef.current = false;
      setConnectionState("offline");
    };

    if (mode === "full") {
      healthTimer = setInterval(async () => {
        if (typeof document !== "undefined" && document.hidden) return;
        if (wsRef.current?.readyState === WebSocket.OPEN) return;
        try {
          const hRes = await apiFetch("/health");
          if (hRes.ok) {
            const h = await hRes.json();
            setHealth(h);
            if (h?.audio_devices) setAudioDevices(h.audio_devices);
            healthOkRef.current = true;
            if (wsConnectedRef.current) {
              setConnectionState("connected");
            }
          } else {
            healthOkRef.current = false;
            setConnectionState((cur) => (cur === "reconnecting" ? "reconnecting" : "offline"));
          }
        } catch {
          healthOkRef.current = false;
          setConnectionState((cur) => (cur === "reconnecting" ? "reconnecting" : "offline"));
        }
      }, HEALTH_POLL_INTERVAL_MS);

      if (typeof document !== "undefined") {
        document.addEventListener("visibilitychange", onVisibility);
      }
      if (typeof window !== "undefined") {
        window.addEventListener("online", onNetOnline);
        window.addEventListener("offline", onNetOffline);
      }
    }

    return () => {
      disposed = true;
      connectWsRef.current = null;
      clearReconnectTimer();
      if (healthTimer) clearInterval(healthTimer);
      if (mode === "full") {
        if (typeof document !== "undefined") {
          document.removeEventListener("visibilitychange", onVisibility);
        }
        if (typeof window !== "undefined") {
          window.removeEventListener("online", onNetOnline);
          window.removeEventListener("offline", onNetOffline);
        }
      }
      try {
        wsRef.current?.close();
      } catch {
        // ignore
      }
    };
  }, [mode, refreshAll, showToast]);

  const retryConnection = useCallback(async () => {
    retryAttemptRef.current = 0;
    setConnectionState("connecting");
    connectWsRef.current?.();
    await refreshAll();
  }, [refreshAll]);

  useEffect(() => {
    if (mode !== "full" || !activeSessionId || activeSessionId === "incognito-session") return;
    apiJson<ChatMessage[]>(`/sessions/${activeSessionId}/messages`)
      .then((list) => {
        if (Array.isArray(list)) setMessages(list);
      })
      .catch((err) => {
        showToast(extractErrMessage(err, "تعذر تحميل رسائل المحادثة"));
      });
  }, [activeSessionId, mode, showToast]);

  const flushSettingsQueue = useCallback(async () => {
    if (settingsFlushActiveRef.current) return;
    settingsFlushActiveRef.current = true;
    try {
      while (Object.keys(queuedPatchRef.current).length > 0) {
        const patch = { ...queuedPatchRef.current };
        const confirmAuton = queuedConfirmAutonRef.current;
        queuedPatchRef.current = {};
        queuedConfirmAutonRef.current = false;
        const rollback = settingsRef.current;

        try {
          const updated = await apiJson<SoonySettings>("/settings", {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(patch),
            confirmAutonomous: confirmAuton,
          });
          setSettings(updated);
          window.soonyDesktop?.syncSettings?.(updated);
        } catch (err) {
          if (rollback) {
            setSettings(rollback);
          }
          showToast(extractErrMessage(err, "تعذر حفظ الإعدادات"));
        }
      }
    } finally {
      settingsFlushActiveRef.current = false;
      const waiters = settingsWaitersRef.current.splice(0);
      for (const resolve of waiters) resolve();
    }
  }, [showToast]);

  const updateSettings = useCallback(
    async (patch: Partial<SoonySettings>, opts?: UpdateSettingsOptions) => {
      queuedPatchRef.current = { ...queuedPatchRef.current, ...patch };
      if (opts?.confirmAutonomous) {
        queuedConfirmAutonRef.current = true;
      }
      // Optimistically reflect rapid toggle changes so fast repeated clicks flip state cleanly
      setSettings((cur) => (cur ? { ...cur, ...patch } : cur));

      return new Promise<void>((resolve) => {
        settingsWaitersRef.current.push(resolve);
        if (!settingsMicrotaskScheduledRef.current && !settingsFlushActiveRef.current) {
          settingsMicrotaskScheduledRef.current = true;
          Promise.resolve().then(() => {
            settingsMicrotaskScheduledRef.current = false;
            void flushSettingsQueue();
          });
        } else if (!settingsFlushActiveRef.current) {
          void flushSettingsQueue();
        }
      });
    },
    [flushSettingsQueue]
  );

  const triggerWake = useCallback(async () => {
    try {
      await apiJson("/voice/wake", { method: "POST" });
    } catch (err) {
      showToast(extractErrMessage(err, "تعذر إيقاظ سوني صوتياً"));
    }
  }, [showToast]);

  const triggerCancel = useCallback(async () => {
    try {
      await apiJson("/voice/cancel", { method: "POST" });
    } catch (err) {
      showToast(extractErrMessage(err, "تعذر إيقاف الجلسة"));
    }
  }, [showToast]);

  const toggleMute = useCallback(async () => {
    try {
      const data = await apiJson<{ mic_muted?: boolean }>("/voice/mute", { method: "POST" });
      if (typeof data?.mic_muted === "boolean") {
        setSettings((cur) => (cur ? { ...cur, mic_muted: data.mic_muted! } : cur));
      }
    } catch (err) {
      showToast(extractErrMessage(err, "تعذر تبديل حالة المايك"));
    }
  }, [showToast]);

  const resolveConfirm = useCallback(
    async (id: string, approved: boolean) => {
      try {
        await apiJson("/safety/resolve", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id, approved }),
        });
        setPendingConfirm(null);
      } catch (err) {
        showToast(extractErrMessage(err, "تعذر إرسال قرار الأمان"));
      }
    },
    [showToast]
  );

  const runAgentGoal = useCallback(
    async (goal: string) => {
      activeAgentGoalRef.current = goal;
      setAgentLastResult(null);
      setAgentClarification(null);
      try {
        const data = await apiJson<{ needs_clarification?: boolean; clarification?: AgentClarification }>(
          "/agent/run",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ goal, session_id: activeSessionId || "" }),
          }
        );
        if (data?.needs_clarification && data?.clarification) {
          setAgentClarification(data.clarification);
          showToast("سوني بتسألك عشان تتأكد قبل التنفيذ");
        } else {
          showToast(`بدأ تنفيذ المهمة: ${goal}`);
        }
      } catch (err) {
        activeAgentGoalRef.current = "";
        showToast(extractErrMessage(err, "تعذر بدء مهمة الوكيل"));
      }
    },
    [activeSessionId, showToast]
  );

  const respondClarification = useCallback(
    async (reply: string) => {
      const prev = agentClarification;
      const sid = agentClarification?.session_id || activeSessionId || "";
      setAgentClarification(null);
      try {
        const data = await apiJson<{
          started?: boolean;
          resolved_goal?: string;
          message?: string;
        }>("/agent/clarify/respond", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ reply, session_id: sid }),
        });
        if (data?.started && data?.resolved_goal) {
          activeAgentGoalRef.current = data.resolved_goal;
          showToast("تمام، بدأت تنفيذ طلبك قدامك");
        } else if (data?.message) {
          showToast(data.message);
        }
      } catch (err) {
        setAgentClarification(prev);
        showToast(extractErrMessage(err, "تعذر إرسال اختيارك للوكيل"));
      }
    },
    [activeSessionId, agentClarification, showToast]
  );

  const cancelAgent = useCallback(async () => {
    try {
      await apiJson("/agent/cancel", { method: "POST" });
    } catch (err) {
      showToast(extractErrMessage(err, "تعذر إيقاف الوكيل"));
    } finally {
      setAgentStepText("");
      setAgentPlan(null);
      setAgentCurrentStep(0);
      setAgentClarification(null);
      activeAgentGoalRef.current = "";
    }
  }, [showToast]);

  const dismissAgentResult = useCallback(() => {
    setAgentLastResult(null);
  }, []);

  const createNewSession = useCallback(async () => {
    try {
      const sess = await apiJson<ChatSession>("/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: "محادثة جديدة" }),
      });
      setSessions((prev) => [sess, ...prev]);
      setActiveSessionId(sess.id);
      setMessages([]);
    } catch (err) {
      showToast(extractErrMessage(err, "تعذر إنشاء محادثة جديدة"));
    }
  }, [showToast]);

  const deleteSession = useCallback(
    async (id: string) => {
      try {
        await apiJson(`/sessions/${id}`, { method: "DELETE" });
        setSessions((prev) => {
          const next = prev.filter((s) => s.id !== id);
          if (activeSessionRef.current === id) {
            setActiveSessionId(next[0]?.id || null);
            if (!next[0]) setMessages([]);
          }
          return next;
        });
        showToast("تم حذف المحادثة");
      } catch (err) {
        showToast(extractErrMessage(err, "تعذر حذف المحادثة"));
      }
    },
    [showToast]
  );

  const cancelChatStream = useCallback(async () => {
    const reqId = activeStreamIdRef.current;
    activeStreamIdRef.current = null;
    chatAbortRef.current?.abort();
    chatAbortRef.current = null;
    setIsStreamingChat(false);
    try {
      await apiFetch("/chat/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          stream_id: reqId || "",
          request_id: reqId || "",
          session_id: activeSessionRef.current || "",
        }),
      });
    } catch {
      // ignore cancel network error
    }
  }, []);

  const sendChat = useCallback(
    async (
      prompt: string,
      opts?: {
        speedOverride?: string;
        forceScreen?: boolean;
        disableScreen?: boolean;
        speakReply?: boolean;
        attachmentName?: string;
        attachmentBase64?: string;
      }
    ) => {
      if (chatAbortRef.current) {
        chatAbortRef.current.abort();
      }
      const controller = new AbortController();
      chatAbortRef.current = controller;
      const streamTokenId = `stream-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      activeStreamIdRef.current = streamTokenId;

      const tempUserId = `temp-user-${streamTokenId}`;
      const tempAssistantId = `temp-assistant-${streamTokenId}`;
      const displayPrompt = opts?.attachmentName ? `📎 ${opts.attachmentName}\n${prompt}` : prompt;

      if (mode === "full") {
        setMessages((prev) => [
          ...prev,
          {
            id: tempUserId,
            session_id: activeSessionId || "pending",
            role: "user",
            content: displayPrompt,
          },
          {
            id: tempAssistantId,
            session_id: activeSessionId || "pending",
            role: "assistant",
            content: "",
            speed_tier: opts?.speedOverride || settingsRef.current?.speed_mode || "auto",
          },
        ]);
      }

      setIsStreamingChat(true);
      const bodyPayload = JSON.stringify({
        session_id: activeSessionId,
        prompt,
        speed_override: opts?.speedOverride,
        force_screen: opts?.forceScreen ?? false,
        disable_screen: opts?.disableScreen ?? false,
        speak_reply: opts?.speakReply ?? false,
        attachment_name: opts?.attachmentName,
        attachment_base64: opts?.attachmentBase64,
        request_id: streamTokenId,
      });

      const cleanupTempMessages = (keepPartialAssistant: boolean) => {
        if (mode !== "full") return;
        setMessages((prev) =>
          prev.filter((m) => {
            if (m.id === tempUserId && !keepPartialAssistant) return false;
            if (m.id === tempAssistantId) {
              return keepPartialAssistant && Boolean(m.content.trim());
            }
            return true;
          })
        );
      };

      const reconcileFinalPayload = async (data: any) => {
        if (!data) return null;
        if (data.privacy_note) showToast(data.privacy_note);
        const isAdminCommand = Boolean(
          data.admin_command ||
            data.model_used === "admin-session" ||
            data.message?.model_used === "admin-session"
        );
        if (data.license_updated || isAdminCommand) {
          setLicenseTick((t) => t + 1);
        }
        if (data.session_id && data.session_id !== "incognito-session") {
          setActiveSessionId(data.session_id);
          try {
            const sList = await apiJson<ChatSession[]>("/sessions");
            if (Array.isArray(sList)) setSessions(sList);
          } catch {
            // keep current sessions list if refresh fails
          }
        }
        if (mode === "full" && data.message) {
          const finalMsg: ChatMessage = data.message;
          setMessages((prev) => {
            const filtered = prev.filter(
              (m) =>
                m.id !== tempAssistantId &&
                m.id !== finalMsg.id &&
                !(isAdminCommand && m.id === tempUserId)
            );
            return [...filtered, finalMsg];
          });
        }
        return data;
      };

      try {
        let res = await apiFetch("/chat/stream", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: bodyPayload,
          signal: controller.signal,
        });

        if (res.status === 404 || res.status === 405) {
          res = await apiFetch("/chat", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: bodyPayload,
            signal: controller.signal,
          });
        }

        if (!res.ok) {
          let errMsg = `تعذر إرسال الرسالة (HTTP ${res.status})`;
          try {
            const errJson = await res.json();
            errMsg = String(errJson?.detail || errJson?.error || errJson?.message || errMsg);
          } catch {
            // ignore body parse failure
          }
          cleanupTempMessages(false);
          showToast(errMsg);
          return { ok: false, error: errMsg };
        }

        const contentType = res.headers?.get?.("content-type") || "";
        const canStream =
          Boolean(res.body) &&
          typeof res.body?.getReader === "function" &&
          !contentType.toLowerCase().includes("application/json");

        if (!canStream) {
          const data = await res.json();
          return await reconcileFinalPayload(data);
        }

        const reader = res.body!.getReader();
        const decoder = new TextDecoder("utf-8");
        let buffer = "";
        let finalResult: any = null;
        let streamedText = "";

        const handleStreamEvent = async (evt: any) => {
          if (!evt || typeof evt !== "object") return;
          const t = String(evt.type || "").toLowerCase();
          if (evt.stream_id) {
            activeStreamIdRef.current = String(evt.stream_id);
          }
          if (evt.session_id && evt.session_id !== "incognito-session") {
            setActiveSessionId(evt.session_id);
          }
          if ((t === "user_message" || t === "meta") && evt.user_message && mode === "full") {
            const uMsg: ChatMessage = evt.user_message;
            setMessages((prev) => prev.map((m) => (m.id === tempUserId ? uMsg : m)));
          } else if (t === "user_message" && evt.message && mode === "full") {
            const uMsg: ChatMessage = evt.message;
            setMessages((prev) =>
              prev.map((m) => (m.id === tempUserId ? uMsg : m))
            );
          } else if (t === "delta" || t === "chunk" || t === "token") {
            const chunk = String(evt.text ?? evt.delta ?? evt.content ?? "");
            if (chunk) {
              streamedText += chunk;
              if (mode === "full") {
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === tempAssistantId ? { ...m, content: streamedText } : m
                  )
                );
              }
            }
          } else if (t === "done" || t === "final") {
            finalResult = await reconcileFinalPayload(evt);
          } else if (t === "cancelled") {
            cleanupTempMessages(true);
            finalResult = { ok: false, cancelled: true };
          } else if (t === "error") {
            throw new Error(String(evt.error || evt.detail || evt.message || "حدث خطأ أثناء توليد الرد"));
          }
        };

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split(/\r?\n/);
          buffer = lines.pop() ?? "";
          for (const rawLine of lines) {
            const trimmed = rawLine.trim();
            if (!trimmed || trimmed.startsWith(":")) continue;
            const jsonText = trimmed.startsWith("data:") ? trimmed.slice(5).trim() : trimmed;
            if (!jsonText || jsonText === "[DONE]") continue;
            try {
              const evt = JSON.parse(jsonText);
              await handleStreamEvent(evt);
            } catch (parseErr) {
              if (parseErr instanceof Error && !/JSON/i.test(parseErr.message)) {
                throw parseErr;
              }
            }
          }
        }

        if (buffer.trim()) {
          const trimmed = buffer.trim();
          const jsonText = trimmed.startsWith("data:") ? trimmed.slice(5).trim() : trimmed;
          if (jsonText && jsonText !== "[DONE]") {
            try {
              const evt = JSON.parse(jsonText);
              await handleStreamEvent(evt);
            } catch {
              // ignore trailing partial noise
            }
          }
        }

        if (!finalResult && streamedText) {
          finalResult = {
            session_id: activeSessionRef.current,
            message: {
              id: tempAssistantId,
              session_id: activeSessionRef.current || "pending",
              role: "assistant",
              content: streamedText,
            },
          };
        }
        return finalResult;
      } catch (err) {
        if ((err as { name?: string })?.name === "AbortError") {
          cleanupTempMessages(true);
          return { ok: false, cancelled: true };
        }
        const errMsg = extractErrMessage(err, "تعذر الاتصال بسوني لإتمام المحادثة");
        cleanupTempMessages(false);
        showToast(errMsg);
        return { ok: false, error: errMsg };
      } finally {
        if (activeStreamIdRef.current === streamTokenId) {
          activeStreamIdRef.current = null;
          chatAbortRef.current = null;
          setIsStreamingChat(false);
        }
      }
    },
    [activeSessionId, mode, showToast]
  );

  return {
    settings,
    health,
    connectionState,
    isOnline: connectionState === "connected",
    retryConnection,
    phase,
    phaseDetail,
    micLevel,
    sessions,
    activeSessionId,
    setActiveSessionId,
    messages,
    logs,
    setLogs,
    audioDevices,
    toast,
    showToast,
    dismissToast,
    activeReminder,
    setActiveReminder,
    pendingConfirm,
    resolveConfirm,
    agentStepText,
    agentPlan,
    agentCurrentStep,
    agentLastResult,
    agentClarification,
    respondClarification,
    dismissAgentResult,
    lipSync,
    runAgentGoal,
    cancelAgent,
    proactiveNudge,
    setProactiveNudge,
    modeBriefing,
    setModeBriefing,
    workspaceTick,
    licenseTick,
    focusMode,
    focusSecondsLeft,
    focusRunning,
    focusTargetEndMs,
    startFocusTimer,
    pauseFocusTimer,
    resetFocusTimer,
    switchFocusMode,
    isStreamingChat,
    cancelChatStream,
    updateSettings,
    patchSettings: updateSettings,
    triggerWake,
    triggerCancel,
    toggleMute,
    createNewSession,
    deleteSession,
    sendChat,
    refreshAll,
  };
}
