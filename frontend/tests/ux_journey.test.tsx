import { act, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ChatView } from "../src/components/ChatView";
import { CommandPalette } from "../src/components/CommandPalette";
import { HomeView } from "../src/components/HomeView";
import { Sidebar } from "../src/components/Sidebar";
import { useSoonyStore } from "../src/store/useSoonyStore";

describe("Modern UX Journey & Component Polish", () => {
  it("Sidebar renders slim PDF icon rail with 8 navigation buttons, active indicator, and live status dot", () => {
    const setActiveTab = vi.fn();
    const { container } = render(
      <Sidebar
        activeTab="home"
        setActiveTab={setActiveTab}
        settings={{ theme: "superdesign-void", user_name: "محمد", mic_muted: false, incognito: false, gaming_mode: false } as any}
        phase="listening"
        agentRunning={true}
        onToggleMute={vi.fn()}
        onToggleIncognito={vi.fn()}
        onToggleGaming={vi.fn()}
        onOpenCommandPalette={vi.fn()}
      />
    );

    const navButtons = container.querySelectorAll('nav[aria-label="التنقل الرئيسي"] button');
    expect(navButtons.length).toBe(8);

    const homeBtn = screen.getByRole("button", { name: "الرئيسية" });
    expect(homeBtn).toHaveAttribute("aria-current", "page");
    expect(homeBtn.querySelector(".status-dot-pulse")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "المهارات (145)" }));
    expect(setActiveTab).toHaveBeenCalledWith("skills");
  });

  it("HomeView shows mission presets, live plan timeline, and verified completion card with openPath", () => {
    const openPath = vi.fn();
    const showInFolder = vi.fn();
    window.soonyDesktop = { openPath, showInFolder } as any;
    const onNavigateTab = vi.fn();
    const onCancelAgent = vi.fn();
    const onDismissAgentResult = vi.fn();

    const { rerender } = render(
      <HomeView
        settings={{ theme: "superdesign-void", user_name: "محمد", gemini_api_key_configured: false } as any}
        health={{ wake_model_ready: true, total_soony_ram_mb: 720 } as any}
        phase="standby"
        phaseDetail=""
        micLevel={0.1}
        audioDevices={{ input_name: "Mic", output_name: "Spk" }}
        agentPlan={{
          goal: "بحث عميق + Word",
          understanding: "خطة",
          steps: [
            { step: 1, action: "deep_research", description: "بحث معمق بالمصادر" },
            { step: 2, action: "word_design", description: "كتابة وتنسيق مستند Word" },
          ],
        }}
        agentStepText="خطوة 2/2: كتابة وتنسيق مستند Word"
        agentCurrentStep={2}
        onWake={vi.fn()}
        onCancel={vi.fn()}
        onCancelAgent={onCancelAgent}
        onUpdateSettings={vi.fn().mockResolvedValue(undefined)}
        onRefreshHealth={vi.fn().mockResolvedValue(undefined)}
        onRunAgent={vi.fn().mockResolvedValue(undefined)}
        onNavigateTab={onNavigateTab}
      />
    );

    expect(screen.getByText("بحث معمق بالمصادر")).toBeInTheDocument();
    expect(screen.getByText("كتابة وتنسيق مستند Word")).toBeInTheDocument();
    fireEvent.click(screen.getByText("اربط مفتاح Gemini / Groq للذكاء الكامل"));
    expect(onNavigateTab).toHaveBeenCalledWith("settings");

    rerender(
      <HomeView
        settings={{ theme: "superdesign-void", user_name: "محمد", gemini_api_key_configured: true } as any}
        health={{ wake_model_ready: true, total_soony_ram_mb: 720 } as any}
        phase="standby"
        phaseDetail=""
        micLevel={0.1}
        audioDevices={{ input_name: "Mic", output_name: "Spk" }}
        agentLastResult={{
          ok: true,
          goal: "بحث عميق + Word",
          message: "تم إنشاء وتنسيق التقرير في Word",
          output_path: "D:\\Soony\\outputs\\report.docx",
        }}
        onDismissAgentResult={onDismissAgentResult}
        onWake={vi.fn()}
        onCancel={vi.fn()}
        onUpdateSettings={vi.fn().mockResolvedValue(undefined)}
        onRefreshHealth={vi.fn().mockResolvedValue(undefined)}
        onRunAgent={vi.fn().mockResolvedValue(undefined)}
      />
    );

    expect(screen.getByText(/تم تنفيذ المهمة بنجاح/)).toBeInTheDocument();
    fireEvent.click(screen.getByText("فتح الملف الناتج"));
    expect(openPath).toHaveBeenCalledWith("D:\\Soony\\outputs\\report.docx");

    // Clicking a mission preset populates input cleanly
    fireEvent.click(screen.getByText("تصميم Photoshop"));
    const goalInput = screen.getByPlaceholderText(/افتحي Excel/) as HTMLInputElement;
    expect(goalInput.value).toContain("فوتوشوب");
  });

  it("CommandPalette displays Quick Jump destinations when query is empty", () => {
    const onJumpTab = vi.fn();
    const onClose = vi.fn();
    render(
      <CommandPalette
        open={true}
        theme="superdesign-void"
        onClose={onClose}
        onSelectSession={vi.fn()}
        onJumpTab={onJumpTab}
      />
    );

    expect(screen.getByText("الانتقال السريع")).toBeInTheDocument();
    fireEvent.click(screen.getByText("خريطة الذاكرة"));
    expect(onJumpTab).toHaveBeenCalledWith("memory");
    expect(onClose).toHaveBeenCalled();
  });

  it("ChatView renders copy button and searchable session drawer", () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });

    render(
      <ChatView
        settings={{ theme: "superdesign-void", user_name: "محمد", speed_mode: "auto" } as any}
        sessions={[
          { id: "s1", title: "خطة البحث العميق", created_at: "", updated_at: "" },
          { id: "s2", title: "بوستر التسويق", created_at: "", updated_at: "" },
        ]}
        activeSessionId="s1"
        setActiveSessionId={vi.fn()}
        messages={[
          {
            id: "m1",
            session_id: "s1",
            role: "assistant",
            content: "ملخص جاهز للتقرير",
            provider: "gemini",
            speed_tier: "fast",
          },
        ]}
        onCreateSession={vi.fn().mockResolvedValue(undefined)}
        onSendChat={vi.fn().mockResolvedValue(null)}
        onRefresh={vi.fn().mockResolvedValue(undefined)}
        onShowToast={vi.fn()}
      />
    );

    fireEvent.click(screen.getByLabelText("نسخ الرد"));
    expect(writeText).toHaveBeenCalledWith("ملخص جاهز للتقرير");

    fireEvent.click(screen.getByRole("button", { name: /السجل/ }));
    expect(screen.getAllByText("خطة البحث العميق")).toHaveLength(2);
    const searchInput = screen.getByPlaceholderText("بحث في المحادثات...");
    fireEvent.change(searchInput, { target: { value: "بوستر" } });
    expect(screen.getByText("بوستر التسويق")).toBeInTheDocument();
    expect(screen.getAllByText("خطة البحث العميق")).toHaveLength(1);
    fireEvent.change(searchInput, { target: { value: "كلمة غير موجودة" } });
    expect(screen.getByText("لا توجد محادثات مطابقة")).toBeInTheDocument();
  });

  it("useSoonyStore tracks agentCurrentStep and agentLastResult on agent_finished", async () => {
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
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({ ok: true, json: async () => ({}) })) as unknown as typeof fetch
    );

    const { result } = renderHook(() => useSoonyStore("full"));
    await act(async () => {
      await Promise.resolve();
    });

    await act(async () => {
      wsInstance?.onmessage?.({
        data: JSON.stringify({
          type: "agent_plan",
          payload: { goal: "تقرير Word", steps: [{ step: 1, action: "word_design", description: "كتابة" }] },
        }),
      });
      wsInstance?.onmessage?.({
        data: JSON.stringify({
          type: "agent_step",
          payload: { step: 1, total: 1, description: "كتابة" },
        }),
      });
    });

    expect(result.current.agentCurrentStep).toBe(1);

    await act(async () => {
      wsInstance?.onmessage?.({
        data: JSON.stringify({
          type: "agent_finished",
          payload: { ok: true, state: "succeeded", message: "تم بنجاح", output_path: "D:\\Soony\\outputs\\t.docx" },
        }),
      });
    });

    expect(result.current.agentPlan).toBeNull();
    expect(result.current.agentLastResult?.ok).toBe(true);
    expect(result.current.agentLastResult?.goal).toBe("تقرير Word");
    expect(result.current.agentLastResult?.output_path).toBe("D:\\Soony\\outputs\\t.docx");
  });

  it("HomeView renders autonomous agentClarification prompt and fires onRespondClarification", () => {
    const onRespondClarification = vi.fn();
    render(
      <HomeView
        settings={{ theme: "superdesign-void", user_name: "محمد", gemini_api_key_configured: true } as any}
        health={{ wake_model_ready: true, total_soony_ram_mb: 500 } as any}
        phase="standby"
        phaseDetail="في الانتظار"
        micLevel={0}
        audioDevices={{ input_name: "Mic", output_name: "Spk" }}
        agentClarification={{
          id: "c1",
          original_goal: "اعملي بحث عن الطاقة الشمسية",
          kind: "missing_format",
          question: "تحب أعملهولك في ملف إيه بالظبط؟",
          options: [
            { id: "word", label: "ملف Word (.docx) منسق", resolved_goal: "w [OUT_FORMAT:word]" },
            { id: "pdf", label: "ملف PDF جاهز", resolved_goal: "p [OUT_FORMAT:pdf]" },
          ],
        }}
        onRespondClarification={onRespondClarification}
        onWake={vi.fn()}
        onCancel={vi.fn()}
        onUpdateSettings={vi.fn().mockResolvedValue(undefined)}
        onRefreshHealth={vi.fn().mockResolvedValue(undefined)}
        onRunAgent={vi.fn().mockResolvedValue(undefined)}
      />
    );

    expect(screen.getByText("سوني بتستأذنك قبل البدء")).toBeInTheDocument();
    expect(screen.getByText("تحب أعملهولك في ملف إيه بالظبط؟")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "ملف Word (.docx) منسق" }));
    expect(onRespondClarification).toHaveBeenCalledWith("word");
  });
});
