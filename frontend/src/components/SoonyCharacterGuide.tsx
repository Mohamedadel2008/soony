import { Sparkles, Volume2, X } from "lucide-react";
import { useEffect, useState } from "react";
import soonyOrbImg from "../../assets/soony-icon.png";
import { apiJson } from "../utils/api";

export type GuidePageKey = "onboarding" | "explain" | "workspace" | "memory" | "settings";

interface TourStep {
  title: string;
  body: string;
}

const PAGE_TOURS: Record<GuidePageKey, TourStep[]> = {
  onboarding: [
    {
      title: "أهلاً بيك في سوني! أنا مساعدتك الشخصية",
      body: "ناديني بـ «سوني» مباشرة أو اضغط Ctrl+Shift+Space، وهرد عليك بصوت بنت مصري وعبارة متجددة زي «أيوه، معاك / يلا بينا! / جاهزة للشغل» وأشوف الشاشة والكاميرا كمان.",
    },
    {
      title: "السؤال الصامت والقص بالماوس",
      body: "في أي وقت اضغط Alt+Shift+S لفتح الشريط السريع أو قص جزء من الشاشة وشاور بالماوس على أي كلمة.",
    },
    {
      title: "التحكم المباشر والخصوصية",
      body: "أقدر أفتح Word و Excel و Photoshop وأنظم ملفاتك قدامك، وبستأذنك بنافذة واضحة (Enter / Esc) قبل أي خطوة حساسة.",
    },
  ],
  explain: [
    {
      title: "جولة سريعة داخل سوني",
      body: "تقدر تتبدل بين سرعات التفكير، تستخدم الوضع الخفي أو وضع اللعب، وتتنقل بسرعة عبر Alt+1 حتى Alt+8 أو علامة ؟ للاختصارات.",
    },
    {
      title: "حفظ أي رد بضغطة واحدة",
      body: "من المحادثة تقدر تحوّل أي إجابة فوراً لملاحظة، مهمة، تذكير صوتي، أو ملف Word جاهز.",
    },
  ],
  workspace: [
    {
      title: "«مساحة العمل»: يومك كلّه في مكان واحد",
      body: "نظرة عامة بتجمع شريط اليوم الزمني، مؤقت التركيز، المهام، التذكيرات المنطوقة، المخرجات، وعاداتك اليومية.",
    },
    {
      title: "«التذكيرات» بصوت سوني",
      body: "قل لي إيه المطلوب وإمتى، وهفكرك في الميعاد بصوتي مع إشعار ويندوز وإطار كهرماني.",
    },
    {
      title: "«عاداتك» و«المخرجات»",
      body: "أنشئ أوضاع للشغل أو اللعب بتشتغل بكلمة واحدة، وكل ملف Word أو Excel بيتحفظ في المخرجات.",
    },
  ],
  memory: [
    {
      title: "«شبكة الذاكرة»: كل شيء أفتكره عنك",
      body: "كل نقطة هنا هي معلومة أو تفضيل تعلمته من شغلك. اسحب وكبّر الخريطة أو اضغط على أي نقطة لتعديلها.",
    },
    {
      title: "استيراد ذاكرتك بضغطة",
      body: "تقدر تستورد ملاحظاتك من أي مساعد تاني أو تمسح الذاكرة بأمان من زر المسح.",
    },
  ],
  settings: [
    {
      title: "ظبط سوني على مزاجك",
      body: "اختر بين 7 ثيمات، شوف اختبار المايك الحي، خصص المجلدات، وأدر النسخ الاحتياطي أو وضع اللعب.",
    },
  ],
};

interface Props {
  open: boolean;
  mode: GuidePageKey;
  userName?: string;
  theme?: string;
  onClose: () => void;
  onShowToast?: (msg: string) => void;
}

