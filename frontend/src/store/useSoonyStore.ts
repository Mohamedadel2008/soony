import { useCallback, useEffect, useRef, useState } from "react";
import type {
  AgentClarification,
  AgentLastResult,
  AgentPlanState,
  ChatMessage,
  ChatSession,
  LogEntry,
  ModeBriefing,
  SoonyPhase,
  SoonySettings,
  SystemHealth,
  TtsLipState,
} from "../types";

export const API_BASE = "http://127.0.0.1:8765";
const WS_BASE = "ws://127.0.0.1:8765/ws";

declare global {
  interface Window {
    soonyDesktop?: {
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
      quitApp: () => void;
    };
  }
}

export type StoreMode = "full" | "overlay" | "confirm";

export function useSoonyStore(mode: StoreMode = "full") {
  const [settings, setSettings] = useState<SoonySettings | null>(null);
  const [health, setHealth] = useState<SystemHealth | null>(null);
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

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(""), 4500);
  }, []);

  const refreshAll = useCallback(async () => {
    try {
      const sPromise = fetch(`${API_BASE}/settings`);
      if (mode === "overlay") {
        const sRes = await sPromise;
        if (sRes.ok) setSettings(await sRes.json());
        return;
      }
      if (mode === "confirm") {
        const [sRes, pendRes] = await Promise.all([
          sPromise,
          fetch(`${API_BASE}/safety/pending`),
        ]);
        if (sRes.ok) setSettings(await sRes.json());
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
        fetch(`${API_BASE}/health`),
        fetch(`${API_BASE}/sessions`),
        fetch(`${API_BASE}/logs`),
        fetch(`${API_BASE}/safety/pending`),
      ]);
      if (sRes.ok) {
        const s = await sRes.json();
        setSettings(s);
        window.soonyDesktop?.syncSettings(s);
      }
      if (hRes.ok) {
        const h = await hRes.json();
        setHealth(h);
        if (h.audio_devices) setAudioDevices(h.audio_devices);
      }
      if (sessRes.ok) {
        const list = await sessRes.json();
        setSessions(list);
        if (list.length > 0 && !activeSessionId) {
          setActiveSessionId(list[0].id);
        }
      }
      if (logRes.ok) setLogs(await logRes.json());
      if (pendRes.ok) {
        const pendList = await pendRes.json();
        if (Array.isArray(pendList) && pendList.length > 0) {
          setPendingConfirm(pendList[0]);
        }
      }
      setWorkspaceTick((t) => t + 1);
    } catch {
      // Backend still booting
    }
  }, [activeSessionId, mode]);

  useEffect(() => {
    refreshAll();
    let ws: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;

    const connect = () => {
      ws = new WebSocket(WS_BASE);
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === "phase") {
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
              window.soonyDesktop?.syncPhase(msg.payload.phase);
            }
          } else if (msg.type === "tts_lip") {
            if (mode !== "confirm" && msg.payload) setLipSync(msg.payload);
          } else if (msg.type === "mic_level") {
            if (mode !== "confirm") setMicLevel(msg.payload.level);
          } else if (msg.type === "settings") {
            setSettings(msg.payload);
            if (mode === "full") window.soonyDesktop?.syncSettings(msg.payload);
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
                  ok: msg.payload.ok !== false && msg.payload.state !== "failed" && msg.payload.state !== "cancelled",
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
              window.soonyDesktop?.showConfirm(msg.payload);
            }
          } else if (msg.type === "confirm_resolved") {
            if (mode !== "overlay") {
              setPendingConfirm((cur) => (cur?.id === msg.payload.id ? null : cur));
            }
          } else if (msg.type === "app_quit") {
            window.soonyDesktop?.quitApp();
            return;
          } else if (mode !== "full") {
            return;
          } else if (msg.type === "health") {
            setHealth((prev) => ({ ...(prev || {}), ...msg.payload }));
          } else if (msg.type === "log") {
            setLogs((prev) => [msg.payload, ...prev].slice(0, 300));
          } else if (msg.type === "audio_devices") {
            setAudioDevices(msg.payload);
          } else if (msg.type === "privacy_notice" || msg.type === "toast") {
            showToast(msg.payload.reason || msg.payload.text);
          } else if (msg.type === "reminder_fired") {
            setActiveReminder({ id: msg.payload.id, title: msg.payload.title });
            window.soonyDesktop?.notifyReminder(msg.payload.title);
            setWorkspaceTick((t) => t + 1);
          } else if (msg.type === "workspace_updated") {
            setWorkspaceTick((t) => t + 1);
          } else if (msg.type === "mode_briefing") {
            setModeBriefing(msg.payload);
          } else if (msg.type === "chat_message") {
            const incoming: ChatMessage = msg.payload;
            setMessages((prev) => {
              if (prev.some((m) => m.id === incoming.id)) return prev;
              return [...prev, incoming];
            });
            setActiveSessionId((cur) => cur || incoming.session_id);
          }
        } catch {
          // ignore
        }
      };
      ws.onclose = () => {
        timer = setTimeout(connect, 2000);
      };
    };
    connect();
    return () => {
      if (timer) clearTimeout(timer);
      ws?.close();
    };
  }, [mode, refreshAll, showToast]);

  useEffect(() => {
    if (mode !== "full" || !activeSessionId || activeSessionId === "incognito-session") return;
    fetch(`${API_BASE}/sessions/${activeSessionId}/messages`)
      .then((r) => (r.ok ? r.json() : []))
      .then(setMessages)
      .catch(() => {});
  }, [activeSessionId, mode]);

  const updateSettings = useCallback(async (patch: Partial<SoonySettings>) => {
    const res = await fetch(`${API_BASE}/settings`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    });
    if (res.ok) {
      const updated = await res.json();
      setSettings(updated);
      window.soonyDesktop?.syncSettings(updated);
    }
  }, []);

  const triggerWake = useCallback(async () => {
    await fetch(`${API_BASE}/voice/wake`, { method: "POST" });
  }, []);

  const triggerCancel = useCallback(async () => {
    await fetch(`${API_BASE}/voice/cancel`, { method: "POST" });
  }, []);

  const toggleMute = useCallback(async () => {
    await fetch(`${API_BASE}/voice/mute`, { method: "POST" });
  }, []);

  const resolveConfirm = useCallback(async (id: string, approved: boolean) => {
    await fetch(`${API_BASE}/safety/resolve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id, approved }),
    });
    setPendingConfirm(null);
  }, []);

  const runAgentGoal = useCallback(
    async (goal: string) => {
      activeAgentGoalRef.current = goal;
      setAgentLastResult(null);
      setAgentClarification(null);
      const res = await fetch(`${API_BASE}/agent/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ goal, session_id: activeSessionId || "" }),
      });
      if (res.ok) {
        const data = await res.json().catch(() => ({}));
        if (data?.needs_clarification && data?.clarification) {
          setAgentClarification(data.clarification);
          showToast("سوني بتسألك عشان تتأكد قبل التنفيذ");
        } else {
          showToast(`بدأ تنفيذ المهمة: ${goal}`);
        }
      }
    },
    [activeSessionId, showToast]
  );

  const respondClarification = useCallback(
    async (reply: string) => {
      const sid = agentClarification?.session_id || activeSessionId || "";
      setAgentClarification(null);
      const res = await fetch(`${API_BASE}/agent/clarify/respond`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reply, session_id: sid }),
      });
      if (res.ok) {
        const data = await res.json().catch(() => ({}));
        if (data?.started && data?.resolved_goal) {
          activeAgentGoalRef.current = data.resolved_goal;
          showToast("تمام، بدأت تنفيذ طلبك قدامك");
        } else if (data?.message) {
          showToast(data.message);
        }
      }
    },
    [activeSessionId, agentClarification, showToast]
  );

  const cancelAgent = useCallback(async () => {
    await fetch(`${API_BASE}/agent/cancel`, { method: "POST" });
    setAgentStepText("");
    setAgentPlan(null);
    setAgentCurrentStep(0);
    setAgentClarification(null);
    activeAgentGoalRef.current = "";
  }, []);

  const dismissAgentResult = useCallback(() => {
    setAgentLastResult(null);
  }, []);

  const createNewSession = useCallback(async () => {
    const res = await fetch(`${API_BASE}/sessions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: "محادثة جديدة" }),
    });
    if (res.ok) {
      const sess: ChatSession = await res.json();
      setSessions((prev) => [sess, ...prev]);
      setActiveSessionId(sess.id);
      setMessages([]);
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
      const res = await fetch(`${API_BASE}/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: activeSessionId,
          prompt,
          speed_override: opts?.speedOverride,
          force_screen: opts?.forceScreen ?? false,
          disable_screen: opts?.disableScreen ?? false,
          speak_reply: opts?.speakReply ?? false,
          attachment_name: opts?.attachmentName,
          attachment_base64: opts?.attachmentBase64,
        }),
      });
      if (res.ok) {
        const data = await res.json();
        if (data.privacy_note) showToast(data.privacy_note);
        if (data.session_id && data.session_id !== "incognito-session") {
          setActiveSessionId(data.session_id);
          const sRes = await fetch(`${API_BASE}/sessions`);
          if (sRes.ok) setSessions(await sRes.json());
        }
        return data;
      }
      return null;
    },
    [activeSessionId, showToast]
  );

  return {
    settings,
    health,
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
    updateSettings,
    triggerWake,
    triggerCancel,
    toggleMute,
    createNewSession,
    sendChat,
    refreshAll,
  };
}
