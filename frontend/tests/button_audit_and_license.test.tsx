import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../src/App";
import { ChatView } from "../src/components/ChatView";
import { FeatureGuideView } from "../src/components/FeatureGuideView";
import { HomeView } from "../src/components/HomeView";
import { LicenseGateOverlay, prepareLicenseCodeInput } from "../src/components/LicenseGateOverlay";
import { MemoryMapView } from "../src/components/MemoryMapView";
import { MiniOrbOverlay } from "../src/components/MiniOrbOverlay";
import { SilentAskOverlay } from "../src/components/SilentAskOverlay";
import { LicenseSecuritySection } from "../src/components/settings/LicenseSecuritySection";
import { openExternalUrl, setRuntimeConfig } from "../src/utils/api";

describe("Comprehensive Button Audit & 100-Code 3-Attempt License Lock UX", () => {
  afterEach(() => {
    setRuntimeConfig({
      apiBase: "http://127.0.0.1:8765",
      wsBase: "ws://127.0.0.1:8765/ws",
      apiToken: "",
    });
    delete (window as any).soonyDesktop;
    delete (window as any).soony;
    vi.unstubAllGlobals();
  });

  it("openExternalUrl uses window.soonyDesktop / window.soony / web.open_url / clipboard fallback cleanly", async () => {
    const deskOpen = vi.fn();
    (window as any).soonyDesktop = { openExternal: deskOpen };
    const toast = vi.fn();

    expect(await openExternalUrl("https://github.com/Mohamedadel2008/soony", toast)).toBe(true);
    expect(deskOpen).toHaveBeenCalledWith("https://github.com/Mohamedadel2008/soony");
    expect(toast).toHaveBeenCalledWith("تم فتح الرابط في المتصفح ✓");

    delete (window as any).soonyDesktop;
    const legacyOpen = vi.fn();
    (window as any).soony = { openExternal: legacyOpen };
    expect(await openExternalUrl("https://example.com", toast)).toBe(true);
    expect(legacyOpen).toHaveBeenCalledWith("https://example.com");

    delete (window as any).soony;
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.includes("/skills/run") && init?.method === "POST") {
        return { ok: true, json: async () => ({ ok: true }) } as Response;
      }
      return { ok: false, json: async () => ({}) } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);
    expect(await openExternalUrl("https://soony.local/docs", toast)).toBe(true);
    expect(fetchMock).toHaveBeenCalledWith(
      "http://127.0.0.1:8765/skills/run",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ skill_id: "web.open_url", args: { url: "https://soony.local/docs" } }),
      })
    );

    // Rejects unsafe non-http(s) URLs
    expect(await openExternalUrl("javascript:alert(1)", toast)).toBe(false);
  });

  it("LicenseSecuritySection renders 100-code telemetry, handles 3-strike HTTP 403 lock, copies @mo7amed3dl, and refreshes status", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText },
    });

    let attempt = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/license/status")) {
        return {
          ok: true,
          json: async () => ({
            total_codes: 100,
            standard_codes: 50,
            online_codes: 50,
            activated: false,
            activated_code: "",
            bound_ip: attempt >= 1 ? "10.0.0.1" : "",
            current_ip: "192.168.1.99",
            needs_activation: true,
            app_locked: attempt >= 3,
            mismatch_attempts: attempt,
            version: "1.4.15",
          }),
        } as Response;
      }
      if (url.includes("/license/activate") && init?.method === "POST") {
        attempt += 1;
        if (attempt === 1) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              ok: false,
              activated: false,
              attempt: 1,
              error_code: "ip_mismatch",
              message: "الكود ده مربوط بـ IP تاني حالياً.",
            }),
          } as Response;
        }
        if (attempt === 2) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              ok: false,
              activated: false,
              attempt: 2,
              whatsapp: "@mo7amed3dl",
              error_code: "contact_author",
              message: "ابعت اسكرين شوت للشاشة دي لـ @mo7amed3dl على واتساب.",
            }),
          } as Response;
        }
        return {
          ok: false,
          status: 403,
          json: async () => ({
            ok: false,
            activated: false,
            locked: true,
            app_locked: true,
            attempt: 3,
            whatsapp: "@mo7amed3dl",
            error_code: "app_locked_violation",
            message: "تم قفل تشغيل تطبيق سوني نهائياً بعد 3 محاولات.",
          }),
        } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);

    const onRefreshLicense = vi.fn();
    const onShowToast = vi.fn();

    render(
      <LicenseSecuritySection
        isDark={true}
        cardCls="glass-card"
        inputCls=""
        onRefresh={vi.fn().mockResolvedValue(undefined)}
        onRefreshLicense={onRefreshLicense}
        onShowToast={onShowToast}
      />
    );

    const telemetry = await screen.findByTestId("license-codes-telemetry");
    expect(telemetry).toHaveTextContent("100");
    expect(telemetry).toHaveTextContent("50");
    expect(telemetry).toHaveTextContent("أونلاين");

    // Clicking activate with short/empty code shows validation message instead of dead silent click
    fireEvent.click(screen.getByRole("button", { name: "تفعيل النسخة" }));
    expect(screen.getByText(/أدخل كود تفعيل من 8 حروف/)).toBeInTheDocument();

    const codeInput = screen.getByLabelText("كود التفعيل اليدوي") as HTMLInputElement;
    expect(codeInput).toHaveAttribute("maxLength", "24");
    fireEvent.change(codeInput, { target: { value: "legacy-code-2026-abcd" } });
    expect(codeInput.value).toBe("LEGACYCODE2026ABCD");

    // Attempt 1
    fireEvent.click(screen.getByRole("button", { name: "تفعيل النسخة" }));
    await waitFor(() => {
      expect(screen.getByText("تحذير المحاولة 1 / 3 — اختلاف عنوان IP")).toBeInTheDocument();
      expect(screen.getByText(/الكود ده مربوط بـ IP تاني حالياً/)).toBeInTheDocument();
    });

    // Attempt 2
    fireEvent.click(screen.getByRole("button", { name: "تفعيل النسخة" }));
    await waitFor(() => {
      expect(screen.getByText(/تحذير المحاولة 2 \/ 3/)).toBeInTheDocument();
      expect(screen.getByText(/ابعت اسكرين شوت للشاشة دي لـ @mo7amed3dl/)).toBeInTheDocument();
    });

    // Attempt 3 (HTTP 403 permanent lock)
    fireEvent.click(screen.getByRole("button", { name: "تفعيل النسخة" }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("تم قفل التطبيق نهائياً بعد 3 محاولات مخالفة");
      expect(screen.getByText("مقفل (@mo7amed3dl)")).toBeInTheDocument();
    });

    // Copy WhatsApp button
    fireEvent.click(screen.getByRole("button", { name: /نسخ حساب واتساب @mo7amed3dl/ }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith("@mo7amed3dl");
      expect(onShowToast).toHaveBeenCalledWith("تم نسخ حساب واتساب @mo7amed3dl");
    });

    // Manual Refresh button
    fireEvent.click(screen.getByRole("button", { name: /تحديث حالة التفعيل/ }));
    await waitFor(() => {
      expect(onRefreshLicense).toHaveBeenCalled();
      expect(onShowToast).toHaveBeenCalledWith("تم تحديث حالة التفعيل ✓");
    });
  });

  it("LicenseGateOverlay accepts 24-char codes, handles HTTP 403 permanent lock, and copies @mo7amed3dl", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText },
    });

    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: false,
        status: 403,
        json: async () => ({
          ok: false,
          activated: false,
          locked: true,
          app_locked: true,
          attempt: 3,
          whatsapp: "@mo7amed3dl",
          error_code: "app_locked_violation",
          message: "تم قفل التطبيق بعد 3 محاولات مخالفة.",
        }),
      }))
    );

    const onActivated = vi.fn();
    const onShowToast = vi.fn();

    render(
      <LicenseGateOverlay
        status={{
          activated: false,
          bound_ip: "10.0.0.2",
          current_ip: "192.168.1.10",
          needs_activation: true,
          app_locked: false,
          mismatch_attempts: 2,
          total_codes: 100,
          standard_codes: 50,
          online_codes: 50,
          version: "1.4.18",
        }}
        onActivated={onActivated}
        onShowToast={onShowToast}
      />
    );

    const input = screen.getByLabelText(/كود التفعيل/) as HTMLInputElement;
    expect(input).toHaveAttribute("maxLength", "24");
    fireEvent.change(input, { target: { value: "abcd1234efgh" } });
    expect(input.value).toBe("ABCD1234EFGH");

    fireEvent.click(screen.getByRole("button", { name: /تفعيل النسخة وفتح التطبيق/ }));
    await waitFor(() => {
      expect(screen.getByText("تم قفل تشغيل هذه النسخة من سوني")).toBeInTheDocument();
      expect(screen.getByText("تم قفل التطبيق بعد 3 محاولات مخالفة.")).toBeInTheDocument();
      expect(onActivated).toHaveBeenCalled();
    });

    fireEvent.click(screen.getByRole("button", { name: /نسخ @mo7amed3dl/ }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith("@mo7amed3dl");
      expect(onShowToast).toHaveBeenCalledWith("تم نسخ حساب واتساب @mo7amed3dl");
    });
  });

  it("App wires HomeView toast, external update link, and LicenseGateOverlay lock state", async () => {
    class FakeWebSocket {
      onmessage: ((ev: { data: string }) => void) | null = null;
      onclose: (() => void) | null = null;
      close() {}
    }
    vi.stubGlobal("WebSocket", FakeWebSocket as any);
    const openExternal = vi.fn();
    (window as any).soonyDesktop = { openExternal, syncSettings: vi.fn(), syncPhase: vi.fn() };
    localStorage.setItem("soony_tour_seen", "1");

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/license/status")) {
          return {
            ok: true,
            json: async () => ({
              activated: true,
              needs_activation: false,
              app_locked: false,
              mismatch_attempts: 0,
              total_codes: 100,
              standard_codes: 50,
              online_codes: 50,
              bound_ip: "127.0.0.1",
              current_ip: "127.0.0.1",
              version: "1.4.18",
            }),
          } as Response;
        }
        if (url.includes("/app/check-updates")) {
          return {
            ok: true,
            json: async () => ({
              current_version: "1.4.14",
              latest_version: "1.4.15",
              update_available: true,
              release_url: "https://github.com/Mohamedadel2008/soony/releases/tag/v1.4.15",
              message: "تحديث جديد متاح",
            }),
          } as Response;
        }
        if (url.includes("/settings")) {
          return {
            ok: true,
            json: async () => ({
              theme: "superdesign-void",
              user_name: "محمد",
              noisy_room_mode: false,
              lite_mode: true,
            }),
          } as Response;
        }
        if (url.includes("/health")) {
          return {
            ok: true,
            json: async () => ({ wake_model_ready: true, total_soony_ram_mb: 320, backend_ram_mb: 120, electron_ram_mb: 200 }),
          } as Response;
        }
        return { ok: true, json: async () => [] } as Response;
      })
    );

    render(<App />);

    const updateLink = await screen.findByRole("link", { name: "فتح صفحة التحديث" });
    fireEvent.click(updateLink);
    await waitFor(() => {
      expect(openExternal).toHaveBeenCalledWith("https://github.com/Mohamedadel2008/soony/releases/tag/v1.4.15");
    });

    // Clicking HomeView's refresh button should surface toast inside App via wired onShowToast
    fireEvent.click(screen.getByRole("button", { name: "تحديث البيانات الآن" }));
    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent("تم تحديث حالة سوني والمقترحات ✓");
    });
  });

  it("HomeView web sources, empty-action feedback, ChatView copy, MemoryMapView reset, FeatureGuideView clear, and overlays handle errors cleanly", async () => {
    const openExternal = vi.fn();
    (window as any).soonyDesktop = { openExternal, hideSilentAsk: vi.fn(), hideCrop: vi.fn(), resizeOrb: vi.fn() };
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/search/web")) {
        return {
          ok: true,
          json: async () => ({
            answer: "النتيجة جاهزة",
            sources: [{ title: "Soony Repo", url: "https://github.com/Mohamedadel2008/soony" }],
          }),
        } as Response;
      }
      if (url.includes("/memories/graph")) {
        return {
          ok: true,
          json: async () => ({
            nodes: [
              { id: "root", label: "Soony", tier: "root", category: "core", content: "", x: 0, y: 0 },
              { id: "m1", label: "يفضل المصري", tier: "core", category: "pref", content: "يفضل المصري", x: 60, y: 0 },
            ],
            edges: [],
          }),
        } as Response;
      }
      if (url.includes("/vision/ask-cursor") && init?.method === "POST") {
        return { ok: false, status: 500, json: async () => ({}) } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);

    const onShowToast = vi.fn();
    render(
      <HomeView
        settings={{ theme: "superdesign-void", user_name: "محمد" } as any}
        health={{ wake_model_ready: true, total_soony_ram_mb: 320 } as any}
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

    // Empty web search button triggers helpful toast instead of silent dead button
    fireEvent.click(screen.getByRole("button", { name: "بحث" }));
    expect(onShowToast).toHaveBeenCalledWith("اكتب سؤالك أو المعلومة للبحث والتحقق أولاً");

    fireEvent.change(screen.getByLabelText("استعلام البحث في الويب"), { target: { value: "Soony" } });
    fireEvent.click(screen.getByRole("button", { name: "بحث" }));
    const srcLink = await screen.findByRole("link", { name: /Soony Repo/ });
    fireEvent.click(srcLink);
    await waitFor(() => {
      expect(openExternal).toHaveBeenCalledWith("https://github.com/Mohamedadel2008/soony");
    });

    // ChatView code block copy shows toast and copied label
    const chatToast = vi.fn();
    render(
      <ChatView
        settings={{ theme: "superdesign-void", user_name: "محمد" } as any}
        sessions={[{ id: "s1", title: "اختبار", created_at: "", updated_at: "" }]}
        activeSessionId="s1"
        setActiveSessionId={vi.fn()}
        messages={[{ id: "msg-1", session_id: "s1", role: "assistant", content: "```ts\nconst x = 1;\n```" }]}
        onCreateSession={vi.fn().mockResolvedValue(undefined)}
        onSendChat={vi.fn().mockResolvedValue(null)}
        onRefresh={vi.fn().mockResolvedValue(undefined)}
        onShowToast={chatToast}
      />
    );
    fireEvent.click(screen.getByRole("button", { name: "نسخ الكود" }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith("const x = 1;");
      expect(chatToast).toHaveBeenCalledWith("تم نسخ الكود للحافظة ✓");
    });

    // MemoryMapView reset view & close inspector
    render(<MemoryMapView settings={{ theme: "superdesign-void" } as any} workspaceTick={0} onShowToast={vi.fn()} />);
    await waitFor(() => expect(screen.getByText("يفضل المصري")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "إعادة ضبط عرض الخريطة" }));
    fireEvent.click(screen.getByText("يفضل المصري"));
    expect(screen.getByText("تفاصيل الذاكرة")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "إغلاق تفاصيل الذاكرة" }));
    expect(screen.queryByText("تفاصيل الذاكرة")).not.toBeInTheDocument();

    // FeatureGuideView clear search button
    render(<FeatureGuideView settings={{ theme: "superdesign-void" } as any} onTryPrompt={vi.fn()} />);
    const fgInput = screen.getByLabelText("بحث في دليل الميزات") as HTMLInputElement;
    fireEvent.change(fgInput, { target: { value: "Mermaid" } });
    fireEvent.click(screen.getByRole("button", { name: "مسح البحث" }));
    expect(fgInput.value).toBe("");

    // MiniOrbOverlay hover explain error caption
    render(
      <MiniOrbOverlay
        phase="standby"
        micLevel={0}
        settings={{ theme: "superdesign-void", hover_lookup_enabled: true } as any}
        onWake={vi.fn()}
        onCancel={vi.fn()}
        onToggleMute={vi.fn()}
      />
    );
    fireEvent.click(screen.getByRole("button", { name: "شرح ما عند المؤشر" }));
    await waitFor(() => {
      expect(screen.getByText("تعذر قراءة المنطقة عند المؤشر")).toBeInTheDocument();
    });

    // SilentAskOverlay empty submit feedback
    render(<SilentAskOverlay onSend={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "اسأل" }));
    expect(screen.getByText("اكتب سؤالك أولاً")).toBeInTheDocument();
  });

  it("Admin session UX preserves mixed-case/symbol input, shows clear button in LicenseSecuritySection & App quick modal (Ctrl+Shift+L), and executes POST /license/admin/clear", async () => {
    // 1. prepareLicenseCodeInput preserves mixed-case & symbols while normalizing standard codes
    expect(prepareLicenseCodeInput("AdmTest/9988!?")).toBe("AdmTest/9988!?");
    expect(prepareLicenseCodeInput("ab-12cd34")).toBe("AB12CD34");

    let adminActive = true;
    let clearedCalled = false;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/license/admin/clear") && init?.method === "POST") {
        clearedCalled = true;
        adminActive = false;
        return {
          ok: true,
          json: async () => ({
            total_codes: 100,
            standard_codes: 50,
            online_codes: 50,
            activated: false,
            admin_active: false,
            admin_expired_reason: "manual",
            bound_ip: "",
            current_ip: "127.0.0.1",
            needs_activation: true,
            app_locked: false,
            mismatch_attempts: 0,
            version: "1.4.18",
          }),
        } as Response;
      }
      if (url.includes("/license/status")) {
        return {
          ok: true,
          json: async () => ({
            total_codes: 100,
            standard_codes: 50,
            online_codes: 50,
            activated: adminActive,
            activated_code: adminActive ? "ADMIN" : "",
            activated_tier: adminActive ? "admin" : "",
            admin_active: adminActive,
            admin_remaining_sec: adminActive ? 2400 : 0,
            admin_idle_timeout_sec: 3600,
            bound_ip: "",
            current_ip: "127.0.0.1",
            needs_activation: !adminActive,
            app_locked: false,
            mismatch_attempts: 0,
            version: "1.4.18",
          }),
        } as Response;
      }
      if (url.includes("/license/activate") && init?.method === "POST") {
        return {
          ok: true,
          json: async () => ({
            ok: true,
            activated: true,
            admin_active: true,
            tier: "admin",
            code: "ADMIN",
            message: "تم تفعيل وضع الأدمن المؤقت ✓",
          }),
        } as Response;
      }
      if (url.includes("/app/check-updates")) {
        return { ok: true, json: async () => ({ current_version: "1.4.18", latest_version: "1.4.18", update_available: false }) } as Response;
      }
      if (url.includes("/settings")) {
        return { ok: true, json: async () => ({ theme: "superdesign-void", user_name: "محمد", lite_mode: true }) } as Response;
      }
      if (url.includes("/health")) {
        return { ok: true, json: async () => ({ wake_model_ready: true, total_soony_ram_mb: 320, backend_ram_mb: 120, electron_ram_mb: 200 }) } as Response;
      }
      return { ok: true, json: async () => [] } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);

    // 2. LicenseSecuritySection preserves mixed-case/symbol input and executes clear-admin-code-btn
    const onRefreshLicense = vi.fn().mockResolvedValue(undefined);
    const secToast = vi.fn();
    const { unmount: unmountSec } = render(
      <LicenseSecuritySection
        isDark={true}
        cardCls="glass-card"
        inputCls=""
        onRefresh={vi.fn().mockResolvedValue(undefined)}
        onRefreshLicense={onRefreshLicense}
        onShowToast={secToast}
      />
    );

    const adminCard = await screen.findByTestId("admin-session-card");
    expect(adminCard).toHaveTextContent("40");
    const clearBtn = screen.getByTestId("clear-admin-code-btn");
    expect(clearBtn).toHaveTextContent("مسح كود الأدمن الآن");

    const secInput = screen.getByLabelText("كود التفعيل اليدوي") as HTMLInputElement;
    fireEvent.change(secInput, { target: { value: "AdmTest/9988!?" } });
    expect(secInput.value).toBe("AdmTest/9988!?");

    fireEvent.click(clearBtn);
    await waitFor(() => {
      expect(clearedCalled).toBe(true);
      expect(onRefreshLicense).toHaveBeenCalled();
      expect(secToast).toHaveBeenCalledWith("تم مسح كود الأدمن من هذا الجهاز فوراً ✓");
    });
    unmountSec();

    // 3. App quick modal (Ctrl+Shift+L), header badge, preserved input, and quick-clear-admin-btn
    adminActive = true;
    clearedCalled = false;
    class FakeWebSocket {
      onmessage: ((ev: { data: string }) => void) | null = null;
      onclose: (() => void) | null = null;
      close() {}
    }
    vi.stubGlobal("WebSocket", FakeWebSocket as any);
    (window as any).soonyDesktop = { openExternal: vi.fn(), syncSettings: vi.fn(), syncPhase: vi.fn() };
    localStorage.setItem("soony_tour_seen", "1");

    render(<App />);
    const headerBadge = await screen.findByTestId("header-admin-badge");
    expect(headerBadge).toHaveTextContent("وضع الأدمن · مسح الكود");

    fireEvent.keyDown(window, { key: "L", ctrlKey: true, shiftKey: true });
    const quickModal = await screen.findByTestId("quick-license-modal");
    expect(quickModal).toBeInTheDocument();

    const quickInput = screen.getByLabelText("كود التفعيل (8 رموز) أو كود الأدمن الخاص") as HTMLInputElement;
    fireEvent.change(quickInput, { target: { value: "AdmTest/9988!?" } });
    expect(quickInput.value).toBe("AdmTest/9988!?");

    const quickClearBtn = screen.getByTestId("quick-clear-admin-btn");
    expect(quickClearBtn).toHaveTextContent("مسح كود الأدمن الآن");
    fireEvent.click(quickClearBtn);

    await waitFor(() => {
      expect(clearedCalled).toBe(true);
      expect(screen.queryByTestId("quick-license-modal")).not.toBeInTheDocument();
      expect(screen.getByText(/تفعيل نسخة Soony/)).toBeInTheDocument();
    });
  });
});
