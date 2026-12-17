import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { OrbHeroCard } from "../src/components/home/OrbHeroCard";
import { VoiceAudioSection } from "../src/components/settings/VoiceAudioSection";

const BASE_SETTINGS = {
  theme: "superdesign-void",
  user_name: "محمد",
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

describe("v1.4.17 Speech pause grace slider & listening status indicator", () => {
  it("VoiceAudioSection renders speech_pause_grace_sec slider (0.6..4.0 step 0.2, default 1.8) and dispatches onUpdateSettings", () => {
    const onUpdateSettings = vi.fn().mockResolvedValue(undefined);

    const { rerender } = render(
      <VoiceAudioSection
        settings={BASE_SETTINGS}
        micLevel={0.1}
        audioDevices={{ input_name: "Mic", output_name: "Spk" }}
        cardCls=""
        inputCls=""
        onUpdateSettings={onUpdateSettings}
        onRefresh={vi.fn().mockResolvedValue(undefined)}
      />
    );

    const slider = screen.getByLabelText("مهلة التريث قبل الرد (لو هتكمل كلام)") as HTMLInputElement;
    expect(slider).toHaveAttribute("type", "range");
    expect(slider).toHaveAttribute("min", "0.6");
    expect(slider).toHaveAttribute("max", "4.0");
    expect(slider).toHaveAttribute("step", "0.2");
    expect(slider).toHaveValue("1.8");
    expect(screen.getByText("مهلة التريث قبل الرد (لو هتكمل كلام)").parentElement).toHaveTextContent(
      "1.8 ثانية"
    );
    expect(
      screen.getByText("تستنى قد إيه بهدوء بعد ما تقفل كلام عشان لو هتضيف جملة تانية بدون ما تقاطعك")
    ).toBeInTheDocument();

    fireEvent.change(slider, { target: { value: "2.6" } });
    expect(onUpdateSettings).toHaveBeenCalledWith({ speech_pause_grace_sec: 2.6 });

    fireEvent.change(slider, { target: { value: "0.8" } });
    expect(onUpdateSettings).toHaveBeenCalledWith({ speech_pause_grace_sec: 0.8 });

    rerender(
      <VoiceAudioSection
        settings={{ ...BASE_SETTINGS, speech_pause_grace_sec: 3.2 }}
        micLevel={0.1}
        audioDevices={{ input_name: "Mic", output_name: "Spk" }}
        cardCls=""
        inputCls=""
        onUpdateSettings={onUpdateSettings}
        onRefresh={vi.fn().mockResolvedValue(undefined)}
      />
    );

    expect(screen.getByLabelText("مهلة التريث قبل الرد (لو هتكمل كلام)")).toHaveValue("3.2");
    expect(screen.getByText("مهلة التريث قبل الرد (لو هتكمل كلام)").parentElement).toHaveTextContent(
      "3.2 ثانية"
    );
  });

  it("OrbHeroCard clearly shows phaseDetail during listening phase and falls back gracefully", () => {
    const commonProps = {
      settings: BASE_SETTINGS,
      health: { wake_model_ready: true, total_soony_ram_mb: 500 } as any,
      micLevel: 0.25,
      audioDevices: { input_name: "Mic", output_name: "Spk" },
      isDark: true,
      isVoid: true,
      nowClock: "03:00 م",
      lastUpdatedText: "03:00 م",
      refreshing: false,
      onManualRefresh: vi.fn(),
      onWake: vi.fn(),
      onCancel: vi.fn(),
      onUpdateSettings: vi.fn().mockResolvedValue(undefined),
      onRefreshHealth: vi.fn().mockResolvedValue(undefined),
    };

    const { rerender } = render(
      <OrbHeroCard {...commonProps} phase="listening" phaseDetail="مستنيك لو هتكمل كلام..." />
    );

    const listeningStatus = screen.getByTestId("orb-listening-status");
    expect(listeningStatus).toHaveTextContent("مستنيك لو هتكمل كلام...");

    rerender(<OrbHeroCard {...commonProps} phase="listening" phaseDetail="   " />);
    expect(screen.getByTestId("orb-listening-status")).toHaveTextContent("سامعاك دلوقتي...");

    rerender(<OrbHeroCard {...commonProps} phase="standby" phaseDetail="" />);
    expect(screen.queryByTestId("orb-listening-status")).not.toBeInTheDocument();
    expect(screen.getByText(/جاهزة للاستماع/)).toBeInTheDocument();
  });
});
