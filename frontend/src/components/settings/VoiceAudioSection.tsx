import { useState } from "react";
import { Mic, RefreshCw, Volume2 } from "lucide-react";
import { apiJson } from "../../utils/api";
import { ToggleSwitch } from "../ToggleSwitch";
import type { SoonySettings } from "../../types";
import { getSettingsErrorMsg, sliderBg, type UpdateSettingsFn } from "./settingsHelpers";

interface Props {
  settings: SoonySettings;
  micLevel: number;
  audioDevices: { input_name: string; output_name: string };
  cardCls: string;
  inputCls: string;
  onUpdateSettings: UpdateSettingsFn;
  onRefresh: () => Promise<void>;
  onShowToast?: (msg: string) => void;
}

const FEMALE_GEMINI_VOICES: { value: string; label: string }[] = [
  { value: "Leda", label: "Leda — بنت قاهرية رقيقة وناعمة وجميلة (افتراضي ★)" },
  { value: "Achernar", label: "Achernar — بنت رقيقة وهادية بدفء ناعم" },
  { value: "Sulafat", label: "Sulafat — بنت قاهرية دافية وإنسانية أوي بنبرة متغيرة" },
  { value: "Vindemiatrix", label: "Vindemiatrix — بنت رقيقة وهادية بدفء وحنان" },
  { value: "Despina", label: "Despina — بنت عذبة، واضحة، وسلسة في المصري والإنجليزي" },
  { value: "Laomedeia", label: "Laomedeia — بنت رايقة، ناعمة، وبنبرة حوار طبيعية جداً" },
  { value: "Autonoe", label: "Autonoe — بنت حيوية، مبتسمة، وعفوية قريبة من القلب" },
  { value: "Callirrhoe", label: "Callirrhoe — بنت بسيطة وعفوية بكلام مريح وسلس" },
  { value: "Zephyr", label: "Zephyr — بنت مشرقة وسريعة البديهة" },
  { value: "Aoede", label: "Aoede — بنت معبرة وواثقة" },
];

const MALE_GEMINI_VOICES: { value: string; label: string }[] = [
  { value: "Achird", label: "Achird — شاب مصري دافئ وودود بطبيعية (افتراضي للشاب ★)" },
  { value: "Puck", label: "Puck — شاب حيوي ومقبل وعفوي" },
  { value: "Zubenelgenubi", label: "Zubenelgenubi — شاب رايق وكاجوال بكلام طبيعي" },
  { value: "Enceladus", label: "Enceladus — شاب صوته هادي وناعم بنفَس قريب" },
  { value: "Umbriel", label: "Umbriel — شاب مريح وبسيط وسلس في الحوار" },
  { value: "Fenrir", label: "Fenrir — شاب واضح ومندفع بحماس متزن" },
  { value: "Charon", label: "Charon — شاب رزين وصوت عميق ومطمئن" },
  { value: "Orus", label: "Orus — شاب حازم وواثق ومباشر" },
  { value: "Pulcherrima", label: "Pulcherrima — شاب متأنق وهادئ وواضح في النطق" },
];

function parseSignedOffset(raw: string | undefined, fallback: number, min: number, max: number): number {
  if (!raw) return fallback;
  const m = raw.trim().match(/^([+-]?\d+)/);
  if (!m) return fallback;
  const parsed = parseInt(m[1], 10);
  if (!Number.isFinite(parsed)) return fallback;
  return Math.max(min, Math.min(max, parsed));
}

function formatSignedOffset(value: number, unit: "%" | "Hz"): string {
  return `${value >= 0 ? "+" : ""}${value}${unit}`;
}

