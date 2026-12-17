import fs from "node:fs";
import path from "node:path";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { CommandPalette } from "../src/components/CommandPalette";
import { ErrorBoundary } from "../src/components/ErrorBoundary";
import { HomeView } from "../src/components/HomeView";
import { LogsHealthView } from "../src/components/LogsHealthView";
import { MemoryMapView } from "../src/components/MemoryMapView";
import { SettingsView } from "../src/components/SettingsView";
import { VoiceAudioSection } from "../src/components/settings/VoiceAudioSection";
import { SoonyCharacterGuide } from "../src/components/SoonyCharacterGuide";

function Bomb({ shouldThrow }: { shouldThrow: boolean }) {
  if (shouldThrow) throw new Error("Crash inside child widget");
  return <div>الشاشة اشتغلت تمام</div>;
}

describe("Additional screens, ErrorBoundary & Electron IPC contract", () => {
  it("ErrorBoundary catches child crash and recovers cleanly on retry", () => {
    const errSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    const { rerender } = render(
      <ErrorBoundary>
        <Bomb shouldThrow={true} />
      </ErrorBoundary>
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Crash inside child widget");

    rerender(
      <ErrorBoundary>
        <Bomb shouldThrow={false} />
      </ErrorBoundary>
    );
    fireEvent.click(screen.getByRole("button", { name: "إعادة المحاولة" }));
    expect(screen.getByText("الشاشة اشتغلت تمام")).toBeInTheDocument();
    errSpy.mockRestore();
  });

  it("HomeView handles voice wake, agent goal submit, and quick starter prompt", () => {
    const onWake = vi.fn();
    const onRunAgent = vi.fn().mockResolvedValue(undefined);
    const onQuickPrompt = vi.fn();
    render(
      <HomeView
        settings={{ theme: "aurora-light", user_name: "محمد", gemini_tts_voice: "Leda" } as any}
        health={{ wake_model_ready: true, total_soony_ram_mb: 720 } as any}
        phase="standby"
        phaseDetail=""
        micLevel={0.3}
        audioDevices={{ input_name: "Mic", output_name: "Speakers" }}
        onWake={onWake}
        onCancel={vi.fn()}
        onUpdateSettings={vi.fn().mockResolvedValue(undefined)}
        onRefreshHealth={vi.fn().mockResolvedValue(undefined)}
        onRunAgent={onRunAgent}
        onQuickPrompt={onQuickPrompt}
      />
    );

    fireEvent.click(screen.getByText("ابدأ المحادثة الصوتية"));
    expect(onWake).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("soony-avatar-fallback")).toBeInTheDocument();

    const agentInput = screen.getByPlaceholderText(/افتحي Excel/);
    fireEvent.change(agentInput, { target: { value: "افتحي Word واكتبي تقرير" } });
    fireEvent.submit(agentInput.closest("form")!);
    expect(onRunAgent).toHaveBeenCalledWith("افتحي Word واكتبي تقرير");

    fireEvent.click(screen.getByText("لخصيلي اللي قدامي في نقطتين"));
    expect(onQuickPrompt).toHaveBeenCalledWith("لخصيلي اللي قدامي في نقطتين");
  });

  it("CommandPalette searches backend and jumps to selected session", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: true,
        json: async () => ({
          sessions: [{ id: "sess-42", title: "مراجعة خطة سوني" }],
          memories: [],
          tasks: [],
          outputs: [],
        }),
      }))
    );
    const onSelectSession = vi.fn();
    const onJumpTab = vi.fn();
    const onClose = vi.fn();

    render(
      <CommandPalette
        open={true}
        onClose={onClose}
        onSelectSession={onSelectSession}
        onJumpTab={onJumpTab}
      />
    );

    const input = screen.getByPlaceholderText(/ابحث في المحادثات/);
    fireEvent.change(input, { target: { value: "سوني" } });

    await waitFor(() => {
      expect(screen.getByText("مراجعة خطة سوني")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText("مراجعة خطة سوني"));
    expect(onSelectSession).toHaveBeenCalledWith("sess-42");
    expect(onJumpTab).toHaveBeenCalledWith("chat");
    expect(onClose).toHaveBeenCalled();
  });

  it("MemoryMapView guards wipe behind DELETE confirmation and SettingsView tests API keys", async () => {
    const fetchMock = vi.fn(async (url: string) => {
      if (url.includes("/memories/graph")) {
        return {
          ok: true,
          json: async () => ({
            nodes: [{ id: "root-soony", label: "Soony", tier: "root", category: "core", content: "", x: 0, y: 0 }],
            edges: [],
          }),
        } as Response;
      }
      if (url.endsWith("/keys/test")) {
        return { ok: true, json: async () => ({ gemini: { ok: true, status: 200 } }) } as Response;
      }
      return { ok: true, json: async () => ({ ok: true }) } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<MemoryMapView settings={{ theme: "midnight-dark" } as any} workspaceTick={0} onShowToast={vi.fn()} />);

    fireEvent.click(screen.getByText("مسح الكل"));
    const confirmBtn = screen.getByRole("button", { name: "تأكيد المسح" });
    expect(confirmBtn).toBeDisabled();
    fireEvent.change(screen.getByPlaceholderText("DELETE"), { target: { value: "DELETE" } });
    expect(confirmBtn).not.toBeDisabled();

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
          privacy_blacklist: ["password"],
          hotkeys: { wake: "Ctrl+Shift+Space", silent_ask: "Alt+Shift+S", incognito: "Ctrl+Shift+P", mute_mic: "Ctrl+Shift+M", gaming_mode: "Ctrl+Shift+G", cancel: "Escape" },
        } as any}
        micLevel={0.1}
        audioDevices={{ input_name: "Mic", output_name: "Spk" }}
        onUpdateSettings={vi.fn().mockResolvedValue(undefined)}
        onRefresh={vi.fn().mockResolvedValue(undefined)}
      />
    );
    fireEvent.click(screen.getByRole("button", { name: "اختبار الاتصال" }));
    await waitFor(() => {
      expect(screen.getByText(/gemini: متصل/)).toBeInTheDocument();
    });
  });

  it("LogsHealthView displays RAM budget, resource-governor-badge (<= 1% CPU & < 1 GB RAM), and filters logs cleanly", () => {
    render(
      <LogsHealthView
        settings={{ theme: "aurora-light" } as any}
        health={{ total_soony_ram_mb: 744.1, backend_ram_mb: 236.7, electron_ram_mb: 507.4, ram_budget_mb: 1024, within_budget: true, within_ram_budget: true, job_cap_active: true, cpu_cap_pct: 1.0, ram_cap_mb: 900.0, backend_cpu_pct: 0.4, system_cpu_pct: 20, system_ram_pct: 44, last_provider: "gemini", last_latency_ms: 820, phase: "standby" } as any}
        logs={[
          { id: 1, ts: "16:00:01", level: "system", category: "startup", message: "تم تشغيل سوني", meta: {} },
          { id: 2, ts: "16:00:05", level: "error", category: "router", message: "خطأ تجريبي للفلترة", meta: {} },
        ]}
        onClearLogsLocal={vi.fn()}
      />
    );

    const badge = screen.getByTestId("resource-governor-badge");
    expect(badge).toBeInTheDocument();
    expect(badge.textContent).toContain("≤ 1% CPU");
    expect(badge.textContent).toContain("< 1 GB RAM");
    expect(badge.textContent).toContain("قفل النواة مفعّل");
    expect(badge.textContent).toContain("744.1 MB");
    expect(screen.getByText("744.1 MB")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "أخطاء" }));
    expect(screen.getByText("خطأ تجريبي للفلترة")).toBeInTheDocument();
    expect(screen.queryByText("تم تشغيل سوني")).not.toBeInTheDocument();
  });

  it("Electron preload IPC channels match main.cjs listeners", () => {
    const preloadSrc = fs.readFileSync(path.resolve(__dirname, "../electron/preload.cjs"), "utf-8");
    const mainSrc = fs.readFileSync(path.resolve(__dirname, "../electron/main.cjs"), "utf-8");

    const sentChannels = Array.from(preloadSrc.matchAll(/ipcRenderer\.send\("([^"]+)"/g)).map((m) => m[1]);
    expect(sentChannels.length).toBeGreaterThanOrEqual(12);
    for (const ch of sentChannels) {
      expect(mainSrc).toContain(`ipcMain.on("${ch}"`);
    }
    expect(mainSrc).toContain("toggle_window");
  });

  it("SoonyCharacterGuide renders multi-step AYO tour and hides cleanly on dismiss", () => {
    const onClose = vi.fn();
    const { rerender } = render(
      <SoonyCharacterGuide open={false} mode="onboarding" onClose={onClose} />
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    rerender(<SoonyCharacterGuide open={true} mode="explain" onClose={onClose} />);
    expect(screen.getByText("جولة سريعة داخل سوني")).toBeInTheDocument();
    fireEvent.click(screen.getByText("التالي"));
    expect(screen.getByText("حفظ أي رد بضغطة واحدة")).toBeInTheDocument();
    fireEvent.click(screen.getByText("فهمت، إخفاء"));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("SettingsView supports AYO 6-theme cards (Frutiger Aero) and Gaming HUD controls", () => {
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
          privacy_blacklist: ["password"],
          hotkeys: { wake: "Ctrl+Shift+Space", silent_ask: "Alt+Shift+S", incognito: "Ctrl+Shift+P", mute_mic: "Ctrl+Shift+M", gaming_mode: "Ctrl+Shift+G", cancel: "Escape" },
        } as any}
        micLevel={0.45}
        audioDevices={{ input_name: "Mic", output_name: "Spk" }}
        onUpdateSettings={onUpdateSettings}
        onRefresh={vi.fn().mockResolvedValue(undefined)}
      />
    );
    fireEvent.click(screen.getByText("Frutiger Aero"));
    expect(onUpdateSettings).toHaveBeenCalledWith({ theme: "frutiger-aero" });
  });

  it("HomeView noisy-room toggle and LogsHealthView disk space monitor work cleanly", () => {
    const onUpdateSettings = vi.fn().mockResolvedValue(undefined);
    render(
      <HomeView
        settings={{ theme: "aurora-light", user_name: "محمد", noisy_room_mode: false } as any}
        health={{ wake_model_ready: true, total_soony_ram_mb: 720 } as any}
        phase="standby"
        phaseDetail=""
        micLevel={0.1}
        audioDevices={{ input_name: "Mic", output_name: "Spk" }}
        onWake={vi.fn()}
        onCancel={vi.fn()}
        onUpdateSettings={onUpdateSettings}
        onRefreshHealth={vi.fn().mockResolvedValue(undefined)}
        onRunAgent={vi.fn().mockResolvedValue(undefined)}
      />
    );
    fireEvent.click(screen.getByText("وضع الضوضاء"));
    expect(onUpdateSettings).toHaveBeenCalledWith({ noisy_room_mode: true });

    render(
      <LogsHealthView
        settings={{ theme: "aurora-light" } as any}
        health={{ total_soony_ram_mb: 744.1, backend_ram_mb: 236.7, electron_ram_mb: 507.4, ram_budget_mb: 1024, within_budget: true, backend_cpu_pct: 5, system_cpu_pct: 20, system_ram_pct: 44, disk_free_gb: 310.4, disk_budget_ok: true, last_provider: "gemini", last_latency_ms: 820, phase: "standby" } as any}
        logs={[]}
        onClearLogsLocal={vi.fn()}
      />
    );
    expect(screen.getByText("310.4 GB")).toBeInTheDocument();
  });

  it("SettingsView renders Connected Accounts Hub and Leda soft-lively voice controls", async () => {
    const onUpdateSettings = vi.fn().mockResolvedValue(undefined);
    const origFetch = globalThis.fetch;
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        total: 2,
        connected_count: 1,
        accounts: [
          {
            provider: "github",
            display_name: "GitHub",
            category: "developer",
            auth_kind: "api+browser",
            fields: [{ key: "token", label: "PAT", secret: true, placeholder: "ghp_..." }],
            login_url: "https://github.com/login",
            capabilities_ar: "إدارة المستودعات",
            connected: true,
            status: "connected",
            account_label: "adel",
            masked_fields: { token: "ghp_...1234" },
          },
        ],
      }),
    } as any);

    try {
      render(
        <SettingsView
          settings={{
            theme: "superdesign-void",
            gemini_tts_voice: "Leda",
            voice_style: "soft-lively",
            tts_engine: "auto",
            mic_gain: 1.6,
            wake_sensitivity: 0.72,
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
          } as any}
          micLevel={0.1}
          audioDevices={{ input_name: "Mic", output_name: "Spk" }}
          onUpdateSettings={onUpdateSettings}
          onRefresh={vi.fn().mockResolvedValue(undefined)}
        />
      );
      expect(await screen.findByText("GitHub")).toBeInTheDocument();
      expect(screen.getByLabelText("نبرة صوت سوني")).toHaveValue("Leda");
      const styleSel = screen.getByLabelText("أسلوب وتفاعل الصوت");
      expect(styleSel).toHaveValue("soft-lively");
      fireEvent.change(styleSel, { target: { value: "enthusiastic" } });
      expect(onUpdateSettings).toHaveBeenCalledWith({ voice_style: "enthusiastic" });
      expect(screen.getByText("جرّب صوت سوني دلوقتي")).toBeInTheDocument();
    } finally {
      globalThis.fetch = origFetch;
    }
  });

  it("HomeView GitHub quick pill navigates to Settings Accounts Hub", () => {
    const onNavigateTab = vi.fn();
    render(
      <HomeView
        settings={{ theme: "superdesign-void", user_name: "محمد" } as any}
        health={{ wake_model_ready: true, total_soony_ram_mb: 320 } as any}
        phase="standby"
        phaseDetail=""
        micLevel={0.1}
        audioDevices={{ input_name: "Mic", output_name: "Spk" }}
        onWake={vi.fn()}
        onCancel={vi.fn()}
        onUpdateSettings={vi.fn().mockResolvedValue(undefined)}
        onRefreshHealth={vi.fn().mockResolvedValue(undefined)}
        onRunAgent={vi.fn().mockResolvedValue(undefined)}
        onNavigateTab={onNavigateTab}
      />
    );
    fireEvent.click(screen.getByText("ربط GitHub وحساباتي"));
    expect(onNavigateTab).toHaveBeenCalledWith("settings");
  });

  it("VoiceAudioSection renders rate/pitch sliders and gender-filtered Gemini voices", async () => {
    const onUpdateSettings = vi.fn().mockResolvedValue(undefined);
    const origFetch = globalThis.fetch;
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        ok: true,
        voice: "Leda",
        style: "soft-lively",
        rate: "+6%",
        pitch: "+2Hz",
        engine: "auto",
        engine_used: "edge",
        model_used: "ar-EG-SalmaNeural",
      }),
    } as any);
    globalThis.fetch = fetchMock;

    try {
      const baseSettings = {
        theme: "superdesign-void",
        wake_word: "سوني",
        wake_cue_text: "معاك يا حبي",
        voice_gender: "female",
        voice_style: "soft-lively",
        tts_engine: "auto",
        gemini_tts_voice: "Leda",
        tts_rate: "+6%",
        tts_pitch: "+2Hz",
        mic_gain: 1.6,
        wake_sensitivity: 0.78,
        tts_volume: 100,
        continuous_window_sec: 10,
      } as any;

      const { rerender } = render(
        <VoiceAudioSection
          settings={baseSettings}
          micLevel={0.1}
          audioDevices={{ input_name: "Mic", output_name: "Spk" }}
          cardCls=""
          inputCls=""
          onUpdateSettings={onUpdateSettings}
          onRefresh={vi.fn().mockResolvedValue(undefined)}
        />
      );

      const rateSlider = screen.getByLabelText("سرعة النطق") as HTMLInputElement;
      const pitchSlider = screen.getByLabelText("درجة دفء وطبقة الصوت") as HTMLInputElement;
      expect(rateSlider).toHaveValue("6");
      expect(pitchSlider).toHaveValue("2");
      expect(screen.getByText("سرعة النطق").parentElement).toHaveTextContent("+6%");
      expect(screen.getByText("درجة دفء وطبقة الصوت").parentElement).toHaveTextContent("+2Hz");
      const resetBtn = screen.getByRole("button", { name: /استعادة الافتراضي/ });
      expect(resetBtn).toBeDisabled();

      fireEvent.change(rateSlider, { target: { value: "-5" } });
      expect(onUpdateSettings).toHaveBeenCalledWith({ tts_rate: "-5%" });

      fireEvent.change(pitchSlider, { target: { value: "3" } });
      expect(onUpdateSettings).toHaveBeenCalledWith({ tts_pitch: "+3Hz" });

      const genderSelect = screen.getByLabelText("جنس وشخصية الصوت") as HTMLSelectElement;
      expect(genderSelect.options[0].textContent).toContain("صوت بنت مصرية رقيقة وجميلة");
      expect(genderSelect.options[1].textContent).toContain("صوت شاب مصري واضح ودافي");

      const voiceSelect = screen.getByLabelText("نبرة صوت سوني") as HTMLSelectElement;
      const femaleVals = Array.from(voiceSelect.options).map((o) => o.value);
      expect(femaleVals).toContain("Leda");
      expect(femaleVals).toContain("Achernar");
      expect(femaleVals).toContain("Sulafat");
      expect(femaleVals).not.toContain("Pulcherrima");
      expect(femaleVals).not.toContain("Achird");
      expect(femaleVals).not.toContain("Kore");
      expect(femaleVals).not.toContain("Erinome");
      expect(femaleVals).not.toContain("Puck");

      fireEvent.change(genderSelect, { target: { value: "male" } });
      expect(onUpdateSettings).toHaveBeenCalledWith({
        voice_gender: "male",
        gemini_tts_voice: "Achird",
        tts_voice: "ar-EG-ShakirNeural",
        piper_voice_id: "arabic-kareem",
        tts_rate: "+2%",
        tts_pitch: "+0Hz",
      });

      fireEvent.click(screen.getByText("جرّب صوت سوني دلوقتي"));
      await waitFor(() => {
        expect(
          screen.getByText(/edge · ar-EG-SalmaNeural · soft-lively · \+6% · \+2Hz/)
        ).toBeInTheDocument();
      });
      const testVoiceCall = fetchMock.mock.calls.find(([u]) => String(u).includes("/audio/test-voice"));
      expect(testVoiceCall).toBeTruthy();
      expect(JSON.parse(String((testVoiceCall?.[1] as RequestInit)?.body))).toMatchObject({
        voice_gender: "female",
        gemini_tts_voice: "Leda",
        tts_rate: "+6%",
        tts_pitch: "+2Hz",
      });

      rerender(
        <VoiceAudioSection
          settings={{
            ...baseSettings,
            tts_rate: "-3%",
            tts_pitch: "-2Hz",
          }}
          micLevel={0.1}
          audioDevices={{ input_name: "Mic", output_name: "Spk" }}
          cardCls=""
          inputCls=""
          onUpdateSettings={onUpdateSettings}
          onRefresh={vi.fn().mockResolvedValue(undefined)}
        />
      );
      const activeResetBtn = screen.getByRole("button", { name: /استعادة الافتراضي/ });
      expect(activeResetBtn).not.toBeDisabled();
      fireEvent.click(activeResetBtn);
      expect(onUpdateSettings).toHaveBeenCalledWith({ tts_rate: "+6%", tts_pitch: "+2Hz" });

      rerender(
        <VoiceAudioSection
          settings={{
            ...baseSettings,
            voice_gender: "male",
            gemini_tts_voice: "Achird",
            tts_rate: "+2%",
            tts_pitch: "+0Hz",
          }}
          micLevel={0.1}
          audioDevices={{ input_name: "Mic", output_name: "Spk" }}
          cardCls=""
          inputCls=""
          onUpdateSettings={onUpdateSettings}
          onRefresh={vi.fn().mockResolvedValue(undefined)}
        />
      );

      expect(screen.getByLabelText("جنس وشخصية الصوت")).toHaveValue("male");
      const maleSelect = screen.getByLabelText("نبرة صوت سوني") as HTMLSelectElement;
      const maleVals = Array.from(maleSelect.options).map((o) => o.value);
      expect(maleSelect).toHaveValue("Achird");
      expect(maleVals).toEqual([
        "Achird",
        "Puck",
        "Zubenelgenubi",
        "Enceladus",
        "Umbriel",
        "Fenrir",
        "Charon",
        "Orus",
        "Pulcherrima",
      ]);
      expect(maleVals).not.toContain("Kore");
      expect(maleVals).not.toContain("Erinome");
      expect(maleVals).not.toContain("Leda");
      expect(maleVals).not.toContain("Achernar");
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});
