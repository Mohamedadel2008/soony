import { useEffect, useState } from "react";
import { Copy, Send, Volume2, X, ZoomIn, ZoomOut } from "lucide-react";
import { apiFetch, copyTextToClipboard } from "../utils/api";

export function CropOverlay() {
  const [start, setStart] = useState<{ x: number; y: number } | null>(null);
  const [box, setBox] = useState<{ left: number; top: number; width: number; height: number } | null>(null);
  const [selecting, setSelecting] = useState(false);
  const [prompt, setPrompt] = useState("اشرح هذه المنطقة من الشاشة باختصار");
  const [zoom, setZoom] = useState<number>(1.5);
  const [speakReply, setSpeakReply] = useState<boolean>(false);
  const [answer, setAnswer] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") window.soonyDesktop?.hideCrop();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const adjustBoxScale = (delta: number) => {
    setBox((cur) => {
      if (!cur) return cur;
      const step = Math.round(delta * 20);
      const nextW = Math.max(40, cur.width + step * 2);
      const nextH = Math.max(40, cur.height + step * 2);
      return {
        left: Math.max(0, cur.left - step),
        top: Math.max(0, cur.top - step),
        width: nextW,
        height: nextH,
      };
    });
  };

  const askRegion = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!box || loading) return;
    setLoading(true);
    try {
      const res = await apiFetch("/vision/ask-region", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          left: Math.round(window.screenX + box.left),
          top: Math.round(window.screenY + box.top),
          width: Math.round(box.width),
          height: Math.round(box.height),
          zoom,
          speak_reply: speakReply,
          prompt,
        }),
      });
      if (res.ok) {
        const data = await res.json();
        setAnswer(data.answer || "لم يرد وصف للمنطقة المحددة.");
      } else {
        setAnswer(`تعذر تحليل المنطقة المحددة (رمز ${res.status})`);
      }
    } catch {
      setAnswer("تعذر الاتصال بخادم التحليل حالياً");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div
      className="fixed inset-0 bg-slate-950/35 cursor-crosshair select-none"
      onWheel={(e) => {
        if (!box || selecting) return;
        if (e.ctrlKey) {
          setZoom((z) => (e.deltaY < 0 ? Math.min(2.5, +(z + 0.25).toFixed(2)) : Math.max(1.0, +(z - 0.25).toFixed(2))));
        } else {
          adjustBoxScale(e.deltaY < 0 ? 1 : -1);
        }
      }}
      onMouseDown={(e) => {
        if ((e.target as HTMLElement).closest(".crop-panel")) return;
        setStart({ x: e.clientX, y: e.clientY });
        setBox({ left: e.clientX, top: e.clientY, width: 10, height: 10 });
        setSelecting(true);
        setAnswer("");
      }}
      onMouseMove={(e) => {
        if (!selecting || !start) return;
        const left = Math.min(start.x, e.clientX);
        const top = Math.min(start.y, e.clientY);
        const width = Math.abs(e.clientX - start.x);
        const height = Math.abs(e.clientY - start.y);
        setBox({ left, top, width, height });
      }}
      onMouseUp={() => setSelecting(false)}
    >
      <div className="crop-panel fixed top-4 left-1/2 -translate-x-1/2 px-4 py-2 rounded-full bg-slate-900/95 border border-cyan-400/50 text-white text-xs font-bold flex items-center gap-3 shadow-xl cursor-default">
        <span>اسحب لتحديد منطقة · العجلة لتوسيع/تقليص التحديد · Esc للإغلاق</span>
        <button
          type="button"
          onClick={() => window.soonyDesktop?.hideCrop()}
          aria-label="إغلاق أداة قص الشاشة"
          className="hover:text-rose-400 p-0.5 rounded"
        >
          <X className="w-4 h-4" aria-hidden="true" />
        </button>
      </div>

      {box && (
        <div
          className="fixed border-2 border-violet-400 bg-violet-500/15 shadow-[0_0_24px_rgba(139,92,246,0.65)] pointer-events-none rounded-lg"
          style={{ left: box.left, top: box.top, width: box.width, height: box.height }}
        />
      )}

      {box && !selecting && box.width > 30 && (
        <div
          className="crop-panel fixed z-20 w-[430px] rounded-2xl bg-slate-900/95 border border-sky-400/50 p-3 text-white shadow-2xl cursor-default space-y-2.5"
          style={{
            left: Math.min(window.innerWidth - 445, Math.max(12, box.left)),
            top: Math.min(window.innerHeight - 230, box.top + box.height + 10),
          }}
        >
          <div className="flex flex-wrap items-center justify-between gap-1.5 text-[11px]">
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => adjustBoxScale(1)}
                title="توسيع مربع التحديد"
                className="px-2 py-1 rounded-lg bg-white/10 hover:bg-white/20 inline-flex items-center gap-1"
              >
                <ZoomIn className="w-3.5 h-3.5" aria-hidden="true" /> توسيع
              </button>
              <button
                type="button"
                onClick={() => adjustBoxScale(-1)}
                title="تصغير مربع التحديد"
                className="px-2 py-1 rounded-lg bg-white/10 hover:bg-white/20 inline-flex items-center gap-1"
              >
                <ZoomOut className="w-3.5 h-3.5" aria-hidden="true" /> تصغير
              </button>
            </div>

            <div className="flex items-center gap-1">
              {[1, 1.5, 2].map((z) => (
                <button
                  key={z}
                  type="button"
                  onClick={() => setZoom(z)}
                  className={`px-2 py-0.5 rounded-md font-mono font-bold ${
                    zoom === z ? "btn-accent" : "bg-white/10 hover:bg-white/20"
                  }`}
                >
                  {z}x
                </button>
              ))}
              <button
                type="button"
                onClick={() => setSpeakReply((v) => !v)}
                aria-pressed={speakReply}
                className={`px-2 py-0.5 rounded-md font-bold inline-flex items-center gap-1 ${
                  speakReply ? "bg-emerald-500 text-slate-950" : "bg-white/10 hover:bg-white/20"
                }`}
              >
                <Volume2 className="w-3 h-3" aria-hidden="true" /> صوت
              </button>
            </div>
          </div>

          <form onSubmit={askRegion} className="flex gap-1.5 text-xs">
            <input
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              className="flex-1 px-3 py-1.5 rounded-xl bg-slate-800 border border-white/15 focus:outline-none"
            />
            <button
              type="submit"
              disabled={loading}
              className="px-3 py-1.5 rounded-xl btn-accent font-bold inline-flex items-center gap-1"
            >
              <Send className="w-3.5 h-3.5" />
              {loading ? "..." : "اسأل"}
            </button>
          </form>
          {answer && (
            <div className="text-xs text-sky-100 bg-white/5 rounded-xl p-2.5 flex items-start justify-between gap-2">
              <div className="max-h-32 overflow-y-auto leading-relaxed flex-1">{answer}</div>
              <div className="flex items-center gap-1 shrink-0">
                <button
                  type="button"
                  onClick={() => void copyTextToClipboard(answer)}
                  aria-label="نسخ الإجابة"
                  className="p-1.5 rounded-lg bg-white/10 hover:bg-white/20 text-sky-200"
                >
                  <Copy className="w-3.5 h-3.5" aria-hidden="true" />
                </button>
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      await apiFetch("/voice/speak", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ text: answer }),
                      });
                    } catch {
                      // ignore speak failure in overlay
                    }
                  }}
                  aria-label="قراءة الإجابة بالصوت"
                  className="p-1.5 rounded-lg bg-white/10 hover:bg-sky-500/30 text-sky-200"
                >
                  <Volume2 className="w-3.5 h-3.5" aria-hidden="true" />
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