const DEMO_OFFLINE_PRESETS: { id: string; label: string; text?: string }[] = [
  { id: "greet", label: "الترحيب الرسمي" },
  {
    id: "identity",
    label: "أنا سوني (تعريف)",
    text: "أنا سوني، مساعدتك الذكية المصرية! بسمعك، بفهم الشاشة معاك، وبنفذ معاك الشغل خطوة بخطوة.",
  },
  {
    id: "story",
    label: "قصة سوني للعرض",
    text: "خليني أحكيلكم عن طالب. طالب فاهم، شاطر، بس الدنيا كانت كتير عليه.\nمحاضرات، وتكاليف، وشغل بيتراكم، وكل يوم يقول «بكرة أعملها»… وبكرة يبقى امبارح.\nيوم من الأيام قعد على اللابتوب بعد نص الليل، والعرض بتاعه لسه صفحة بيضا.\nبص على الشاشة وقال: أنا مش هخلص.\nوأنا كنت قاعدة معاه على الشاشة دي.\nما عملتش مكانه… عملت معاه. فكرنا سوا، رتبنا اللي مبعزق، وجهزنا اللي ناقص خطوة خطوة.\nصحى الصبح، العرض جاهز، والملفات مترتبة، وراح الكلية وهو مش شايل هم حاجة.\nأنا سوني. ولسه معاه… ومعاكم.",
  },
  {
    id: "capabilities",
    label: "قدرات سوني",
    text: "أنا أقدر أفتحلك البرامج، أرتب ملفاتك، أبحثلك على الويب، وأعملك عروض وملفات كاملة — قولي بس تحب نبدأ بإيه!",
  },
  {
    id: "offline",
    label: "جاهزية الأوفلاين",
    text: "حتى لو النت قطع، أنا لسه معاك وبشتغل محلياً بأقصى سرعة عشان الديمو يكمل من غير أي عطل!",
  },
];

