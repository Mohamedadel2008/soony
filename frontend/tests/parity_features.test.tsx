import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { CommandPalette } from "../src/components/CommandPalette";
import { ChatView } from "../src/components/ChatView";
import { FeatureGuideView } from "../src/components/FeatureGuideView";
import { HomeView } from "../src/components/HomeView";
import { HyperSpeedLoader } from "../src/components/HyperSpeedLoader";
import { LightRays } from "../src/components/LightRays";
import { LicenseGateOverlay } from "../src/components/LicenseGateOverlay";
import { LogsHealthView } from "../src/components/LogsHealthView";
import { MiniOrbOverlay } from "../src/components/MiniOrbOverlay";
import { ModeBriefingOverlay } from "../src/components/ModeBriefingOverlay";
import { SettingsView } from "../src/components/SettingsView";
import { SkillsView } from "../src/components/SkillsView";
import { WorkspaceView } from "../src/components/WorkspaceView";

vi.mock("mermaid", () => ({
  default: {
    initialize: vi.fn(),
    render: vi.fn(async (_id: string, code: string) => ({
      svg: `<svg data-testid="mermaid-svg"><text>${code}</text></svg>`,
    })),
  },
}));

describe("AYO parity features (Skills, Mermaid, Transform, Affordances, Island, Briefing)", () => {
  it("SkillsView loads skill catalog, runs a skill, and shows result", async () => {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.includes("/skills/run") && init?.method === "POST") {
        return {
          ok: true,
          json: async () => ({ ok: true, text: "الجهاز: WIN-PC · 16 GB RAM" }),
        } as Response;
      }
      if (url.includes("/skills")) {
        return {
          ok: true,
          json: async () => ({
            total: 1,
            skills: [
              {
                id: "system.specs",
                family: "system",
                title_ar: "مواصفات الجهاز",
                description_ar: "يعرض المعالج والرام",
                examples: ["مواصفات جهازي"],
                dangerous: false,
                requires_confirm: false,
                args_hint: "",
                runs: 2,
              },
            ],
          }),
        } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);
    const onShowToast = vi.fn();

    render(<SkillsView settings={{ theme: "aurora-light" } as any} onShowToast={onShowToast} />);

    await waitFor(() => {
      expect(screen.getByText("مواصفات الجهاز")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "تشغيل مواصفات الجهاز" }));
    fireEvent.click(screen.getByRole("button", { name: "تشغيل" }));

    await waitFor(() => {
      expect(screen.getByText(/16 GB RAM/)).toBeInTheDocument();
      expect(onShowToast).toHaveBeenCalledWith("مواصفات الجهاز: تمت بنجاح");
    });
  });

  it("ChatView renders Mermaid diagrams lazily alongside formatted Markdown and exports conversation", async () => {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/outputs") && init?.method === "POST") {
        return { ok: true, json: async () => ({ id: "o1" }) } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);
    const onShowToast = vi.fn();

    render(
      <ChatView
        settings={{ theme: "aurora-light", user_name: "محمد", speed_mode: "auto" } as any}
        phase="standby"
        sessions={[{ id: "s1", title: "مخطط", created_at: "", updated_at: "" }]}
        activeSessionId="s1"
        setActiveSessionId={vi.fn()}
        messages={[
          {
            id: "m1",
            session_id: "s1",
            role: "assistant",
            content: "أهلاً **محمد**\n```mermaid\ngraph TD; A-->B;\n```",
          },
        ]}
        onCreateSession={vi.fn().mockResolvedValue(undefined)}
        onSendChat={vi.fn().mockResolvedValue(null)}
        onRefresh={vi.fn().mockResolvedValue(undefined)}
        onShowToast={onShowToast}
      />
    );

    expect(screen.getByText("محمد")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByTestId("mermaid-svg")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByTitle("تصدير المحادثة إلى PDF"));
    await waitFor(() => {
      expect(onShowToast).toHaveBeenCalledWith(expect.stringContaining("PDF"));
    });
  });

  it("HomeView shows live app affordances and executes Context Transform", async () => {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/affordances/current")) {
        return {
          ok: true,
          json: async () => ({
            process_name: "code.exe",
            title: "App.tsx",
            is_browser: false,
            suggestions: ["راجع الكود لأي أخطاء"],
          }),
        } as Response;
      }
      if (url.endsWith("/text/transform") && init?.method === "POST") {
        return { ok: true, json: async () => ({ result: "مرحبا بالعالم" }) } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);
    const onQuickPrompt = vi.fn();

    render(
      <HomeView
        settings={{ theme: "aurora-light", user_name: "محمد" } as any}
        health={{ wake_model_ready: true, total_soony_ram_mb: 700 } as any}
        phase="standby"
        phaseDetail=""
        micLevel={0.1}
        audioDevices={{ input_name: "Mic", output_name: "Spk" }}
        onWake={vi.fn()}
        onCancel={vi.fn()}
        onUpdateSettings={vi.fn().mockResolvedValue(undefined)}
        onRefreshHealth={vi.fn().mockResolvedValue(undefined)}
        onRunAgent={vi.fn().mockResolvedValue(undefined)}
        onQuickPrompt={onQuickPrompt}
      />
    );

    await waitFor(() => {
      expect(screen.getByText("راجع الكود لأي أخطاء")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText("راجع الكود لأي أخطاء"));
    expect(onQuickPrompt).toHaveBeenCalledWith("راجع الكود لأي أخطاء");

    const box = screen.getByPlaceholderText(/الصق النص هنا/);
    fireEvent.change(box, { target: { value: "Hello world" } });
    fireEvent.click(screen.getByRole("button", { name: "ترجمة للعربية" }));

    await waitFor(() => {
      expect(screen.getByText("مرحبا بالعالم")).toBeInTheDocument();
    });
  });

  it("MiniOrbOverlay expands Desktop Island Task Dock & ModeBriefingOverlay renders routine info", () => {
    const resizeOrb = vi.fn();
    window.soonyDesktop = { resizeOrb } as any;
    const onCancelAgent = vi.fn();

    render(
      <MiniOrbOverlay
        phase="thinking"
        phaseDetail="بشتغل..."
        micLevel={0.2}
        settings={{ theme: "aurora-light", gaming_mode: false } as any}
        agentStepText="خطوة 1/3: فتح Excel"
        onWake={vi.fn()}
        onCancel={vi.fn()}
        onToggleMute={vi.fn()}
        onCancelAgent={onCancelAgent}
      />
    );

    expect(screen.getByText("خطوة 1/3: فتح Excel")).toBeInTheDocument();
    expect(resizeOrb).toHaveBeenCalledWith(420, 140);
    expect(screen.getByLabelText("إنهاء")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "إيقاف" }));
    expect(onCancelAgent).toHaveBeenCalledTimes(1);

    const onDismiss = vi.fn();
    render(
      <ModeBriefingOverlay
        briefing={{
          routine_id: "r1",
          routine_name: "وضع البرمجة",
          gaming_mode: false,
          launched: ["code"],
          system_hint: "تحليل عميق للأكواد",
          open_tasks: [{ id: "t1", title: "إصلاح الاختبار", priority: "high" }],
          open_tasks_count: 1,
          pending_reminders_count: 0,
        }}
        settings={{ theme: "midnight-dark" } as any}
        onDismiss={onDismiss}
        onOpenWorkspace={vi.fn()}
        onAskPrompt={vi.fn()}
      />
    );
    expect(screen.getByText("وضع البرمجة")).toBeInTheDocument();
    expect(screen.getByText("إصلاح الاختبار")).toBeInTheDocument();

    render(<FeatureGuideView settings={{ theme: "aurora-light" } as any} onTryPrompt={vi.fn()} />);
    expect(screen.getByText(/محرك المهارات الفورية/)).toBeInTheDocument();
  });

  it("CommandPalette finds & runs skills and workflows, and WorkspaceView shows Pomodoro + Smart Clipboard", async () => {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.includes("/skills/run") && init?.method === "POST") {
        return { ok: true, json: async () => ({ ok: true, text: "82% متصل بالشاحن" }) } as Response;
      }
      if (url.includes("/workflows/wf-cp/run") && init?.method === "POST") {
        return { ok: true, json: async () => ({ ok: true, count: 2 }) } as Response;
      }
      if (url.includes("/skills?")) {
        return {
          ok: true,
          json: async () => ({
            skills: [
              {
                id: "system.battery",
                family: "system",
                title_ar: "حالة البطارية",
                description_ar: "يعرض نسبة البطارية",
                examples: [],
                dangerous: false,
                requires_confirm: false,
                args_hint: "",
                runs: 0,
              },
            ],
          }),
        } as Response;
      }
      if (url.includes("/search?")) {
        return {
          ok: true,
          json: async () => ({
            sessions: [],
            memories: [],
            tasks: [],
            outputs: [],
            workflows: [{ id: "wf-cp", name: "سلسلة البطارية", description: "فحص", steps: [], run_count: 1, created_at: "" }],
          }),
        } as Response;
      }
      if (url.includes("/clipboard/history")) {
        return {
          ok: true,
          json: async () => [
            {
              id: "clip-1",
              content: "https://github.com/soony",
              preview: "https://github.com/soony",
              kind: "url",
              source_app: "chrome.exe",
              pinned: 1,
              created_at: "",
            },
          ],
        } as Response;
      }
      if (url.includes("/activity")) {
        return { ok: true, json: async () => ({ days: 1, total_minutes: 0, top_apps: [], by_category: [] }) } as Response;
      }
      if (url.includes("/gmail")) {
        return { ok: true, json: async () => ({ enabled: false, items: [] }) } as Response;
      }
      return { ok: true, json: async () => [] } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);
    const onShowToast = vi.fn();

    render(
      <CommandPalette
        open={true}
        onClose={vi.fn()}
        onSelectSession={vi.fn()}
        onJumpTab={vi.fn()}
        onShowToast={onShowToast}
      />
    );
    fireEvent.change(screen.getByPlaceholderText(/ابحث في المحادثات، المهارات/), { target: { value: "البطارية" } });
    await waitFor(() => {
      expect(screen.getByText("حالة البطارية")).toBeInTheDocument();
      expect(screen.getByText("سلسلة البطارية")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText("حالة البطارية"));
    await waitFor(() => {
      expect(onShowToast).toHaveBeenCalledWith(expect.stringContaining("82% متصل بالشاحن"));
    });
    fireEvent.click(screen.getByText("سلسلة البطارية"));
    await waitFor(() => {
      expect(onShowToast).toHaveBeenCalledWith(expect.stringContaining("سلسلة البطارية"));
    });

    render(<WorkspaceView settings={{ theme: "aurora-light" } as any} workspaceTick={0} onShowToast={onShowToast} />);
    await waitFor(() => {
      expect(screen.getByText("25:00")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: "15د" }));
    expect(screen.getByText("15:00")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "تقرير يومي PDF" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /الحافظة الذكية/ }));
    await waitFor(() => {
      expect(screen.getByText("https://github.com/soony")).toBeInTheDocument();
    });
  });

  it("SkillsView switches to Workflows tab, runs a workflow, and LogsHealthView displays skill analytics", async () => {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.includes("/workflows/wf-1/run") && init?.method === "POST") {
        return {
          ok: true,
          json: async () => ({
            ok: true,
            results: [{ skill_id: "system.time", title_ar: "الوقت", ok: true, text: "21:30" }],
          }),
        } as Response;
      }
      if (url.endsWith("/workflows")) {
        return {
          ok: true,
          json: async () => [
            {
              id: "wf-1",
              name: "فحص صباحي",
              description: "فحص سريع",
              steps: [{ skill_id: "system.time" }],
              run_count: 1,
              created_at: "",
            },
          ],
        } as Response;
      }
      if (url.includes("/skills/analytics")) {
        return {
          ok: true,
          json: async () => ({
            total_skills: 100,
            total_runs: 7,
            top_skills: [{ id: "system.specs", title_ar: "مواصفات الجهاز", runs: 5 }],
            by_family: { system: 5, tools: 2 },
          }),
        } as Response;
      }
      if (url.includes("/skills")) {
        return { ok: true, json: async () => ({ total: 1, skills: [{ id: "system.time", family: "system", title_ar: "الوقت", description_ar: "الوقت", examples: [], dangerous: false, requires_confirm: false, args_hint: "", runs: 0 }] }) } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);
    const onShowToast = vi.fn();

    render(<SkillsView settings={{ theme: "aurora-light" } as any} onShowToast={onShowToast} />);
    await waitFor(() => {
      expect(screen.getByText(/سلاسل الأتمتة/)).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /سلاسل الأتمتة/ }));
    expect(screen.getByText("فحص صباحي")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "تشغيل سلسلة فحص صباحي" }));
    await waitFor(() => {
      expect(screen.getByText("21:30")).toBeInTheDocument();
    });

    render(
      <LogsHealthView
        settings={{ theme: "aurora-light" } as any}
        health={{ total_soony_ram_mb: 760, backend_ram_mb: 250, electron_ram_mb: 510, ram_budget_mb: 1024, within_budget: true, backend_cpu_pct: 2, system_cpu_pct: 10, system_ram_pct: 40, last_provider: "gemini", last_latency_ms: 400, phase: "standby" } as any}
        logs={[]}
        onClearLogsLocal={vi.fn()}
      />
    );
    await waitFor(() => {
      expect(screen.getByText(/تحليلات المهارات \(100\)/)).toBeInTheDocument();
      expect(screen.getByText("مواصفات الجهاز")).toBeInTheDocument();
      expect(screen.getByText("system: 5")).toBeInTheDocument();
    });
  });

  it("Superdesign Void theme, LightRays, and HyperSpeedLoader integrate cleanly in Desktop UI", () => {
    const { container } = render(
      <div className="relative w-full h-64">
        <LightRays raysOrigin="top-center" raysColor="#FF4500" followMouse={true} />
        <HyperSpeedLoader title="Velocity Active" subtitle="Neural Sync" isDark={true} isVoid={true} latencyMs={14} />
      </div>
    );
    expect(container.querySelector('[data-testid="light-rays-bg"]')).toBeInTheDocument();
    expect(screen.getByText("Velocity Active")).toBeInTheDocument();
    expect(screen.getByText("LATENCY: 14ms")).toBeInTheDocument();

    const onUpdateSettings = vi.fn().mockResolvedValue(undefined);
    render(
      <SettingsView
        settings={{
          theme: "aurora-light",
          wake_word: "Soony",
          wake_cue_text: "معاك يا حبي",
          mic_gain: 1.6,
          wake_sensitivity: 0.72,
          noisy_room_mode: false,
          barge_in_enabled: true,
          voice_reply_enabled: true,
          ollama_model: "qwen2.5:0.5b",
          ollama_enabled: true,
          privacy_blacklist: [],
          hotkeys: { wake: "Ctrl+Shift+Space", silent_ask: "Alt+Shift+S", incognito: "Ctrl+Shift+P", mute_mic: "Ctrl+Shift+M", gaming_mode: "Ctrl+Shift+G", cancel: "Escape" },
        } as any}
        micLevel={0.1}
        audioDevices={{ input_name: "Mic", output_name: "Spk" }}
        onUpdateSettings={onUpdateSettings}
        onRefresh={vi.fn().mockResolvedValue(undefined)}
      />
    );
    fireEvent.click(screen.getByText("Superdesign Void"));
    expect(onUpdateSettings).toHaveBeenCalledWith({ theme: "superdesign-void" });

    render(
      <HomeView
        settings={{ theme: "superdesign-void", user_name: "محمد", city: "Cairo" } as any}
        health={{ wake_model_ready: true, total_soony_ram_mb: 720 } as any}
        phase="thinking"
        phaseDetail="تحليل الطلب"
        micLevel={0.2}
        audioDevices={{ input_name: "Mic", output_name: "Spk" }}
        onWake={vi.fn()}
        onCancel={vi.fn()}
        onUpdateSettings={onUpdateSettings}
        onRefreshHealth={vi.fn().mockResolvedValue(undefined)}
        onRunAgent={vi.fn().mockResolvedValue(undefined)}
      />
    );
    expect(screen.getByText("سوني · المساعد الشخصي الذكي")).toBeInTheDocument();
    expect(screen.getByText("محرك فائق السرعة")).toBeInTheDocument();
    expect(screen.getByText("01")).toBeInTheDocument();
    expect(screen.getByText("02")).toBeInTheDocument();
  });

  it("ChatView renders inline image and video previews and SettingsView shows Cloud DB + 60m/day GitHub Self-Learner", () => {
    const { container } = render(
      <ChatView
        settings={{ theme: "superdesign-void", user_name: "محمد", speed_mode: "auto", screen_awareness: true } as any}
        sessions={[{ id: "s1", title: "اختبار الوسائط", created_at: "", updated_at: "" }]}
        activeSessionId="s1"
        setActiveSessionId={vi.fn()}
        messages={[
          {
            id: "m1",
            session_id: "s1",
            role: "assistant",
            content:
              "عملتلك الصورة والفيديو:\nD:\\Soony\\data\\outputs\\images\\cat.png\nD:\\Soony\\data\\outputs\\videos\\space.mp4",
          },
        ]}
        onCreateSession={vi.fn().mockResolvedValue(undefined)}
        onSendChat={vi.fn().mockResolvedValue(null)}
        onNewChat={vi.fn()}
        onRefresh={vi.fn()}
        onSaveMemory={vi.fn().mockResolvedValue(undefined)}
        onSaveOutput={vi.fn().mockResolvedValue(undefined)}
        onCreateTask={vi.fn().mockResolvedValue(undefined)}
      />
    );
    const imgEl = container.querySelector('img[src*="/media/file?path="]');
    const vidEl = container.querySelector('video[src*="/media/file?path="]');
    expect(imgEl).toBeInTheDocument();
    expect(vidEl).toBeInTheDocument();
    expect(imgEl?.getAttribute("src")).toContain("cat.png");
    expect(vidEl?.getAttribute("src")).toContain("space.mp4");

    render(
      <SettingsView
        settings={{ theme: "superdesign-void", user_name: "محمد", privacy_blacklist: [], hotkeys: { wake: "Ctrl+Shift+Space", silent_ask: "Alt+Shift+S", incognito: "Ctrl+Shift+P", mute_mic: "Ctrl+Shift+M", gaming_mode: "Ctrl+Shift+G", cancel: "Escape" } } as any}
        micLevel={0.1}
        audioDevices={{ input_name: "Mic", output_name: "Spk" }}
        onUpdateSettings={vi.fn().mockResolvedValue(undefined)}
        onRefresh={vi.fn().mockResolvedValue(undefined)}
      />
    );
    expect(screen.getByText(/ربط كل نسخ Soony بقاعدة بيانات سحابية واحدة/)).toBeInTheDocument();
    expect(screen.getByText(/التعلم الذاتي والتصفح التلقائي لـ GitHub/)).toBeInTheDocument();
    expect(screen.getByText(/مستودع المشروع/)).toBeInTheDocument();
  });

  it("LicenseGateOverlay enforces 3-strike IP mismatch flow and unlocks with valid code", async () => {
    let callCount = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/license/activate") && init?.method === "POST") {
        callCount += 1;
        if (callCount === 1) {
          return {
            ok: true,
            json: async () => ({
              ok: false,
              activated: false,
              locked: false,
              app_locked: false,
              attempt: 1,
              error_code: "ip_mismatch",
              message: "الكود ده مربوط بـ IP تاني حالياً.",
            }),
          } as Response;
        }
        if (callCount === 2) {
          return {
            ok: true,
            json: async () => ({
              ok: false,
              activated: false,
              locked: false,
              app_locked: false,
              attempt: 2,
              whatsapp: "@mo7amed3dl",
              error_code: "contact_author",
              message: "لو أنت مختبر مصرّح بيه تواصل مع @mo7amed3dl.",
            }),
          } as Response;
        }
        if (callCount === 3) {
          return {
            ok: true,
            json: async () => ({
              ok: false,
              activated: false,
              locked: true,
              app_locked: true,
              attempt: 3,
              whatsapp: "@mo7amed3dl",
              error_code: "app_locked_violation",
              message: "تم قفل تشغيل تطبيق سوني على هذه النسخة.",
            }),
          } as Response;
        }
        return {
          ok: true,
          json: async () => ({
            ok: true,
            activated: true,
            attempt: 0,
            code: "ZX89CV12",
            bound_ip: "192.168.1.50",
            message: "تم تفعيل النسخة بنجاح على هذا الجهاز!",
          }),
        } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);

    const onActivated = vi.fn(async () => {});
    const onShowToast = vi.fn();
    render(
      <LicenseGateOverlay
        status={{
          activated: false,
          bound_ip: "",
          current_ip: "192.168.1.50",
          needs_activation: true,
          app_locked: false,
          mismatch_attempts: 0,
          total_codes: 100,
          standard_codes: 50,
          online_codes: 50,
          version: "1.4.18",
        }}
        onActivated={onActivated}
        onShowToast={onShowToast}
      />,
    );

    const input = screen.getByLabelText(/كود التفعيل/) as HTMLInputElement;
    // Lowercase and dashes normalize cleanly to 8 uppercase alphanumeric chars
    fireEvent.change(input, { target: { value: "ab-12cd34" } });
    expect(input.value).toBe("AB12CD34");

    // Mixed-case & special symbols (admin format) are preserved intact without destroying case/symbols
    fireEvent.change(input, { target: { value: "AdmTest/9988!?" } });
    expect(input.value).toBe("AdmTest/9988!?");
    fireEvent.change(input, { target: { value: "ab-12cd34" } });
    expect(input.value).toBe("AB12CD34");

    fireEvent.click(screen.getByRole("button", { name: /تفعيل النسخة وفتح التطبيق/ }));
    await waitFor(() => {
      expect(screen.getByText(/الكود ده مربوط بـ IP تاني/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /تفعيل النسخة وفتح التطبيق/ }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /نسخ @mo7amed3dl/ })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /تفعيل النسخة وفتح التطبيق/ }));
    await waitFor(() => {
      expect(screen.getByText(/تم قفل تشغيل هذه النسخة من سوني/)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /فتح القفل بكود مصرّح/ })).toBeInTheDocument();
    });

    fireEvent.change(input, { target: { value: "zx89cv12" } });
    fireEvent.click(screen.getByRole("button", { name: /فتح القفل بكود مصرّح/ }));
    await waitFor(() => {
      expect(onActivated).toHaveBeenCalledTimes(4);
      expect(onActivated).toHaveBeenLastCalledWith(
        expect.objectContaining({
          ok: true,
          activated: true,
          code: "ZX89CV12",
          bound_ip: "192.168.1.50",
        }),
      );
      expect(onShowToast).toHaveBeenCalledWith("تم تفعيل النسخة بنجاح على هذا الجهاز!");
    });
  });

  it("SettingsView displays 100-code 1-IP license telemetry and checks app updates", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/license/status")) {
        return {
          ok: true,
          json: async () => ({
            total_codes: 100,
            standard_codes: 0,
            online_codes: 100,
            activated: true,
            activated_code: "AB12CD34",
            bound_ip: "192.168.1.50",
            current_ip: "192.168.1.50",
            needs_activation: false,
            app_locked: false,
            mismatch_attempts: 0,
            version: "1.4.19",
          }),
        } as Response;
      }
      if (url.includes("/app/check-updates")) {
        return {
          ok: true,
          json: async () => ({
            current_version: "1.4.7",
            latest_version: "1.4.7",
            update_available: false,
            release_url: "https://github.com/Mohamedadel2008/soony/releases/tag/v1.4.7",
            message: "أنت على أحدث إصدار حالياً (1.4.7)",
          }),
        } as Response;
      }
      if (url.includes("/license/activate") && init?.method === "POST") {
        return {
          ok: true,
          json: async () => ({
            ok: true,
            activated: true,
            attempt: 0,
            code: "EF56GH78",
            bound_ip: "192.168.1.50",
            message: "تم تفعيل النسخة بنجاح!",
          }),
        } as Response;
      }
      if (url.includes("/skills/catalog")) return { ok: true, json: async () => ({ total: 169, skills: [] }) } as Response;
      if (url.includes("/apps/catalog")) return { ok: true, json: async () => ({ total: 10 }) } as Response;
      if (url.includes("/db/stats")) return { ok: true, json: async () => ({ fts5_enabled: true, memories: 10 }) } as Response;
      if (url.includes("/cloud-db/status")) return { ok: true, json: async () => ({ configured: false }) } as Response;
      if (url.includes("/learning/status")) return { ok: true, json: async () => ({ target_minutes: 60 }) } as Response;
      if (url.includes("/learning/directives") || url.includes("/learning/repos")) return { ok: true, json: async () => ({ items: [] }) } as Response;
      if (url.includes("/git/status")) return { ok: true, json: async () => ({ initialized: true }) } as Response;
      return { ok: true, json: async () => ({}) } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);

    const onRefresh = vi.fn(async () => {});
    const onShowToast = vi.fn();
    render(
      <SettingsView
        settings={{
          theme: "superdesign-void",
          user_name: "محمد",
          privacy_blacklist: [],
          hotkeys: {
            wake: "Ctrl+Shift+Space",
            silent_ask: "Alt+Shift+S",
            incognito: "Ctrl+Shift+P",
            mute_mic: "Ctrl+Shift+M",
            gaming_mode: "Ctrl+Shift+G",
            cancel: "Escape",
          },
        } as any}
        micLevel={0}
        audioDevices={{ input_name: "Mic", output_name: "Speaker" }}
        onUpdateSettings={async () => {}}
        onRefresh={onRefresh}
        onShowToast={onShowToast}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText(/التفعيل والترخيص · 100 كود سحابي أونلاين/)).toBeInTheDocument();
      expect(screen.getByText("AB12CD34")).toBeInTheDocument();
      expect(screen.getByTestId("license-codes-telemetry")).toHaveTextContent("100 كود سحابي أونلاين");
      expect(screen.getByTestId("license-codes-telemetry")).toHaveTextContent("أونلاين سحابي: 100");
      expect(screen.getByTestId("license-codes-telemetry")).toHaveTextContent("محلي: 0");
    });

    fireEvent.click(screen.getByRole("button", { name: /التحقق من التحديثات/ }));
    await waitFor(() => {
      expect(screen.getByText("أنت على أحدث إصدار")).toBeInTheDocument();
      expect(screen.getByRole("link", { name: /صفحة الإصدار على GitHub/ })).toHaveAttribute(
        "href",
        "https://github.com/Mohamedadel2008/soony/releases/tag/v1.4.7",
      );
    });

    const licInput = screen.getByLabelText("كود التفعيل اليدوي") as HTMLInputElement;
    fireEvent.change(licInput, { target: { value: "ef56gh78" } });
    fireEvent.click(screen.getByRole("button", { name: /تفعيل النسخة/ }));
    await waitFor(() => {
      expect(screen.getByText("تم تفعيل النسخة بنجاح!")).toBeInTheDocument();
      expect(onShowToast).toHaveBeenCalledWith("تم تفعيل النسخة بنجاح!");
    });
  });
});