export function SoonyCharacterGuide({
  open,
  mode,
  userName = "باشمهندس محمد",
  onClose,
  onShowToast,
}: Props) {
  const [stepIdx, setStepIdx] = useState(0);
  const [speaking, setSpeaking] = useState(false);

  useEffect(() => {
    if (open) setStepIdx(0);
  }, [open, mode]);

  if (!open) return null;

  const steps = PAGE_TOURS[mode] || PAGE_TOURS.onboarding;
  const activeIdx = Math.min(stepIdx, steps.length - 1);
  const current = steps[activeIdx];
  const headline =
    mode === "onboarding" && activeIdx === 0 ? `أهلاً يا ${userName}! ${current.title}` : current.title;

  const speakGuide = async () => {
    if (speaking) return;
    setSpeaking(true);
    try {
      await apiJson("/voice/speak", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: `${headline}. ${current.body}` }),
      });
    } catch (err) {
      onShowToast?.(
        err instanceof Error && err.message ? err.message : "تعذر تشغيل القراءة الصوتية"
      );
    } finally {
      setSpeaking(false);
    }
  };

  return (
    <aside
      role="dialog"
      aria-label={headline}
      className="fixed bottom-16 end-5 z-50 w-[356px] max-w-[calc(100vw-2.5rem)] max-h-[calc(100vh-7rem)] overflow-y-auto rounded-[24px] surface-modal border-accent view-enter"
      style={{ padding: "18px" }}
    >
      <div className="flex items-start gap-3.5">
        {/* Soony Glossy Orange Orb Mascot */}
        <div
          aria-hidden="true"
          className="relative w-12 h-12 rounded-full flex items-center justify-center shrink-0"
        >
          <img
            src={soonyOrbImg}
            alt=""
            draggable={false}
            className="w-12 h-12 object-contain drop-shadow-[0_6px_14px_rgba(255,94,0,0.38)]"
          />
          <Sparkles className="w-3.5 h-3.5 text-amber-300 absolute -top-0.5 -right-0.5" />
        </div>

        <div className="flex-1 min-w-0 space-y-2">
          <div className="flex items-start justify-between gap-2">
            <h3 className="text-[13px] font-extrabold text-accent leading-snug">{headline}</h3>
            <button
              type="button"
              onClick={onClose}
              aria-label="إخفاء شخصية الشرح"
              className="p-1 rounded-lg hover:bg-current/10 opacity-70 hover:opacity-100 transition-colors shrink-0"
            >
              <X className="w-3.5 h-3.5" aria-hidden="true" />
            </button>
          </div>
          <p className="text-xs leading-relaxed opacity-80">{current.body}</p>

          <div className="flex items-center justify-between pt-2 border-t border-current/10">
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={speaking}
                onClick={() => void speakGuide()}
                aria-label="اسمع الشرح"
                className="p-1.5 rounded-lg pill-accent border transition-colors hover:brightness-110 disabled:opacity-50"
                title="سماع الشرح بصوت سوني"
              >
                <Volume2 className="w-3.5 h-3.5" aria-hidden="true" />
              </button>
              <div className="flex items-center gap-1" aria-hidden="true">
                {steps.map((_, i) => (
                  <span
                    key={i}
                    className={`h-1.5 rounded-full transition-all ${
                      i === activeIdx ? "w-4 bar-accent" : "w-1.5 bg-current/25"
                    }`}
                  />
                ))}
              </div>
            </div>

            <div className="flex items-center gap-1.5">
              {activeIdx < steps.length - 1 ? (
                <>
                  <button
                    type="button"
                    onClick={onClose}
                    className="px-2.5 py-1 rounded-lg text-[11px] font-bold chip-neutral opacity-80 hover:opacity-100"
                  >
                    تخطي الجولة
                  </button>
                  <button
                    type="button"
                    onClick={() => setStepIdx(activeIdx + 1)}
                    className="px-3 py-1 rounded-lg btn-accent text-[11px] font-bold shadow-sm"
                  >
                    التالي
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  onClick={onClose}
                  className="px-3 py-1 rounded-lg btn-accent text-[11px] font-bold shadow-sm"
                >
                  فهمت، إخفاء
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    </aside>
  );
}