export function VoiceAudioSection({
  settings,
  micLevel,
  audioDevices,
  cardCls,
  inputCls,
  onUpdateSettings,
  onRefresh,
  onShowToast,
}: Props) {
  const [refreshingDevices, setRefreshingDevices] = useState(false);
  const [testingVoice, setTestingVoice] = useState(false);
  const [voiceTestMsg, setVoiceTestMsg] = useState("");
  const [downloadingPiper, setDownloadingPiper] = useState(false);
  const [piperMsg, setPiperMsg] = useState("");
  const [downloadingWhisper, setDownloadingWhisper] = useState(false);
  const [whisperMsg, setWhisperMsg] = useState("");
  const [enrollingWake, setEnrollingWake] = useState(false);
  const [clearingWake, setClearingWake] = useState(false);
  const [confirmClearWake, setConfirmClearWake] = useState(false);
  const [wakeEnrollMsg, setWakeEnrollMsg] = useState("");
  const [testingCue, setTestingCue] = useState(false);

  const thresholdPct = Math.round(
    (1.0 - Math.min(0.95, Math.max(0.2, settings.wake_sensitivity || 0.72))) * 75 + 12
  );
  const micPct = Math.min(100, Math.round(micLevel * 100));
  const isMale = settings.voice_gender === "male";
  const voiceOptions = isMale ? MALE_GEMINI_VOICES : FEMALE_GEMINI_VOICES;
  const activeGeminiVoice = voiceOptions.some((v) => v.value === settings.gemini_tts_voice)
    ? (settings.gemini_tts_voice as string)
    : voiceOptions[0].value;
  const defaultRate = isMale ? 2 : 6;
  const defaultPitch = isMale ? 0 : 2;
  const defaultRateStr = formatSignedOffset(defaultRate, "%");
  const defaultPitchStr = formatSignedOffset(defaultPitch, "Hz");
  const rateVal = parseSignedOffset(settings.tts_rate, defaultRate, -10, 10);
  const pitchVal = parseSignedOffset(settings.tts_pitch, defaultPitch, -10, 10);
  const activeRateStr = formatSignedOffset(rateVal, "%");
  const activePitchStr = formatSignedOffset(pitchVal, "Hz");
  const rawPauseGrace =
    typeof settings.speech_pause_grace_sec === "number" &&
    Number.isFinite(settings.speech_pause_grace_sec)
      ? settings.speech_pause_grace_sec
      : 1.8;
  const pauseGraceSliderVal = Math.max(0.6, Math.min(4.0, rawPauseGrace));

  const safePatch = (patch: Partial<SoonySettings>) => {
    void Promise.resolve(onUpdateSettings(patch)).catch((err) => {
      onShowToast?.(getSettingsErrorMsg(err, "تعذر تحديث إعداد الصوت"));
    });
  };

  const handleRefreshDevices = async () => {
    if (refreshingDevices) return;
    setRefreshingDevices(true);
    try {
      await apiJson("/audio/refresh-devices", { method: "POST" });
      await onRefresh();
      onShowToast?.("تم تحديث أجهزة الصوت الافتراضية ✓");
    } catch (err) {
      onShowToast?.(getSettingsErrorMsg(err, "تعذر تحديث أجهزة الصوت"));
    } finally {
      setRefreshingDevices(false);
    }
  };

  const handleTestVoice = async (customText?: string) => {
    if (testingVoice) return;
    setTestingVoice(true);
    setVoiceTestMsg("سوني بتتكلم دلوقتي...");
    try {
      const reqBody: Record<string, string> = {
        voice_gender: settings.voice_gender || "female",
        tts_engine: settings.tts_engine || "auto",
        gemini_tts_voice: activeGeminiVoice,
        voice_style: settings.voice_style || "soft-lively",
        tts_rate: activeRateStr,
        tts_pitch: activePitchStr,
      };
      if (customText) {
        reqBody.text = customText;
      }
      const d = await apiJson<{
        ok?: boolean;
        voice?: string;
        style?: string;
        rate?: string;
        pitch?: string;
        engine?: string;
        engine_used?: string;
        model_used?: string;
      }>("/audio/test-voice", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(reqBody),
      });
      if (d?.ok) {
        let summaryParts: string[];
        if (d.engine_used) {
          const engLabel = d.engine_used === "gemini-pack" ? "gemini-pack (أوفلاين ✓)" : d.engine_used;
          summaryParts =
            d.engine_used === "gemini" || d.engine_used === "gemini-pack"
              ? [
                  engLabel,
                  d.voice,
                  d.model_used && d.model_used !== d.voice ? d.model_used : undefined,
                  d.style,
                  d.rate,
                  d.pitch,
                ].filter((x): x is string => Boolean(x))
              : [d.engine_used, d.model_used, d.style, d.rate, d.pitch].filter(
                  (x): x is string => Boolean(x)
                );
        } else {
          summaryParts = [d.voice, d.style, d.rate, d.pitch].filter(
            (x): x is string => Boolean(x)
          );
        }
        setVoiceTestMsg(`✓ شغال (${summaryParts.join(" · ")})`);
      } else {
        setVoiceTestMsg("تعذر تشغيل عينة الصوت");
        onShowToast?.("تعذر تشغيل عينة الصوت — تحقق من إعدادات الصوت ومفتاح Gemini");
      }
    } catch (err) {
      const msg = getSettingsErrorMsg(err, "تأكد من تشغيل السيرفر ومفتاح Gemini");
      setVoiceTestMsg(msg);
      onShowToast?.(msg);
    } finally {
      setTestingVoice(false);
    }
  };

  const handleDownloadPiper = async () => {
    if (downloadingPiper) return;
    setDownloadingPiper(true);
    setPiperMsg("جاري تنزيل نموذج الصوت البشري المحلي...");
    try {
      const d = await apiJson<{ ok?: boolean; message?: string }>("/audio/download-piper-voice", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ voice_id: settings.piper_voice_id || "arabic-female" }),
      });
      if (d?.ok) {
        setPiperMsg("تم تجهيز الصوت البشري المحلي بنجاح ✓");
        onShowToast?.("تم تجهيز الصوت البشري المحلي ✓");
        await onRefresh();
      } else {
        const msg = d?.message || "تعذر التنزيل، تأكد من الاتصال";
        setPiperMsg(msg);
        onShowToast?.(msg);
      }
    } catch (err) {
      const msg = getSettingsErrorMsg(err, "تعذر الاتصال بالسيرفر");
      setPiperMsg(msg);
      onShowToast?.(msg);
    } finally {
      setDownloadingPiper(false);
    }
  };

  const handleDownloadWhisper = async () => {
    if (downloadingWhisper || settings.offline_stt_model === "off") return;
    setDownloadingWhisper(true);
    setWhisperMsg("جاري تنزيل نموذج Whisper المحلي...");
    try {
      const d = await apiJson<{ ok?: boolean; message?: string }>("/audio/download-whisper-model", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model_id: settings.offline_stt_model || "base" }),
      });
      const msg = d?.message || (d?.ok ? "تم التحميل ✓" : "تعذر التحميل");
      setWhisperMsg(msg);
      onShowToast?.(msg);
    } catch (err) {
      const msg = getSettingsErrorMsg(err, "تعذر الاتصال بالسيرفر");
      setWhisperMsg(msg);
      onShowToast?.(msg);
    } finally {
      setDownloadingWhisper(false);
    }
  };

  const handleEnrollWake = async () => {
    if (enrollingWake) return;
    setEnrollingWake(true);
    setWakeEnrollMsg("قول «سوني» بصوتك الطبيعي دلوقتي (1.7 ث)...");
    try {
      const d = await apiJson<{ message?: string }>("/voice/enroll-wake", { method: "POST" });
      const msg = d?.message || "تم حفظ البصمة ✓";
      setWakeEnrollMsg(msg);
      onShowToast?.(msg);
      await onRefresh();
    } catch (err) {
      const msg = getSettingsErrorMsg(err, "تعذر التسجيل حالياً");
      setWakeEnrollMsg(msg);
      onShowToast?.(msg);
    } finally {
      setEnrollingWake(false);
    }
  };

  const handleClearWake = async () => {
    if (clearingWake) return;
    setClearingWake(true);
    try {
      await apiJson("/voice/enroll-wake", { method: "DELETE" });
      setConfirmClearWake(false);
      setWakeEnrollMsg("تم مسح البصمات المخصصة.");
      onShowToast?.("تم مسح بصمات النداء المخصصة ✓");
      await onRefresh();
    } catch (err) {
      onShowToast?.(getSettingsErrorMsg(err, "تعذر مسح البصمات الصوتية"));
    } finally {
      setClearingWake(false);
    }
  };

  const handleTestCue = async () => {
    if (testingCue) return;
    setTestingCue(true);
    try {
      await apiJson("/voice/test-cue", { method: "POST" });
    } catch (err) {
      onShowToast?.(getSettingsErrorMsg(err, "تعذر تشغيل نغمة النداء"));
    } finally {
      setTestingCue(false);
    }
  };

  return (
    <section className={`p-5 rounded-[22px] border space-y-4 ${cardCls}`}>
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2 font-extrabold text-sm">
          <Mic className="w-4 h-4 text-accent" aria-hidden="true" />
          الصوت والنداء («{settings.wake_word}» ← «{settings.wake_cue_text}»)
        </div>
        <button
          type="button"
          disabled={refreshingDevices}
          onClick={() => void handleRefreshDevices()}
          className="px-3 py-1.5 rounded-xl chip-neutral text-xs font-bold inline-flex items-center gap-1 disabled:opacity-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${refreshingDevices ? "animate-spin" : ""}`} aria-hidden="true" />
          {refreshingDevices ? "جاري التحديث..." : "تحديث المايك الافتراضي"}
        </button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
        <div className="p-4 rounded-2xl glass-subtle border border-current/10 space-y-3">
          <div className="flex items-center justify-between">
            <span className="font-bold inline-flex items-center gap-1.5">
              <Mic className="w-3.5 h-3.5 text-accent" aria-hidden="true" /> {audioDevices.input_name}
            </span>
            <span
              className={`px-2.5 py-0.5 rounded-full text-[10.5px] font-bold ${
                micPct >= thresholdPct ? "bg-emerald-500 text-white" : "chip-neutral opacity-80"
              }`}
            >
              {micPct >= thresholdPct ? "صوت واضح ✓" : "هادئ · في الانتظار"}
            </span>
          </div>
          <div className="text-[11px] opacity-75 flex items-center gap-1.5">
            <Volume2 className="w-3.5 h-3.5 text-emerald-500" aria-hidden="true" /> السماعة: {audioDevices.output_name}
          </div>
          <div>
            <div className="flex justify-between text-[10.5px] opacity-75 mb-1.5">
              <span>اختبار المايك الحي ({micPct}%)</span>
              <span>حد الالتقاط ({thresholdPct}%)</span>
            </div>
            <div className="relative h-2.5 w-full rounded-full bg-white/10 overflow-hidden">
              <div
                className="h-full rounded-full transition-all duration-75"
                style={{
                  width: `${micPct}%`,
                  background: "linear-gradient(90deg, #ff5e00 0%, #fbbf24 100%)",
                  boxShadow: "0 0 10px rgba(255,115,0,0.5)",
                }}
              />
              <div
                aria-hidden="true"
                className="absolute top-0 bottom-0 w-0.5 border-r-2 border-dashed border-amber-300"
                style={{ left: `${thresholdPct}%` }}
              />
            </div>
          </div>
        </div>

        <div className="space-y-3">
          <div>
            <label className="flex justify-between font-semibold mb-1">
              <span>مستوى صوت سوني</span>
              <span className="font-mono text-accent">{settings.tts_volume ?? 100}%</span>
            </label>
            <input
              type="range"
              min="30"
              max="140"
              step="5"
              aria-label="مستوى صوت سوني"
              value={settings.tts_volume ?? 100}
              onChange={(e) => safePatch({ tts_volume: parseInt(e.target.value, 10) })}
              style={sliderBg((((settings.tts_volume ?? 100) - 30) / 110) * 100)}
              className="w-full soony-range"
            />
          </div>
          <div>
            <label className="flex justify-between font-semibold mb-1">
              <span>قوة المايك</span>
              <span className="font-mono text-accent">{(settings.mic_gain ?? 1.6).toFixed(1)}x</span>
            </label>
            <input
              type="range"
              min="0.6"
              max="3.0"
              step="0.1"
              aria-label="قوة المايك"
              value={settings.mic_gain ?? 1.6}
              onChange={(e) => safePatch({ mic_gain: parseFloat(e.target.value) })}
              style={sliderBg((((settings.mic_gain ?? 1.6) - 0.6) / 2.4) * 100)}
              className="w-full soony-range"
            />
          </div>
          <div>
            <label className="flex justify-between font-semibold mb-1">
              <span>حساسية النداء الصوتي</span>
              <span className="font-mono text-accent">{Math.round((settings.wake_sensitivity ?? 0.72) * 100)}%</span>
            </label>
            <input
              type="range"
              min="0.2"
              max="0.95"
              step="0.05"
              aria-label="حساسية النداء الصوتي"
              value={settings.wake_sensitivity ?? 0.72}
              onChange={(e) => safePatch({ wake_sensitivity: parseFloat(e.target.value) })}
              style={sliderBg((((settings.wake_sensitivity ?? 0.72) - 0.2) / 0.75) * 100)}
              className="w-full soony-range"
            />
          </div>
          <div>
            <label className="flex justify-between font-semibold mb-1">
              <span>مهلة المتابعة قبل سؤال المساعدة</span>
              <span className="font-mono text-accent">{settings.continuous_window_sec ?? 30} ث</span>
            </label>
            <input
              type="range"
              min="10"
              max="60"
              step="5"
              aria-label="مهلة المتابعة"
              value={settings.continuous_window_sec ?? 30}
              onChange={(e) => safePatch({ continuous_window_sec: parseInt(e.target.value, 10) })}
              style={sliderBg((((settings.continuous_window_sec ?? 30) - 10) / 50) * 100)}
              className="w-full soony-range"
            />
          </div>
          <div>
            <label className="flex justify-between font-semibold mb-1">
              <span>مهلة التريث قبل الرد (لو هتكمل كلام)</span>
              <span className="font-mono text-accent">{rawPauseGrace.toFixed(1)} ثانية</span>
            </label>
            <input
              type="range"
              min="0.6"
              max="4.0"
              step="0.2"
              aria-label="مهلة التريث قبل الرد (لو هتكمل كلام)"
              value={pauseGraceSliderVal}
              onChange={(e) => {
                const next = Math.round(parseFloat(e.target.value) * 10) / 10;
                if (Number.isFinite(next)) {
                  safePatch({ speech_pause_grace_sec: next });
                }
              }}
              style={sliderBg(((pauseGraceSliderVal - 0.6) / 3.4) * 100)}
              className="w-full soony-range"
            />
            <p className="text-[11px] opacity-70 mt-1 leading-relaxed">
              تستنى قد إيه بهدوء بعد ما تقفل كلام عشان لو هتضيف جملة تانية بدون ما تقاطعك
            </p>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
        <div>
          <label className="block font-semibold mb-1">صوت وشخصية سوني:</label>
          <select
            aria-label="جنس وشخصية الصوت"
            value={settings.voice_gender || "female"}
            onChange={(e) => {
              const g = e.target.value as "female" | "male";
              safePatch({
                voice_gender: g,
                gemini_tts_voice: g === "female" ? "Leda" : "Achird",
                tts_voice: g === "female" ? "ar-EG-SalmaNeural" : "ar-EG-ShakirNeural",
                piper_voice_id: g === "female" ? "arabic-female" : "arabic-kareem",
                tts_rate: g === "female" ? "+6%" : "+2%",
                tts_pitch: g === "female" ? "+2Hz" : "+0Hz",
              });
            }}
            className={`w-full px-3 py-2 rounded-xl border ${inputCls}`}
          >
            <option value="female">صوت بنت مصرية رقيقة وجميلة (الافتراضي)</option>
            <option value="male">صوت شاب مصري واضح ودافي</option>
          </select>
        </div>
        <div>
          <label className="block font-semibold mb-1">محرك الصوت الطبيعي (TTS):</label>
          <select
            aria-label="محرك الصوت"
            value={settings.tts_engine || "auto"}
            onChange={(e) => safePatch({ tts_engine: e.target.value as SoonySettings["tts_engine"] })}
            className={`w-full px-3 py-2 rounded-xl border ${inputCls}`}
          >
            <option value="auto">
              {isMale
                ? "تلقائي ذكي (Gemini شاب مصري ← Shakir ← Piper أوفلاين)"
                : "تلقائي ذكي (Gemini بنت مصرية ← Salma ← Piper أوفلاين)"}
            </option>
            <option value="gemini">Gemini Natural (أفضل نطق مصري طبيعي)</option>
            <option value="edge">
              {isMale ? "Microsoft Edge (ar-EG-ShakirNeural)" : "Microsoft Edge (ar-EG-SalmaNeural)"}
            </option>
            <option value="piper">Piper Arabic Open-Source (محلي بدون نت)</option>
          </select>
        </div>
        <div>
          <label className="block font-semibold mb-1">نبرة الصوت الطبيعي (Gemini TTS):</label>
          <select
            aria-label="نبرة صوت سوني"
            value={activeGeminiVoice}
            onChange={(e) => safePatch({ gemini_tts_voice: e.target.value })}
            className={`w-full px-3 py-2 rounded-xl border ${inputCls}`}
          >
            {voiceOptions.map((voice) => (
              <option key={voice.value} value={voice.value}>
                {voice.label}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="block font-semibold mb-1">أسلوب وتفاعل الصوت:</label>
          <select
            aria-label="أسلوب وتفاعل الصوت"
            value={settings.voice_style || "soft-lively"}
            onChange={(e) => safePatch({ voice_style: e.target.value as SoonySettings["voice_style"] })}
            className={`w-full px-3 py-2 rounded-xl border ${inputCls}`}
          >
            <option value="soft-lively">رقيق ناعم ودافئ قاهري (افتراضي ★)</option>
            <option value="enthusiastic">حماسي ونشيط ومبهج</option>
            <option value="calm-soft">هادي ناعم ومريح</option>
            <option value="natural">طبيعي عفوي بدون تكلف</option>
          </select>
        </div>
      </div>

      {/* Speech Rate & Pitch Warmth Sliders */}
      <div className="p-3.5 rounded-xl glass-subtle border border-current/10 space-y-3 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="font-bold opacity-85">ضبط سرعة ونغمة الصوت</span>
          <button
            type="button"
            disabled={rateVal === defaultRate && pitchVal === defaultPitch}
            onClick={() => safePatch({ tts_rate: defaultRateStr, tts_pitch: defaultPitchStr })}
            className="px-2.5 py-1 rounded-lg chip-neutral text-[11px] font-bold hover:brightness-110 disabled:opacity-45"
          >
            استعادة الافتراضي (<span dir="ltr">{defaultRateStr} · {defaultPitchStr}</span>)
          </button>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="flex justify-between font-semibold mb-1">
              <span>سرعة النطق</span>
              <span className="font-mono text-accent" dir="ltr">
                {activeRateStr}
              </span>
            </label>
            <input
              type="range"
              min="-10"
              max="10"
              step="1"
              aria-label="سرعة النطق"
              value={rateVal}
              onChange={(e) => safePatch({ tts_rate: formatSignedOffset(parseInt(e.target.value, 10), "%") })}
              style={sliderBg(((rateVal + 10) / 20) * 100)}
              className="w-full soony-range"
            />
            <div className="flex justify-between text-[10px] opacity-65 mt-1">
              <span>أهدأ وأبطأ</span>
              <span>
                واضح وحيوي (<span dir="ltr">{defaultRateStr}</span>)
              </span>
              <span>أسرع</span>
            </div>
          </div>
          <div>
            <label className="flex justify-between font-semibold mb-1">
              <span>درجة دفء وطبقة الصوت</span>
              <span className="font-mono text-accent" dir="ltr">
                {activePitchStr}
              </span>
            </label>
            <input
              type="range"
              min="-10"
              max="10"
              step="1"
              aria-label="درجة دفء وطبقة الصوت"
              value={pitchVal}
              onChange={(e) => safePatch({ tts_pitch: formatSignedOffset(parseInt(e.target.value, 10), "Hz") })}
              style={sliderBg(((pitchVal + 10) / 20) * 100)}
              className="w-full soony-range"
            />
            <div className="flex justify-between text-[10px] opacity-65 mt-1">
              <span>أعمق وأدفأ</span>
              <span>
                ناعم وواضح (<span dir="ltr">{defaultPitchStr}</span>)
              </span>
              <span>أرفع</span>
            </div>
          </div>
        </div>
      </div>

      {/* Instant Live Voice Test & Offline Gemini Demo Pack Bar */}
      <div className="p-3.5 rounded-xl glass-subtle border border-accent/25 space-y-2.5 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Volume2 className="w-4 h-4 text-accent" aria-hidden="true" />
            <span className="font-bold">تجربة صوت سوني القاهري الواضح دلوقتي</span>
            {voiceTestMsg && <span className="text-[11px] opacity-80">{voiceTestMsg}</span>}
          </div>
          <button
            type="button"
            disabled={testingVoice}
            onClick={() => void handleTestVoice()}
            className="px-4 py-1.5 rounded-xl btn-accent font-bold disabled:opacity-50"
          >
            {testingVoice ? "جاري النطق..." : "جرّب صوت سوني دلوقتي"}
          </button>
        </div>
        <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-current/10">
          <span className="text-[11px] opacity-75 font-semibold ml-1">باك العرض الجاهز أوفلاين (Gemini):</span>
          {DEMO_OFFLINE_PRESETS.map((preset) => (
            <button
              key={preset.id}
              type="button"
              disabled={testingVoice}
              onClick={() => void handleTestVoice(preset.text)}
              className="px-2.5 py-1 rounded-lg border pill-accent text-[11px] font-bold hover:brightness-110 disabled:opacity-50"
            >
              {preset.label}
            </button>
          ))}
        </div>
      </div>

      {/* Open-Source Local Human Arabic Voice (Piper ONNX) */}
      <div className="p-3.5 rounded-xl glass-subtle border border-current/10 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-2">
          <span className="font-bold">الصوت البشري المفتوح المصدر (Piper ONNX):</span>
          <select
            aria-label="اختيار صوت Piper المحلي"
            value={settings.piper_voice_id || "arabic-female"}
            onChange={(e) => safePatch({ piper_voice_id: e.target.value })}
            className={`px-2.5 py-1.5 rounded-lg border ${inputCls}`}
          >
            <option value="arabic-female">صوت نسائي بشري عربي</option>
            <option value="arabic-kareem">صوت رجالي بشري عربي</option>
          </select>
        </div>
        <div className="flex items-center gap-2">
          {piperMsg && <span className="text-[11px] opacity-80">{piperMsg}</span>}
          <button
            type="button"
            disabled={downloadingPiper}
            onClick={() => void handleDownloadPiper()}
            className="px-3 py-1.5 rounded-xl border pill-accent font-bold hover:brightness-110 disabled:opacity-50"
          >
            {downloadingPiper ? "جاري التنزيل..." : "تنزيل الصوت البشري المحلي (Piper)"}
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
        <div>
          <label className="block font-semibold mb-1">التعرف الصوتي المحلي الأوفلاين (Faster-Whisper):</label>
          <div className="flex items-center gap-2">
            <select
              aria-label="نموذج Whisper المحلي"
              value={settings.offline_stt_model || "base"}
              onChange={(e) => safePatch({ offline_stt_model: e.target.value })}
              className={`flex-1 px-3 py-2 rounded-xl border ${inputCls}`}
            >
              <option value="base">Base (عربي + إنجليزي سريع وخفيف - موصى به)</option>
              <option value="small">Small (دقة أعلى للعامية أوفلاين)</option>
              <option value="tiny">Tiny (أسرع وأخف ذاكرة)</option>
              <option value="off">تعطيل (الاعتماد على Gemini / Groq / Vosk فقط)</option>
            </select>
            <button
              type="button"
              disabled={downloadingWhisper || settings.offline_stt_model === "off"}
              onClick={() => void handleDownloadWhisper()}
              className="px-3 py-2 rounded-xl border pill-accent font-bold shrink-0 hover:brightness-110 disabled:opacity-50"
            >
              {downloadingWhisper ? "جاري..." : "تنزيل"}
            </button>
          </div>
          {whisperMsg && <div className="text-[10.5px] opacity-80 mt-1">{whisperMsg}</div>}
        </div>
        <div>
          <label className="block font-semibold mb-1">شكل سوني (الشكل البرتقالي الافتراضي / VRM مخصص):</label>
          <div className="flex items-center gap-2">
            <input
              value={settings.avatar_model_url ?? ""}
              onChange={(e) => safePatch({ avatar_model_url: e.target.value })}
              aria-label="مسار نموذج Avatar المخصص"
              placeholder="فارغ = شكل سوني البرتقالي (أو ./assets/soony.vrm)"
              className={`flex-1 px-3 py-2 rounded-xl border ${inputCls}`}
            />
            <button
              type="button"
              onClick={() =>
                safePatch({
                  avatar_model_url: settings.avatar_model_url ? "" : "./assets/soony.vrm",
                })
              }
              className="px-3 py-2 rounded-xl border pill-accent font-bold shrink-0 hover:brightness-110"
            >
              {settings.avatar_model_url ? "رجّع الشكل البرتقالي" : "VRM بشري"}
            </button>
          </div>
        </div>
      </div>

      {/* Personalized Custom Wake-Word Enrollment */}
      <div className="p-3.5 rounded-xl glass-subtle border border-current/10 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div>
          <div className="font-bold">تدريب النداء الصوتي بصوتك لكلمة «سوني»</div>
          <div className="text-[11px] opacity-70">
            سجّل نطقك لـ «سوني» (1.7 ثانية) عشان تلقط صوتك بسرعة ودقة أعلى.
          </div>
          {wakeEnrollMsg && <div className="text-[11px] text-accent font-semibold mt-0.5">{wakeEnrollMsg}</div>}
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={enrollingWake}
            onClick={() => void handleEnrollWake()}
            className="px-3 py-1.5 rounded-xl btn-accent font-bold disabled:opacity-50"
          >
            {enrollingWake ? "بسمعك..." : "سجّل «سوني» بصوتك"}
          </button>
          {confirmClearWake ? (
            <div className="inline-flex items-center gap-1">
              <button
                type="button"
                disabled={clearingWake}
                onClick={() => void handleClearWake()}
                className="px-2.5 py-1.5 rounded-xl bg-rose-600 text-white font-bold disabled:opacity-50"
              >
                {clearingWake ? "..." : "تأكيد المسح"}
              </button>
              <button
                type="button"
                disabled={clearingWake}
                onClick={() => setConfirmClearWake(false)}
                className="px-2 py-1.5 rounded-xl chip-neutral font-bold"
              >
                إلغاء
              </button>
            </div>
          ) : (
            <button
              type="button"
              disabled={clearingWake}
              onClick={() => setConfirmClearWake(true)}
              className="px-2.5 py-1.5 rounded-xl chip-neutral font-bold"
            >
              مسح
            </button>
          )}
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5">
        <div className="p-2.5 rounded-xl glass-subtle">
          <ToggleSwitch
            checked={settings.auto_gain_control !== false}
            onChange={(v) => safePatch({ auto_gain_control: v })}
            label="تضخيم تلقائي (AGC)"
          />
        </div>
        <div className="p-2.5 rounded-xl glass-subtle">
          <ToggleSwitch
            checked={settings.noisy_room_mode}
            onChange={(v) => safePatch({ noisy_room_mode: v })}
            label="وضع الغرفة الصاخبة"
          />
        </div>
        <div className="p-2.5 rounded-xl glass-subtle">
          <ToggleSwitch
            checked={settings.barge_in_enabled}
            onChange={(v) => safePatch({ barge_in_enabled: v })}
            label="المقاطعة أثناء الكلام"
          />
        </div>
        <div className="p-2.5 rounded-xl glass-subtle">
          <ToggleSwitch
            checked={settings.voice_reply_enabled}
            onChange={(v) => safePatch({ voice_reply_enabled: v })}
            label="الرد الصوتي التلقائي"
          />
        </div>
      </div>

      <div className="flex justify-end">
        <button
          type="button"
          disabled={testingCue}
          onClick={() => void handleTestCue()}
          className="px-3.5 py-1.5 rounded-xl border pill-accent text-xs font-bold hover:brightness-110 disabled:opacity-50"
        >
          {testingCue ? "جاري الاختبار..." : `اختبار نطق «${settings.wake_cue_text}»`}
        </button>
      </div>
    </section>
  );
}
