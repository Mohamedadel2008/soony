import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { HomeView } from "../src/components/HomeView";
import { WorkspaceView } from "../src/components/WorkspaceView";
import { setRuntimeConfig } from "../src/utils/api";

const SAMPLE_DOCS = [
  {
    name: "ai_healthcare_report.docx",
    stem: "ai_healthcare_report",
    title: "الذكاء الاصطناعي في الرعاية الصحية",
    path: "D:\\Soony\\data\\outputs\\ai_healthcare_report.docx",
    ext: ".docx",
    kind: "docx",
    size_kb: 245.4,
    estimated_pages: 45,
    mtime: 1734400000,
    modified_at: "2026-12-16T22:00:00",
    media_url: "/media/file?path=D%3A%5CSoony%5Cdata%5Coutputs%5Cai_healthcare_report.docx",
  },
  {
    name: "renewable_energy_2026.pdf",
    stem: "renewable_energy_2026",
    title: "تقرير الطاقة المتجددة الشامل",
    path: "D:\\Soony\\data\\outputs\\renewable_energy_2026.pdf",
    ext: ".pdf",
    kind: "pdf",
    size_kb: 512.0,
    estimated_pages: 72,
    mtime: 1734390000,
    modified_at: "2026-12-16T19:00:00",
    media_url: "/media/file?path=D%3A%5CSoony%5Cdata%5Coutputs%5Crenewable_energy_2026.pdf",
  },
  {
    name: "notes_summary.md",
    stem: "notes_summary",
    title: "ملخص الأمن السيبراني",
    path: "D:\\Soony\\data\\outputs\\notes_summary.md",
    ext: ".md",
    kind: "md",
    size_kb: 38.2,
    estimated_pages: 18,
    mtime: 1734380000,
    modified_at: "2026-12-16T16:00:00",
    media_url: "",
  },
];

