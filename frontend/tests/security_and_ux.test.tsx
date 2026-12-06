import fs from "node:fs";
import path from "node:path";
import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ChatView } from "../src/components/ChatView";
import { HomeView } from "../src/components/HomeView";
import { LogsHealthView } from "../src/components/LogsHealthView";
import { SettingsView } from "../src/components/SettingsView";
import { ShortcutHelpModal } from "../src/components/ShortcutHelpModal";
import { SkillsView } from "../src/components/SkillsView";
import { WorkspaceView } from "../src/components/WorkspaceView";
import { useSoonyStore } from "../src/store/useSoonyStore";
import { apiFetch, getApiToken, setRuntimeConfig, withTokenQuery } from "../src/utils/api";

vi.mock("mermaid", () => ({
  default: {
    initialize: vi.fn(),
    render: vi.fn(async (_id: string, code: string) => ({
      svg: `<svg xmlns="http://www.w3.org/2000/svg" data-testid="mermaid-xss-svg"><script>window.__soonyXss = true;</script><foreignObject><div>XSS</div></foreignObject><g onload="alert(1)"><rect width="12" height="12" onclick="alert(2)" /><text>${code}</text></g></svg>`,
    })),
  },
}));

const BASE_SETTINGS = {
  theme: "superdesign-void",
  user_name: "محمد",
  speed_mode: "auto",
  screen_awareness: true,
  privacy_blacklist: ["password"],
  hotkeys: {
    toggle_window: "Ctrl+Shift+O",
    wake: "Ctrl+Shift+Space",
    silent_ask: "Alt+Shift+S",
    incognito: "Ctrl+Shift+P",
    mute_mic: "Ctrl+Shift+M",
    gaming_mode: "Ctrl+Shift+G",
    cancel: "Escape",
  },
} as any;

