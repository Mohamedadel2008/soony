import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ConfirmModalOverlay } from "../src/components/ConfirmModalOverlay";
import { CropOverlay } from "../src/components/CropOverlay";
import { MiniOrbOverlay } from "../src/components/MiniOrbOverlay";
import { SilentAskOverlay } from "../src/components/SilentAskOverlay";
import { SoonyAvatar3D } from "../src/components/SoonyAvatar3D";

describe("Overlay components unit & integration", () => {
  it("ConfirmModalOverlay approves with Enter and denies with Escape", async () => {
    const onResolve = vi.fn().mockResolvedValue(undefined);
    const hideConfirm = vi.fn();
    window.soonyDesktop = { hideConfirm } as any;

    render(
      <ConfirmModalOverlay
        pending={{
          id: "cid-1",
          action_type: "delete_file",
          summary: "حذف ملف مؤقت",
          detail: "path=D:\\temp.txt",
        }}
        onResolve={onResolve}
      />
    );

    expect(screen.getByText("حذف ملف مؤقت")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Enter" });
    expect(onResolve).toHaveBeenCalledWith("cid-1", true);
    expect(hideConfirm).toHaveBeenCalledTimes(1);

    fireEvent.keyDown(window, { key: "Escape" });
    expect(onResolve).toHaveBeenCalledWith("cid-1", false);
  });

  it("SilentAskOverlay switches to hover mode via Tab, queries cursor endpoint, and speaks reply", async () => {
    const hideSilentAsk = vi.fn();
    window.soonyDesktop = { hideSilentAsk, openCrop: vi.fn() } as any;
    const fetchMock = vi.fn(async (url: string) => {
      if (url.endsWith("/vision/ask-cursor")) {
        return {
          ok: true,
          json: async () => ({ ok: true, answer: "الكلمة دي معناها التوجيه السريع" }),
        } as Response;
      }
      return { ok: true, json: async () => ({ ok: true }) } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<SilentAskOverlay onSend={vi.fn()} />);

    // Cycle Tab from "screen" -> "hover" ("تحت الماوس")
    fireEvent.keyDown(window, { key: "Tab" });
    const input = screen.getByPlaceholderText(/مؤشر الماوس/);
    fireEvent.change(input, { target: { value: "ترجم الكلمة دي" } });
    fireEvent.submit(input.closest("form")!);

    await waitFor(() => {
      expect(screen.getByText("الكلمة دي معناها التوجيه السريع")).toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "http://127.0.0.1:8765/vision/ask-cursor",
      expect.objectContaining({ method: "POST" })
    );

    fireEvent.click(screen.getByLabelText("قراءة الرد بالصوت"));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "http://127.0.0.1:8765/voice/speak",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({ text: "الكلمة دي معناها التوجيه السريع" }),
        })
      );
    });

    fireEvent.keyDown(window, { key: "Escape" });
    expect(hideSilentAsk).toHaveBeenCalled();
  });

  it("CropOverlay selects region, applies 2x zoom + voice toggle, and submits ask-region", async () => {
    window.soonyDesktop = { hideCrop: vi.fn() } as any;
    const fetchMock = vi.fn(async () => ({
      ok: true,
      json: async () => ({ ok: true, answer: "ده زرار حفظ الإعدادات" }),
    })) as unknown as typeof fetch;
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<CropOverlay />);
    const backdrop = container.firstElementChild as HTMLElement;

    fireEvent.mouseDown(backdrop, { clientX: 20, clientY: 20 });
    fireEvent.mouseMove(backdrop, { clientX: 140, clientY: 100 });
    fireEvent.mouseUp(backdrop);

    fireEvent.click(screen.getByText("توسيع"));
    fireEvent.click(screen.getByText("2x"));
    fireEvent.click(screen.getByText("صوت"));

    const form = screen.getByText("اسأل").closest("form")!;
    fireEvent.submit(form);

    await waitFor(() => {
      expect(screen.getByText("ده زرار حفظ الإعدادات")).toBeInTheDocument();
    });

    const bodySent = JSON.parse(((fetchMock as any).mock.calls[0][1] as RequestInit).body as string);
    expect(bodySent.zoom).toBe(2);
    expect(bodySent.speak_reply).toBe(true);
    expect(bodySent.width).toBeGreaterThan(120);
  });

  it("MiniOrbOverlay shows permanent End button, 3D avatar fallback, and agentPlan dock", () => {
    const onCancel = vi.fn();
    const onCancelAgent = vi.fn();
    const hideOrb = vi.fn();
    const resizeOrb = vi.fn();
    window.soonyDesktop = { hideOrb, resizeOrb, openDashboard: vi.fn(), openSilentAsk: vi.fn() } as any;

    const { rerender } = render(
      <MiniOrbOverlay
        phase="speaking"
        phaseDetail="أطلب يا ملك الملوك"
        micLevel={0.4}
        lipSync={{ level: 0.7, open: 0.8, wide: 0.5, round: 0.3 }}
        settings={{ theme: "superdesign-void", gaming_mode: false, mic_muted: false } as any}
        agentStepText="1/2 فتح Google Chrome"
        agentPlan={{
          goal: "ابحث واكتب في Word",
          steps: [
            { action: "chrome_google_search", description: "فتح Chrome والبحث في جوجل" },
            { action: "open_or_fallback_app", description: "فتح Word للكتابة" },
          ],
        }}
        onWake={vi.fn()}
        onCancel={onCancel}
        onToggleMute={vi.fn()}
        onCancelAgent={onCancelAgent}
      />
    );

    expect(screen.getByTestId("soony-avatar-fallback")).toBeInTheDocument();
    const logoImg = screen.getByTestId("soony-avatar-logo") as HTMLImageElement;
    expect(logoImg).toBeInTheDocument();
    expect(logoImg.tagName).toBe("IMG");
    expect(logoImg.getAttribute("src")).toContain("soony-icon.png");
    expect(resizeOrb).toHaveBeenCalledWith(420, 188);
    expect(screen.getByText(/فتح Chrome والبحث في جوجل/)).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("إنهاء"));
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(onCancelAgent).toHaveBeenCalledTimes(1);

    rerender(
      <MiniOrbOverlay
        phase="standby"
        micLevel={0}
        settings={{ theme: "superdesign-void", gaming_mode: false, mic_muted: false } as any}
        onWake={vi.fn()}
        onCancel={onCancel}
        onToggleMute={vi.fn()}
        onCancelAgent={onCancelAgent}
      />
    );

    expect(resizeOrb).toHaveBeenLastCalledWith(380, 68);
    fireEvent.click(screen.getByLabelText("إنهاء"));
    expect(hideOrb).toHaveBeenCalledTimes(1);
  });

  it("SoonyAvatar3D renders official app logo medallion without any white VRM canvas", () => {
    const { container } = render(
      <SoonyAvatar3D
        phase="listening"
        micLevel={0.45}
        lipSync={{ level: 0.6, open: 0.7, wide: 0.4, round: 0.2 }}
        theme="superdesign-void"
        avatarStyle="vrm"
        avatarModelUrl="soony.vrm"
        size={96}
      />
    );

    const logoImg = screen.getByTestId("soony-avatar-logo") as HTMLImageElement;
    expect(logoImg).toBeInTheDocument();
    expect(logoImg.getAttribute("src")).toContain("soony-icon.png");
    expect(container.querySelector("canvas")).toBeNull();
  });
});
