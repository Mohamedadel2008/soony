import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ChatView } from "../src/components/ChatView";
import { WorkspaceView } from "../src/components/WorkspaceView";
import { useSoonyStore } from "../src/store/useSoonyStore";

describe("Views & Store unit & integration", () => {
  it("ChatView sends prompt with chosen speed and shows live thinking bubble", async () => {
    const onSendChat = vi.fn().mockResolvedValue(null);
    render(
      <ChatView
        settings={{ theme: "aurora-light", user_name: "محمد", speed_mode: "auto", screen_awareness: true } as any}
        phase="thinking"
        sessions={[{ id: "s1", title: "جلسة تجريبية", created_at: "", updated_at: "" }]}
        activeSessionId="s1"
        setActiveSessionId={vi.fn()}
        messages={[]}
        onCreateSession={vi.fn().mockResolvedValue(undefined)}
        onSendChat={onSendChat}
        onRefresh={vi.fn().mockResolvedValue(undefined)}
        onShowToast={vi.fn()}
      />
    );

    expect(screen.getByText("سوني بتجهز الرد دلوقتي...")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "عميق" }));
    const input = screen.getByPlaceholderText(/اسأل سوني/);
    fireEvent.change(input, { target: { value: "راجع الخطة" } });
    fireEvent.submit(input.closest("form")!);

    await waitFor(() => {
      expect(onSendChat).toHaveBeenCalledWith(
        "راجع الخطة",
        expect.objectContaining({ speedOverride: "deep" })
      );
    });
  });

  it("WorkspaceView loads Gmail card in overview and creates tasks", async () => {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/tasks") && init?.method === "POST") {
        return { ok: true, json: async () => ({ id: "t2", title: "مراجعة الاختبار" }) } as Response;
      }
      if (url.endsWith("/gmail/inbox")) {
        return {
          ok: true,
          json: async () => ({
            enabled: true,
            items: [{ sender: "team@soony.dev", subject: "تحديث الإصدار الجديد", date: "today" }],
            note: "ok",
          }),
        } as Response;
      }
      if (url.includes("/activity")) {
        return {
          ok: true,
          json: async () => ({ days: 1, total_minutes: 12, top_apps: [], by_category: [] }),
        } as Response;
      }
      return { ok: true, json: async () => [] } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <WorkspaceView
        settings={{ theme: "midnight-dark" } as any}
        workspaceTick={0}
        onShowToast={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText("تحديث الإصدار الجديد")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /^المهام \(0\)/ }));
    const taskInput = screen.getByPlaceholderText("أضف مهمة جديدة...");
    fireEvent.change(taskInput, { target: { value: "مراجعة الاختبار" } });
    fireEvent.submit(taskInput.closest("form")!);

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "http://127.0.0.1:8765/tasks",
        expect.objectContaining({ method: "POST" })
      );
    });
  });

  it("useSoonyStore hydrates pending safety confirms and reacts to WebSocket events", async () => {
    let wsInstance: any = null;
    class FakeWebSocket {
      onmessage: ((ev: { data: string }) => void) | null = null;
      onclose: (() => void) | null = null;
      constructor() {
        wsInstance = this;
      }
      close() {}
    }
    vi.stubGlobal("WebSocket", FakeWebSocket as any);
    window.soonyDesktop = { syncSettings: vi.fn(), syncPhase: vi.fn() } as any;

    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url.endsWith("/safety/pending")) {
          return {
            ok: true,
            json: async () => [
              { id: "p-9", action_type: "run_powershell", summary: "تشغيل أمر", detail: "ls" },
            ],
          } as Response;
        }
        if (url.endsWith("/settings")) {
          return { ok: true, json: async () => ({ theme: "aurora-light" }) } as Response;
        }
        if (url.endsWith("/health")) {
          return { ok: true, json: async () => ({ phase: "standby", total_soony_ram_mb: 500 }) } as Response;
        }
        return { ok: true, json: async () => [] } as Response;
      })
    );

    const { result } = renderHook(() => useSoonyStore());

    await waitFor(() => {
      expect(result.current.pendingConfirm?.id).toBe("p-9");
    });

    act(() => {
      wsInstance?.onmessage?.({
        data: JSON.stringify({ type: "phase", payload: { phase: "listening", detail: "معاك يا حبيبي" } }),
      });
      wsInstance?.onmessage?.({
        data: JSON.stringify({ type: "mic_level", payload: { level: 0.45 } }),
      });
      wsInstance?.onmessage?.({
        data: JSON.stringify({ type: "tts_lip", payload: { level: 0.72, open: 0.65, wide: 0.4, round: 0.3 } }),
      });
      wsInstance?.onmessage?.({
        data: JSON.stringify({
          type: "agent_plan",
          payload: { goal: "بحث جوجل وكتابة Word", steps: [{ action: "chrome_google_search", description: "بحث" }] },
        }),
      });
    });

    expect(result.current.phase).toBe("listening");
    expect(result.current.phaseDetail).toBe("معاك يا حبيبي");
    expect(result.current.micLevel).toBe(0.45);
    expect(result.current.lipSync.open).toBe(0.65);
    expect(result.current.agentPlan?.goal).toBe("بحث جوجل وكتابة Word");
  });

  it("useSoonyStore overlay mode skips sessions, logs, and health fetches to minimize RAM", async () => {
    class FakeWebSocket {
      onmessage: ((ev: { data: string }) => void) | null = null;
      onclose: (() => void) | null = null;
      close() {}
    }
    vi.stubGlobal("WebSocket", FakeWebSocket as any);
    const fetchMock = vi.fn(async () => ({
      ok: true,
      json: async () => ({ theme: "aurora-light" }),
    })) as unknown as typeof fetch;
    vi.stubGlobal("fetch", fetchMock);

    renderHook(() => useSoonyStore("overlay"));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith("http://127.0.0.1:8765/settings");
    });
    const calledUrls = (fetchMock as any).mock.calls.map((c: any[]) => String(c[0]));
    expect(calledUrls.some((u: string) => u.endsWith("/sessions"))).toBe(false);
    expect(calledUrls.some((u: string) => u.endsWith("/logs"))).toBe(false);
    expect(calledUrls.some((u: string) => u.endsWith("/health"))).toBe(false);
  });
});