describe("Round 6 Security & UX Verification", () => {
  afterEach(() => {
    setRuntimeConfig({
      apiBase: "http://127.0.0.1:8765",
      wsBase: "ws://127.0.0.1:8765/ws",
      apiToken: "",
    });
    vi.unstubAllGlobals();
  });

  it("strips <script>, <foreignObject>, and onload/onclick XSS payloads from Mermaid SVG and forbids dangerouslySetInnerHTML", async () => {
    const chatSrc = fs.readFileSync(
      path.resolve(__dirname, "../src/components/ChatView.tsx"),
      "utf-8"
    );
    expect(chatSrc).not.toContain("dangerouslySetInnerHTML");

    const { container } = render(
      <ChatView
        settings={BASE_SETTINGS}
        phase="standby"
        sessions={[{ id: "s1", title: "اختبار التعقيم", created_at: "", updated_at: "" }]}
        activeSessionId="s1"
        setActiveSessionId={vi.fn()}
        messages={[
          {
            id: "m1",
            session_id: "s1",
            role: "assistant",
            content: "```mermaid\ngraph TD; SafeNode-->End;\n```",
          },
        ]}
        onCreateSession={vi.fn().mockResolvedValue(undefined)}
        onSendChat={vi.fn().mockResolvedValue(null)}
        onRefresh={vi.fn().mockResolvedValue(undefined)}
        onShowToast={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(container.querySelector('[data-testid="mermaid-xss-svg"]')).toBeInTheDocument();
    });

    const svg = container.querySelector('[data-testid="mermaid-xss-svg"]')!;
    expect(svg.querySelector("script")).toBeNull();
    expect(svg.querySelector("foreignObject, foreignobject")).toBeNull();
    expect(svg.querySelector("[onload]")).toBeNull();
    expect(svg.querySelector("[onclick]")).toBeNull();
    expect(svg.textContent).toContain("SafeNode-->End;");
  });

  it("renders honest offline state ('غير متصل') instead of fake green 'متصل' in HomeView and LogsHealthView", () => {
    render(
      <HomeView
        settings={BASE_SETTINGS}
        health={null}
        connectionState="offline"
        isOnline={false}
        phase="standby"
        phaseDetail=""
        micLevel={0}
        audioDevices={{ input_name: "Mic", output_name: "Spk" }}
        onWake={vi.fn()}
        onCancel={vi.fn()}
        onUpdateSettings={vi.fn().mockResolvedValue(undefined)}
        onRefreshHealth={vi.fn().mockResolvedValue(undefined)}
        onRunAgent={vi.fn().mockResolvedValue(undefined)}
      />
    );

    expect(screen.getByText("غير متصل بالخادم")).toBeInTheDocument();
    expect(screen.queryByText(/متصل بالمحرك/)).not.toBeInTheDocument();

    render(
      <LogsHealthView
        settings={BASE_SETTINGS}
        health={null}
        logs={[]}
        connectionState="offline"
        isOnline={false}
        onClearLogsLocal={vi.fn()}
      />
    );

    expect(screen.getByText("غير متصل")).toBeInTheDocument();
    expect(screen.queryByText("متصل")).not.toBeInTheDocument();
  });

  it("disables submit button while pending to prevent double-tap in ChatView", async () => {
    let resolveChat!: (val: unknown) => void;
    const pendingSend = vi.fn(
      () =>
        new Promise((resolve) => {
          resolveChat = resolve;
        })
    );

    render(
      <ChatView
        settings={BASE_SETTINGS}
        phase="standby"
        sessions={[{ id: "s1", title: "جلسة", created_at: "", updated_at: "" }]}
        activeSessionId="s1"
        setActiveSessionId={vi.fn()}
        messages={[]}
        onCreateSession={vi.fn().mockResolvedValue(undefined)}
        onSendChat={pendingSend as any}
        onCancelChatStream={vi.fn().mockResolvedValue(undefined)}
        onRefresh={vi.fn().mockResolvedValue(undefined)}
        onShowToast={vi.fn()}
      />
    );

    const input = screen.getByPlaceholderText(/اسأل سوني/);
    fireEvent.change(input, { target: { value: "سؤال واحد فقط" } });
    const submitBtn = screen.getByRole("button", { name: "إرسال" });
    fireEvent.submit(input.closest("form")!);

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /جاري الإرسال/ })).toBeDisabled();
      expect(screen.getByRole("button", { name: "إيقاف الرد" })).toBeInTheDocument();
    });

    // Attempting a second submit while in-flight must not trigger a duplicate send
    fireEvent.submit(input.closest("form")!);
    expect(pendingSend).toHaveBeenCalledTimes(1);
    expect(submitBtn).toBeDisabled();

    await act(async () => {
      resolveChat({ ok: true });
    });

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "إرسال" })).not.toBeDisabled();
    });
  });

  it("shows explicit dangerous skill confirmation dialog in SkillsView before executing", async () => {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.includes("/skills/run") && init?.method === "POST") {
        return { ok: true, json: async () => ({ ok: true, text: "تم تنفيذ الحذف" }) } as Response;
      }
      if (url.includes("/workflows")) {
        return { ok: true, json: async () => [] } as Response;
      }
      if (url.includes("/skills")) {
        return {
          ok: true,
          json: async () => ({
            total: 1,
            skills: [
              {
                id: "files.delete",
                family: "files",
                title_ar: "حذف ملف",
                description_ar: "يحذف الملف المحدد نهائياً",
                examples: ["D:\\temp\\a.txt"],
                dangerous: true,
                requires_confirm: true,
                args_hint: "مسار الملف",
                runs: 0,
              },
            ],
          }),
        } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);
    const onShowToast = vi.fn();

    render(<SkillsView settings={BASE_SETTINGS} onShowToast={onShowToast} />);

    await waitFor(() => {
      expect(screen.getByText("حذف ملف")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "تشغيل حذف ملف" }));
    fireEvent.change(screen.getByPlaceholderText("مسار الملف"), {
      target: { value: "C:\\tmp\\demo.txt" },
    });
    fireEvent.click(screen.getByRole("button", { name: "تشغيل" }));

    const alertDlg = await screen.findByRole("alertdialog");
    expect(alertDlg).toHaveTextContent("تحذير أمان: مهارة حساسة أو خطرة");
    expect(
      fetchMock.mock.calls.some(([u]) => String(u).includes("/skills/run"))
    ).toBe(false);

    // Cancel aborts without calling /skills/run
    fireEvent.click(screen.getByRole("button", { name: "إلغاء" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(
      fetchMock.mock.calls.some(([u]) => String(u).includes("/skills/run"))
    ).toBe(false);

    // Re-run and confirm executes /skills/run
    fireEvent.click(screen.getByRole("button", { name: "تشغيل" }));
    fireEvent.click(await screen.findByRole("button", { name: /تأكيد التنفيذ الخطر/ }));

    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(([u]) => String(u).includes("/skills/run"))
      ).toBe(true);
      expect(onShowToast).toHaveBeenCalledWith("حذف ملف: تمت بنجاح");
    });
  });

  it("preserves global Focus Timer state in useSoonyStore across WorkspaceView unmount/remount", async () => {
    class FakeWebSocket {
      onmessage: ((ev: { data: string }) => void) | null = null;
      onclose: (() => void) | null = null;
      close() {}
    }
    vi.stubGlobal("WebSocket", FakeWebSocket as any);
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({ ok: true, json: async () => [] })) as any
    );

    const { result } = renderHook(() => useSoonyStore());

    act(() => {
      result.current.switchFocusMode(15);
    });
    act(() => {
      result.current.startFocusTimer();
    });
    expect(result.current.focusMode).toBe(15);
    expect(result.current.focusSecondsLeft).toBe(900);
    expect(result.current.focusRunning).toBe(true);

    const { unmount } = render(
      <WorkspaceView
        settings={BASE_SETTINGS}
        workspaceTick={0}
        onShowToast={vi.fn()}
        focusMode={result.current.focusMode}
        focusSecondsLeft={result.current.focusSecondsLeft}
        focusRunning={result.current.focusRunning}
        startFocusTimer={result.current.startFocusTimer}
        pauseFocusTimer={result.current.pauseFocusTimer}
        resetFocusTimer={result.current.resetFocusTimer}
        switchFocusMode={result.current.switchFocusMode}
      />
    );

    await waitFor(() => {
      expect(screen.getByText("15:00")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "إيقاف مؤقت التركيز" })).toBeInTheDocument();
    });

    // Simulate switching away to another tab and coming back
    unmount();
    expect(result.current.focusRunning).toBe(true);
    expect(result.current.focusMode).toBe(15);

    render(
      <WorkspaceView
        settings={BASE_SETTINGS}
        workspaceTick={0}
        onShowToast={vi.fn()}
        focusMode={result.current.focusMode}
        focusSecondsLeft={result.current.focusSecondsLeft}
        focusRunning={result.current.focusRunning}
        startFocusTimer={result.current.startFocusTimer}
        pauseFocusTimer={result.current.pauseFocusTimer}
        resetFocusTimer={result.current.resetFocusTimer}
        switchFocusMode={result.current.switchFocusMode}
      />
    );

    await waitFor(() => {
      expect(screen.getByText("15:00")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "إيقاف مؤقت التركيز" })).toBeInTheDocument();
    });
  });

  it("renders ShortcutHelpModal with Alt+1..8, Ctrl+K, ?, Esc and closes cleanly", () => {
    const onClose = vi.fn();
    const { rerender } = render(
      <ShortcutHelpModal open={false} onClose={onClose} settings={BASE_SETTINGS} />
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    rerender(<ShortcutHelpModal open={true} onClose={onClose} settings={BASE_SETTINGS} />);
    expect(screen.getByRole("dialog", { name: "اختصارات لوحة المفاتيح" })).toBeInTheDocument();
    expect(screen.getByText("Alt + 1")).toBeInTheDocument();
    expect(screen.getByText("Alt + 8")).toBeInTheDocument();
    expect(screen.getByText("Ctrl + K")).toBeInTheDocument();
    expect(screen.getByText("?")).toBeInTheDocument();
    expect(screen.getByText("Esc")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "إغلاق قائمة الاختصارات" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("LogsHealthView supports copy logs and authenticated /logs/export download", async () => {
    setRuntimeConfig({ apiBase: "http://127.0.0.1:8765", apiToken: "tok_logs_audit_123" });
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText },
    });
    vi.stubGlobal("URL", {
      ...URL,
      createObjectURL: vi.fn(() => "blob:soony-logs"),
      revokeObjectURL: vi.fn(),
    });
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {});

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/logs/export")) {
        return {
          ok: true,
          status: 200,
          blob: async () => new Blob(["2026-12-06 [info] test log\n"], { type: "text/plain" }),
        } as Response;
      }
      if (url.includes("/skills/analytics")) {
        return {
          ok: true,
          json: async () => ({ total_skills: 169, total_runs: 1, top_skills: [], by_family: {} }),
        } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);
    const onShowToast = vi.fn();

    render(
      <LogsHealthView
        settings={BASE_SETTINGS}
        health={{ total_soony_ram_mb: 512, backend_ram_mb: 200, electron_ram_mb: 312, ram_budget_mb: 1024, within_budget: true, backend_cpu_pct: 1, system_cpu_pct: 5, system_ram_pct: 30, last_provider: "gemini", last_latency_ms: 120, phase: "standby" } as any}
        logs={[
          { id: 1, ts: "12:00:00", level: "info", category: "startup", message: "بدء التشغيل", meta: {} },
        ]}
        onShowToast={onShowToast}
        onClearLogsLocal={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: "نسخ السجل" }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith(expect.stringContaining("بدء التشغيل"));
    });

    fireEvent.click(screen.getByRole("button", { name: "تنزيل السجلات" }));
    await waitFor(() => {
      const exportCall = fetchMock.mock.calls.find(([u]) => String(u).includes("/logs/export"));
      expect(exportCall).toBeDefined();
      expect((exportCall?.[1]?.headers as Record<string, string>)["X-Soony-Token"]).toBe(
        "tok_logs_audit_123"
      );
      expect(clickSpy).toHaveBeenCalled();
    });
    clickSpy.mockRestore();
  });

  it("SettingsView supports full backup export & confirmed backup restore import", async () => {
    setRuntimeConfig({ apiBase: "http://127.0.0.1:8765", apiToken: "tok_backup_audit_456" });
    vi.stubGlobal("URL", {
      ...URL,
      createObjectURL: vi.fn(() => "blob:soony-backup"),
      revokeObjectURL: vi.fn(),
    });
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {});

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/backup/export")) {
        return {
          ok: true,
          status: 200,
          blob: async () => new Blob([new Uint8Array([0x50, 0x4b, 0x03, 0x04])], { type: "application/zip" }),
        } as Response;
      }
      if (url.includes("/backup/import") && init?.method === "POST") {
        return {
          ok: true,
          status: 200,
          clone: () =>
            ({
              text: async () =>
                JSON.stringify({ ok: true, message: "تمت استعادة النسخة الاحتياطية بنجاح." }),
            }) as Response,
          json: async () => ({ ok: true, message: "تمت استعادة النسخة الاحتياطية بنجاح." }),
        } as Response;
      }
      if (url.includes("/skills/catalog")) return { ok: true, json: async () => ({ total: 169, skills: [] }) } as Response;
      if (url.includes("/apps/catalog")) return { ok: true, json: async () => ({ total: 10 }) } as Response;
      if (url.includes("/db/stats")) return { ok: true, json: async () => ({ fts5_enabled: true }) } as Response;
      if (url.includes("/learning/directives") || url.includes("/learning/repos")) {
        return { ok: true, json: async () => ({ items: [] }) } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);
    const onRefresh = vi.fn().mockResolvedValue(undefined);
    const onShowToast = vi.fn();

    render(
      <SettingsView
        settings={BASE_SETTINGS}
        micLevel={0.1}
        audioDevices={{ input_name: "Mic", output_name: "Spk" }}
        onUpdateSettings={vi.fn().mockResolvedValue(undefined)}
        onRefresh={onRefresh}
        onShowToast={onShowToast}
      />
    );

    const exportBtn = await screen.findByRole("button", { name: /تصدير نسخة احتياطية كاملة/ });
    fireEvent.click(exportBtn);

    await waitFor(() => {
      expect(fetchMock.mock.calls.some(([u]) => String(u).includes("/backup/export"))).toBe(true);
      expect(onShowToast).toHaveBeenCalledWith("تم تصدير النسخة الاحتياطية الكاملة بنجاح ✓");
    });

    const fileInput = screen.getByLabelText("اختيار ملف نسخة احتياطية للاستعادة") as HTMLInputElement;
    const mockZip = new File(["PK\x03\x04dummy"], "soony_backup.zip", { type: "application/zip" });
    fireEvent.change(fileInput, { target: { files: [mockZip] } });

    const confirmDialog = await screen.findByRole("alertdialog", {
      name: "تأكيد استعادة النسخة الاحتياطية",
    });
    expect(confirmDialog).toHaveTextContent("تحذير استبدال البيانات عند الاستعادة");

    fireEvent.click(screen.getByRole("button", { name: /تأكيد الاستعادة والاستبدال/ }));

    await waitFor(() => {
      const importCall = fetchMock.mock.calls.find(([u]) => String(u).includes("/backup/import"));
      expect(importCall).toBeDefined();
      expect((importCall?.[1]?.headers as Record<string, string>)["X-Soony-Token"]).toBe(
        "tok_backup_audit_456"
      );
      expect(importCall?.[1]?.body).toBeInstanceOf(FormData);
      expect(onRefresh).toHaveBeenCalled();
    });
    clickSpy.mockRestore();
  });

  it("attaches X-Soony-Token, X-Soony-Confirm, and token query cleanly via apiFetch & withTokenQuery", async () => {
    setRuntimeConfig({
      apiBase: "http://127.0.0.1:9123",
      apiToken: "tok_unit_secret_xyz",
    });
    expect(getApiToken()).toBe("tok_unit_secret_xyz");
    expect(withTokenQuery("/media/file?path=a.png")).toBe(
      "http://127.0.0.1:9123/media/file?path=a.png&token=tok_unit_secret_xyz"
    );

    const fetchMock = vi.fn(async () => ({ ok: true, json: async () => ({}) } as Response));
    vi.stubGlobal("fetch", fetchMock);

    await apiFetch("/settings");
    await apiFetch("/settings", {
      method: "PATCH",
      confirmAutonomous: true,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ agent_confirm_mode: "full_autonomous" }),
    });

    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      "http://127.0.0.1:9123/settings",
      expect.objectContaining({
        headers: expect.objectContaining({ "X-Soony-Token": "tok_unit_secret_xyz" }),
      })
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "http://127.0.0.1:9123/settings",
      expect.objectContaining({
        method: "PATCH",
        headers: expect.objectContaining({
          "Content-Type": "application/json",
          "X-Soony-Token": "tok_unit_secret_xyz",
          "X-Soony-Confirm": "user-ui",
        }),
      })
    );
  });
});