describe("Document Continuation & 50-300+ Page Research UI", () => {
  afterEach(() => {
    setRuntimeConfig({
      apiBase: "http://127.0.0.1:8765",
      wsBase: "ws://127.0.0.1:8765/ws",
      apiToken: "",
    });
    vi.unstubAllGlobals();
  });

  it("WorkspaceView lists recent generated documents with page badges, triggers POST /outputs/continue, and launches 60+ page research", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/outputs/documents")) {
        return {
          ok: true,
          json: async () => ({ ok: true, documents: SAMPLE_DOCS, total: SAMPLE_DOCS.length }),
        } as Response;
      }
      if (url.endsWith("/outputs/continue") && init?.method === "POST") {
        return {
          ok: true,
          json: async () => ({
            ok: true,
            started: true,
            message: "بدأت استكمال وتوسيع الملف (+50 صفحة) قدامك وهقولك أول ما يخلص.",
          }),
        } as Response;
      }
      if (url.endsWith("/agent/run") && init?.method === "POST") {
        return { ok: true, json: async () => ({ ok: true, started: true }) } as Response;
      }
      if (url.includes("/activity")) {
        return { ok: true, json: async () => ({ days: 1, total_minutes: 5, top_apps: [], by_category: [] }) } as Response;
      }
      if (url.includes("/gmail")) {
        return { ok: true, json: async () => ({ enabled: false, items: [] }) } as Response;
      }
      return { ok: true, json: async () => [] } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);
    const onShowToast = vi.fn();

    render(
      <WorkspaceView
        settings={{ theme: "superdesign-void", user_name: "محمد" } as any}
        workspaceTick={0}
        onShowToast={onShowToast}
      />
    );

    // Overview shows recent documents with page badges and continue buttons
    await waitFor(() => {
      expect(screen.getByText("الذكاء الاصطناعي في الرعاية الصحية")).toBeInTheDocument();
      expect(screen.getByText("~45 صفحة")).toBeInTheDocument();
      expect(screen.getByText("~72 صفحة")).toBeInTheDocument();
    });

    // Switch to Outputs tab
    fireEvent.click(screen.getByRole("button", { name: /^المخرجات \(\d+\)/ }));

    await waitFor(() => {
      expect(screen.getByText("ملخص الأمن السيبراني")).toBeInTheDocument();
      expect(screen.getByText("~18 صفحة")).toBeInTheDocument();
    });

    // Click "كمّل / وسّع (+صفحات)" on the first document
    const extendButtons = screen.getAllByRole("button", { name: /كمّل \/ وسّع/ });
    fireEvent.click(extendButtons[0]);

    const dialog = await screen.findByRole("dialog", { name: "استكمال وتوسيع الملف أو البحث" });
    expect(dialog).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "+50 صفحة" }));
    fireEvent.change(screen.getByLabelText("توجيه مخصص للاستكمال"), {
      target: { value: "أضيفي فصولاً عن التشخيص الطبي بالأشعة" },
    });
    fireEvent.click(screen.getByRole("button", { name: /ابدأ الاستكمال \(\+50 صفحة\)/ }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "http://127.0.0.1:8765/outputs/continue",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            path: SAMPLE_DOCS[0].path,
            extend_pages: 50,
            instruction: "أضيفي فصولاً عن التشخيص الطبي بالأشعة",
          }),
        })
      );
      expect(onShowToast).toHaveBeenCalledWith(
        expect.stringContaining("+50 صفحة")
      );
    });

    // Launch a 120-page PDF deep research from OutputsPanel
    fireEvent.change(screen.getByLabelText("موضوع البحث الطويل"), {
      target: { value: "الذكاء الاصطناعي في التعليم" },
    });
    fireEvent.change(screen.getByLabelText("صيغة البحث الطويل"), {
      target: { value: "pdf" },
    });
    fireEvent.click(screen.getByRole("button", { name: "120 صفحة" }));
    fireEvent.click(screen.getByRole("button", { name: /إنشاء بحث 60\+ صفحة/ }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "http://127.0.0.1:8765/agent/run",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            goal: "اعملي بحث عميق 120 صفحة عن الذكاء الاصطناعي في التعليم واكتبيه في ملف PDF منسق بالمصادر",
          }),
        })
      );
      expect(onShowToast).toHaveBeenCalledWith(expect.stringContaining("120 صفحة"));
    });
  });

  it("HomeView shows 60+ page & continuation presets, recent documents strip, and extends last result output", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/outputs/documents")) {
        return {
          ok: true,
          json: async () => ({ ok: true, documents: [SAMPLE_DOCS[0]], total: 1 }),
        } as Response;
      }
      if (url.endsWith("/outputs/continue") && init?.method === "POST") {
        return {
          ok: true,
          json: async () => ({
            ok: true,
            started: true,
            message: "بدأت استكمال الملف (+25 صفحة) ✓",
          }),
        } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);
    const onShowToast = vi.fn();

    render(
      <HomeView
        settings={{ theme: "superdesign-void", user_name: "محمد" } as any}
        health={{ wake_model_ready: true, total_soony_ram_mb: 480 } as any}
        phase="standby"
        phaseDetail=""
        micLevel={0}
        audioDevices={{ input_name: "Mic", output_name: "Spk" }}
        agentLastResult={{
          ok: true,
          goal: "بحث الذكاء الاصطناعي",
          message: "تم إنشاء التقرير",
          output_path: SAMPLE_DOCS[1].path,
        }}
        onWake={vi.fn()}
        onCancel={vi.fn()}
        onUpdateSettings={vi.fn().mockResolvedValue(undefined)}
        onRefreshHealth={vi.fn().mockResolvedValue(undefined)}
        onRunAgent={vi.fn().mockResolvedValue(undefined)}
        onShowToast={onShowToast}
      />
    );

    // Recent document strip + page badge
    await waitFor(() => {
      expect(screen.getByText("الذكاء الاصطناعي في الرعاية الصحية")).toBeInTheDocument();
      expect(screen.getByText("~45 ص")).toBeInTheDocument();
    });

    // Presets populate the agent goal input
    fireEvent.click(screen.getByRole("button", { name: "بحث طويل 60+ صفحة" }));
    const agentInput = screen.getByLabelText("أمر وكيل الويندوز") as HTMLInputElement;
    expect(agentInput.value).toContain("70 صفحة");

    fireEvent.click(screen.getByRole("button", { name: "استكمال آخر بحث (+30 صفحة)" }));
    expect(agentInput.value).toContain("30 صفحة");

    // Extend button on agentLastResult opens modal for SAMPLE_DOCS[1]
    const extendBtns = screen.getAllByRole("button", { name: /كمّل \/ وسّع/ });
    expect(extendBtns.length).toBeGreaterThanOrEqual(2);
    fireEvent.click(extendBtns[extendBtns.length - 1]);

    await screen.findByRole("dialog", { name: "استكمال وتوسيع الملف أو البحث" });
    fireEvent.click(screen.getByRole("button", { name: /ابدأ الاستكمال \(\+25 صفحة\)/ }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "http://127.0.0.1:8765/outputs/continue",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            path: SAMPLE_DOCS[1].path,
            extend_pages: 25,
            instruction: "",
          }),
        })
      );
      expect(onShowToast).toHaveBeenCalledWith("بدأت استكمال الملف (+25 صفحة) ✓");
    });
  });

  it("ContinueDocumentModal handles Escape close and backend error feedback cleanly", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/outputs/documents")) {
        return {
          ok: true,
          json: async () => ({ ok: true, documents: [SAMPLE_DOCS[0]], total: 1 }),
        } as Response;
      }
      if (url.endsWith("/outputs/continue") && init?.method === "POST") {
        return {
          ok: true,
          json: async () => ({ ok: false, error: "الملف المطلوب غير موجود" }),
        } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);
    const onShowToast = vi.fn();

    render(
      <HomeView
        settings={{ theme: "aurora-light", user_name: "محمد" } as any}
        health={{ wake_model_ready: true, total_soony_ram_mb: 480 } as any}
        phase="standby"
        phaseDetail=""
        micLevel={0}
        audioDevices={{ input_name: "Mic", output_name: "Spk" }}
        onWake={vi.fn()}
        onCancel={vi.fn()}
        onUpdateSettings={vi.fn().mockResolvedValue(undefined)}
        onRefreshHealth={vi.fn().mockResolvedValue(undefined)}
        onRunAgent={vi.fn().mockResolvedValue(undefined)}
        onShowToast={onShowToast}
      />
    );

    const extendBtn = await screen.findByRole("button", { name: /كمّل \/ وسّع/ });
    fireEvent.click(extendBtn);

    await screen.findByRole("dialog", { name: "استكمال وتوسيع الملف أو البحث" });
    fireEvent.click(screen.getByRole("button", { name: /ابدأ الاستكمال/ }));

    await waitFor(() => {
      expect(onShowToast).toHaveBeenCalledWith("الملف المطلوب غير موجود");
    });

    // Escape closes modal
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: "استكمال وتوسيع الملف أو البحث" })).not.toBeInTheDocument();
    });
  });
});
