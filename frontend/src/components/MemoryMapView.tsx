import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  BrainCircuit,
  GitFork,
  Layers,
  Loader2,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Trash2,
  Upload,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import soonyOrbImg from "../../assets/soony-icon.png";
import { apiJson, formatArabicNumber } from "../utils/api";
import { isDarkTheme } from "./Sidebar";
import type { MemoryEdge, MemoryNode, SoonySettings } from "../types";

interface Props {
  settings: SoonySettings | null;
  workspaceTick: number;
  onShowToast: (msg: string) => void;
}

const TIER_COLORS: Record<string, string> = {
  root: "#ff7300",
  core: "#ffb347",
  working: "#ff8c24",
  episodic: "#f59e0b",
  archive: "#94a3b8",
};

const TIER_LABELS: Record<string, string> = {
  all: "الكل",
  core: "أساسية",
  working: "نشطة",
  episodic: "أحداث",
  archive: "أرشيف",
};

function getErrorMsg(err: unknown, fallback: string): string {
  return err instanceof Error && err.message.trim() ? err.message.trim() : fallback;
}

export function MemoryMapView({ settings, workspaceTick, onShowToast }: Props) {
  const [nodes, setNodes] = useState<MemoryNode[]>([]);
  const [edges, setEdges] = useState<MemoryEdge[]>([]);
  const [loading, setLoading] = useState(true);
  const [hasLoadedOnce, setHasLoadedOnce] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [tier, setTier] = useState("all");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<MemoryNode | null>(null);
  const [newContent, setNewContent] = useState("");
  const [newTier, setNewTier] = useState("core");
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [dragging, setDragging] = useState<{ x: number; y: number } | null>(null);

  const [showImport, setShowImport] = useState(false);
  const [importText, setImportText] = useState("");
  const [showWipe, setShowWipe] = useState(false);
  const [wipeConfirm, setWipeConfirm] = useState("");
  const [confirmDeleteNodeId, setConfirmDeleteNodeId] = useState<string | null>(null);
  const [depth3D, setDepth3D] = useState(false);

  const [addingMemory, setAddingMemory] = useState(false);
  const [importing, setImporting] = useState(false);
  const [wiping, setWiping] = useState(false);
  const [updatingTier, setUpdatingTier] = useState(false);
  const [deletingNode, setDeletingNode] = useState(false);

  const isDark = isDarkTheme(settings?.theme);
  const card = "glass-card";
  const inputCls = isDark
    ? "bg-slate-950/70 border-white/15 text-white"
    : "bg-white border-sky-200 text-slate-900";

  const loadGraph = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const data = await apiJson<{ nodes?: MemoryNode[]; edges?: MemoryEdge[] }>(
        `/memories/graph?tier=${encodeURIComponent(tier)}&q=${encodeURIComponent(query)}`
      );
      setNodes(data.nodes || []);
      setEdges(data.edges || []);
      setHasLoadedOnce(true);
    } catch (err) {
      setLoadError(getErrorMsg(err, "تعذر تحميل خريطة الذاكرة حالياً"));
    } finally {
      setLoading(false);
    }
  }, [tier, query]);

  useEffect(() => {
    void loadGraph();
  }, [loadGraph, workspaceTick]);

  const addMemory = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newContent.trim() || addingMemory) return;
    setAddingMemory(true);
    try {
      await apiJson("/memories", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content: newContent.trim(), tier: newTier, category: "manual" }),
      });
      setNewContent("");
      onShowToast("تمت إضافة الذكرى إلى خريطة الذاكرة ✓");
      await loadGraph();
    } catch (err) {
      onShowToast(getErrorMsg(err, "تعذر حفظ الذكرى الآن"));
    } finally {
      setAddingMemory(false);
    }
  };

  const handleImport = async () => {
    if (!importText.trim() || importing) return;
    setImporting(true);
    try {
      const data = await apiJson<{ imported?: number }>("/memories/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: importText }),
      });
      setShowImport(false);
      setImportText("");
      onShowToast(`تم استيراد ${formatArabicNumber(data.imported ?? 0)} ذكريات إلى خريطة الذاكرة ✓`);
      await loadGraph();
    } catch (err) {
      onShowToast(getErrorMsg(err, "تعذر استيراد الذكريات الآن"));
    } finally {
      setImporting(false);
    }
  };

  const handleWipeAll = async () => {
    if (wipeConfirm.trim() !== "DELETE" || wiping) return;
    setWiping(true);
    try {
      await apiJson("/memories", { method: "DELETE" });
      setShowWipe(false);
      setWipeConfirm("");
      setSelected(null);
      setConfirmDeleteNodeId(null);
      onShowToast("تم مسح جميع الذكريات بنجاح");
      await loadGraph();
    } catch (err) {
      onShowToast(getErrorMsg(err, "تعذر مسح الذكريات الآن"));
    } finally {
      setWiping(false);
    }
  };

  const handleTierChange = async (nextTier: string) => {
    if (!selected || updatingTier) return;
    const prevSelected = selected;
    setUpdatingTier(true);
    try {
      await apiJson(`/memories/${selected.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tier: nextTier }),
      });
      setSelected({ ...prevSelected, tier: nextTier as MemoryNode["tier"] });
      onShowToast("تم تحديث مستوى الذكرى ✓");
      await loadGraph();
    } catch (err) {
      setSelected(prevSelected);
      onShowToast(getErrorMsg(err, "تعذر تحديث مستوى الذكرى"));
    } finally {
      setUpdatingTier(false);
    }
  };

  const handleDeleteNode = async () => {
    if (!selected || deletingNode) return;
    setDeletingNode(true);
    try {
      await apiJson(`/memories/${selected.id}`, { method: "DELETE" });
      setSelected(null);
      setConfirmDeleteNodeId(null);
      onShowToast("تم حذف الذكرى ✓");
      await loadGraph();
    } catch (err) {
      onShowToast(getErrorMsg(err, "تعذر حذف الذكرى الآن"));
    } finally {
      setDeletingNode(false);
    }
  };

  const nodeById = Object.fromEntries(nodes.map((n) => [n.id, n]));

  return (
    <div className="h-full flex flex-col overflow-hidden p-4 md:p-5 gap-3.5 view-enter" dir="rtl">
      {/* Header + Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 text-xs">
        <div className="flex items-center gap-2.5">
          <span className="w-9 h-9 rounded-full pill-accent border flex items-center justify-center shrink-0">
            <GitFork className="w-4 h-4 text-accent" aria-hidden="true" />
          </span>
          <div>
            <h2 className="text-xl font-black leading-tight">خريطة الذاكرة</h2>
            <p className="text-[11px] opacity-65">شبكة المعرفة والتفضيلات المحفوظة</p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {["all", "core", "working", "episodic", "archive"].map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => setTier(t)}
              aria-pressed={tier === t}
              className={`px-3 py-1.5 rounded-full font-bold transition-colors ${
                tier === t ? "btn-accent" : "chip-neutral opacity-85 hover:opacity-100"
              }`}
            >
              {TIER_LABELS[t] || t}
            </button>
          ))}

          <div className={`flex items-center gap-1.5 px-3 py-1.5 rounded-full border ${inputCls}`}>
            <Search className="w-3.5 h-3.5 opacity-60 shrink-0" aria-hidden="true" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              aria-label="ابحث في الذاكرة"
              placeholder="ابحث في الذاكرة..."
              className="bg-transparent focus:outline-none w-32"
            />
          </div>
          <button
            type="button"
            onClick={() => setDepth3D((d) => !d)}
            aria-pressed={depth3D}
            aria-label={depth3D ? "التبديل إلى العرض ثنائي الأبعاد" : "التبديل إلى العرض ثلاثي الأبعاد"}
            title={depth3D ? "عرض ثنائي الأبعاد" : "عرض ثلاثي الأبعاد"}
            className={`px-3 py-1.5 rounded-full font-bold inline-flex items-center gap-1 transition-colors ${
              depth3D ? "btn-accent" : "chip-neutral"
            }`}
          >
            <Layers className="w-3.5 h-3.5" aria-hidden="true" />
            {depth3D ? "عمق ثلاثي الأبعاد" : "عرض ذكي ثنائي الأبعاد"}
          </button>
          <button
            type="button"
            onClick={() => void loadGraph()}
            disabled={loading}
            aria-label="تحديث شبكة الذاكرة"
            title="تحديث شبكة الذاكرة"
            className="px-3 py-1.5 rounded-full font-bold chip-neutral inline-flex items-center gap-1 disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
            تحديث
          </button>
          <button
            type="button"
            onClick={() => setShowImport(true)}
            aria-label="استيراد ذكريات"
            className="px-3 py-1.5 rounded-full font-bold border pill-accent inline-flex items-center gap-1 transition-colors hover:brightness-110"
          >
            <Upload className="w-3.5 h-3.5" aria-hidden="true" />
            استيراد
          </button>
          <button
            type="button"
            onClick={() => setShowWipe(true)}
            aria-label="مسح كل الذكريات"
            className={`px-3 py-1.5 rounded-full font-bold inline-flex items-center gap-1 transition-colors ${
              isDark
                ? "bg-rose-500/20 text-rose-300 hover:bg-rose-500/30"
                : "bg-rose-100 text-rose-900 hover:bg-rose-200"
            }`}
          >
            <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
            مسح الكل
          </button>
        </div>
      </div>

      {/* Add quick memory */}
      <form onSubmit={(e) => void addMemory(e)} className="flex gap-2 text-xs">
        <input
          value={newContent}
          onChange={(e) => setNewContent(e.target.value)}
          disabled={addingMemory}
          aria-label="نص الذكرى الجديدة"
          placeholder="أضف معلومة تحب سوني تفتكرها دايماً..."
          className={`flex-1 px-4 py-2 rounded-full border outline-none ${inputCls}`}
        />
        <select
          aria-label="اختيار مستوى الذاكرة"
          value={newTier}
          disabled={addingMemory}
          onChange={(e) => setNewTier(e.target.value)}
          className={`px-3 py-2 rounded-full border ${inputCls}`}
        >
          <option value="core">أساسية (Core)</option>
          <option value="working">نشطة (Working)</option>
          <option value="episodic">أحداث (Episodic)</option>
          <option value="archive">أرشيف (Archive)</option>
        </select>
        <button
          type="submit"
          disabled={addingMemory || !newContent.trim()}
          title={!newContent.trim() ? "اكتب المعلومة أولاً لإضافتها للذاكرة" : "إضافة"}
          className="px-4 py-2 rounded-full btn-accent font-bold inline-flex items-center gap-1 disabled:opacity-50"
        >
          {addingMemory ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
          ) : (
            <Plus className="w-3.5 h-3.5" aria-hidden="true" />
          )}
          {addingMemory ? "جاري الحفظ..." : "إضافة"}
        </button>
      </form>

      {/* Main 2D Graph + Inspector */}
      <div className="flex-1 flex gap-3 overflow-hidden">
        <div
          className={`relative flex-1 rounded-2xl border overflow-hidden cursor-grab active:cursor-grabbing ${card}`}
          onMouseDown={(e) => {
            if ((e.target as HTMLElement).closest("button")) return;
            setDragging({ x: e.clientX - pan.x, y: e.clientY - pan.y });
          }}
          onMouseMove={(e) => {
            if (dragging) setPan({ x: e.clientX - dragging.x, y: e.clientY - dragging.y });
          }}
          onMouseUp={() => setDragging(null)}
          onMouseLeave={() => setDragging(null)}
        >
          <div className="absolute top-3 left-3 z-10 flex gap-1.5">
            <button
              type="button"
              onClick={() => setZoom((z) => Math.min(2.2, z + 0.2))}
              aria-label="تكبير خريطة الذاكرة"
              title="تكبير خريطة الذاكرة"
              className="p-2 rounded-xl chip-neutral backdrop-blur-md transition-colors"
            >
              <ZoomIn className="w-4 h-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => setZoom((z) => Math.max(0.5, z - 0.2))}
              aria-label="تصغير خريطة الذاكرة"
              title="تصغير خريطة الذاكرة"
              className="p-2 rounded-xl chip-neutral backdrop-blur-md transition-colors"
            >
              <ZoomOut className="w-4 h-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => {
                setZoom(1);
                setPan({ x: 0, y: 0 });
              }}
              aria-label="إعادة ضبط عرض الخريطة"
              title="إعادة ضبط العرض"
              className="p-2 rounded-xl chip-neutral backdrop-blur-md transition-colors"
            >
              <RotateCcw className="w-4 h-4" aria-hidden="true" />
            </button>
          </div>

          <div className="absolute top-3 right-3 z-10 flex flex-wrap gap-1.5 text-[10px] pointer-events-none">
            {[
              { id: "أساسية", color: TIER_COLORS.core },
              { id: "نشطة", color: TIER_COLORS.working },
              { id: "أحداث", color: TIER_COLORS.episodic },
              { id: "أرشيف", color: TIER_COLORS.archive },
            ].map((item) => (
              <span
                key={item.id}
                className="px-2 py-0.5 rounded-full glass-subtle inline-flex items-center gap-1 font-bold"
              >
                <span className="w-2 h-2 rounded-full" style={{ backgroundColor: item.color }} />
                {item.id}
              </span>
            ))}
          </div>

          {loading && !hasLoadedOnce ? (
            <div className="w-full h-full flex flex-col items-center justify-center gap-3 p-6 text-xs">
              <Loader2 className="w-7 h-7 text-accent animate-spin" aria-hidden="true" />
              <span className="font-bold opacity-80">جاري تحميل خريطة الذاكرة...</span>
              <div className="w-56 h-2 rounded-full bg-current/10 overflow-hidden">
                <div className="w-1/2 h-full rounded-full bar-accent animate-pulse" />
              </div>
            </div>
          ) : loadError && nodes.length === 0 ? (
            <div className="w-full h-full flex flex-col items-center justify-center gap-3 p-6 text-xs text-center">
              <AlertTriangle className="w-7 h-7 text-rose-400" aria-hidden="true" />
              <div className="font-bold text-rose-300">{loadError}</div>
              <button
                type="button"
                onClick={() => void loadGraph()}
                className="px-4 py-1.5 rounded-full btn-accent font-bold inline-flex items-center gap-1.5"
              >
                <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
                إعادة المحاولة
              </button>
            </div>
          ) : (
            <svg
              className="w-full h-full transition-transform duration-300"
              style={{
                transform: depth3D ? "perspective(760px) rotateX(22deg) scale(1.04)" : undefined,
              }}
              viewBox="-320 -240 640 480"
            >
              <defs>
                <radialGradient id="soonyMemGlow" cx="50%" cy="50%" r="50%">
                  <stop offset="0%" stopColor="#ff7300" stopOpacity="0.24" />
                  <stop offset="65%" stopColor="#ff7300" stopOpacity="0.06" />
                  <stop offset="100%" stopColor="#ff7300" stopOpacity="0" />
                </radialGradient>
              </defs>
              <g transform={`translate(${pan.x}, ${pan.y}) scale(${zoom})`}>
                <circle cx={0} cy={0} r={215} fill="url(#soonyMemGlow)" />
                {[
                  { r: 78, label: "الأساسية · تفضيلات", opacity: 0.34 },
                  { r: 132, label: "النشطة · حالياً", opacity: 0.25 },
                  { r: 188, label: "الأحداث · سجل", opacity: 0.18 },
                ].map((ring) => (
                  <g key={ring.r}>
                    <circle
                      cx={0}
                      cy={0}
                      r={ring.r}
                      fill="none"
                      stroke="rgba(255,140,40,0.45)"
                      strokeOpacity={ring.opacity}
                      strokeWidth={1}
                      strokeDasharray="4 4"
                    />
                    <text
                      x={0}
                      y={-ring.r + 12}
                      textAnchor="middle"
                      fill="currentColor"
                      fillOpacity={0.5}
                      fontSize="8"
                    >
                      {ring.label}
                    </text>
                  </g>
                ))}

                {edges.map((e, i) => {
                  const s = nodeById[e.source];
                  const t = nodeById[e.target];
                  if (!s || !t) return null;
                  return (
                    <line
                      key={`${e.source}-${e.target}-${i}`}
                      x1={s.x}
                      y1={s.y}
                      x2={t.x}
                      y2={t.y}
                      stroke={e.kind === "category" ? "rgba(255,145,45,0.48)" : "rgba(255,180,100,0.28)"}
                      strokeWidth={e.kind === "category" ? 1.5 : 1}
                      strokeDasharray={e.kind === "category" ? "4 3" : undefined}
                    />
                  );
                })}

                {nodes.map((n) => {
                  const color = TIER_COLORS[n.tier] || "#ff7a18";
                  const isRoot = n.tier === "root";
                  const isSel = selected?.id === n.id;
                  return (
                    <g
                      key={n.id}
                      transform={`translate(${n.x}, ${n.y})`}
                      onClick={(ev) => {
                        ev.stopPropagation();
                        if (!isRoot) {
                          setSelected(n);
                          setConfirmDeleteNodeId(null);
                        }
                      }}
                      className="cursor-pointer"
                    >
                      {isRoot && <circle r={34} fill="rgba(255,115,0,0.18)" />}
                      {isRoot ? (
                        <image href={soonyOrbImg} x={-22} y={-22} width={44} height={44} />
                      ) : (
                        <circle
                          r={isSel ? 15 : 10}
                          fill={color}
                          fillOpacity={0.85}
                          stroke={isSel ? "#ffffff" : "rgba(255,220,175,0.6)"}
                          strokeWidth={isSel ? 2.5 : 1.2}
                        />
                      )}
                      <text
                        y={isRoot ? 34 : 24}
                        textAnchor="middle"
                        fill="currentColor"
                        fontSize={isRoot ? "11" : "9"}
                        fontWeight={isRoot ? "bold" : "normal"}
                      >
                        {n.label}
                      </text>
                    </g>
                  );
                })}
              </g>
            </svg>
          )}

          {!loading && !loadError && nodes.length <= 1 && (
            <div className="pointer-events-none absolute bottom-4 left-1/2 -translate-x-1/2 px-4 py-2 rounded-full glass-subtle text-[11px] font-semibold opacity-85 whitespace-nowrap">
              الشبكة جاهزة — أضف معلومة أعلاه أو اضغط «استيراد» لبناء خريطة ذاكرتك
            </div>
          )}
        </div>

        {/* Node Inspector */}
        {selected && (
          <div className={`w-72 shrink-0 p-4 rounded-2xl border flex flex-col justify-between text-xs ${card}`}>
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-2 font-bold text-sm">
                <div className="flex items-center gap-2">
                  <BrainCircuit className="w-4 h-4 text-violet-400" aria-hidden="true" />
                  تفاصيل الذاكرة
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setSelected(null);
                    setConfirmDeleteNodeId(null);
                  }}
                  aria-label="إغلاق تفاصيل الذاكرة"
                  className="p-1 rounded-lg hover:bg-current/10 opacity-75 hover:opacity-100"
                >
                  <X className="w-3.5 h-3.5" aria-hidden="true" />
                </button>
              </div>
              <div className="p-3 rounded-xl bg-current/5 leading-relaxed">{selected.content}</div>
              <div>
                <label className="block opacity-70 mb-1">المستوى</label>
                <select
                  aria-label="تغيير مستوى الذاكرة"
                  value={selected.tier}
                  disabled={updatingTier}
                  onChange={(e) => void handleTierChange(e.target.value)}
                  className={`w-full px-2.5 py-1.5 rounded-xl border ${inputCls}`}
                >
                  <option value="core">أساسية (Core)</option>
                  <option value="working">نشطة (Working)</option>
                  <option value="episodic">أحداث (Episodic)</option>
                  <option value="archive">أرشيف (Archive)</option>
                </select>
              </div>
              <div className="opacity-70">التصنيف: {selected.category}</div>
            </div>

            {confirmDeleteNodeId === selected.id ? (
              <div className="p-3 rounded-xl border border-rose-500/35 bg-rose-500/10 space-y-2">
                <div className="font-bold text-rose-300">تأكيد حذف هذه الذكرى نهائياً؟</div>
                <div className="flex gap-2">
                  <button
                    type="button"
                    disabled={deletingNode}
                    onClick={() => setConfirmDeleteNodeId(null)}
                    className="flex-1 py-1.5 rounded-xl chip-neutral font-bold"
                  >
                    إلغاء
                  </button>
                  <button
                    type="button"
                    disabled={deletingNode}
                    onClick={() => void handleDeleteNode()}
                    className="flex-1 py-1.5 rounded-xl bg-rose-600 hover:bg-rose-700 text-white font-bold disabled:opacity-50"
                  >
                    {deletingNode ? "جاري الحذف..." : "تأكيد الحذف"}
                  </button>
                </div>
              </div>
            ) : (
              <button
                type="button"
                disabled={deletingNode}
                onClick={() => setConfirmDeleteNodeId(selected.id)}
                className="w-full py-2 rounded-xl bg-rose-500/20 text-rose-400 font-bold hover:bg-rose-500/30 disabled:opacity-50"
              >
                حذف هذه الذكرى
              </button>
            )}
          </div>
        )}
      </div>

      {/* Import Modal */}
      {showImport && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="استيراد ذكريات"
          className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4"
        >
          <div className="w-full max-w-md rounded-[22px] surface-modal border-accent p-5 space-y-3 text-xs view-enter">
            <div className="text-sm font-bold">استيراد ذكريات أو تعليمات من مساعد سابق</div>
            <textarea
              rows={6}
              value={importText}
              disabled={importing}
              onChange={(e) => setImportText(e.target.value)}
              placeholder="الصق النقاط أو التفضيلات هنا (كل سطر هيتحول لعقدة ذاكرة)..."
              className={`w-full p-3 rounded-xl border outline-none ${inputCls}`}
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={importing}
                onClick={() => setShowImport(false)}
                className="px-3.5 py-1.5 rounded-xl chip-neutral font-bold"
              >
                إلغاء
              </button>
              <button
                type="button"
                disabled={importing || !importText.trim()}
                onClick={() => void handleImport()}
                className="px-4 py-1.5 rounded-xl btn-accent font-bold disabled:opacity-50"
              >
                {importing ? "جاري الاستيراد..." : "استيراد الآن"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Wipe Confirm Modal */}
      {showWipe && (
        <div
          role="alertdialog"
          aria-modal="true"
          aria-label="تأكيد مسح جميع الذكريات"
          className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-sm flex items-center justify-center p-4"
        >
          <div className="w-full max-w-sm rounded-[22px] surface-modal border-rose-500/40 p-5 space-y-3 text-xs view-enter">
            <div className="text-sm font-bold text-rose-400">مسح جميع الذكريات؟</div>
            <p className="opacity-80">اكتب DELETE للتأكيد قبل مسح كل شبكة الذاكرة نهائياً:</p>
            <input
              value={wipeConfirm}
              disabled={wiping}
              onChange={(e) => setWipeConfirm(e.target.value)}
              placeholder="DELETE"
              className={`w-full px-3 py-2 rounded-xl border outline-none ${inputCls}`}
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={wiping}
                onClick={() => setShowWipe(false)}
                className="px-3.5 py-1.5 rounded-xl chip-neutral font-bold"
              >
                إلغاء
              </button>
              <button
                type="button"
                onClick={() => void handleWipeAll()}
                disabled={wiping || wipeConfirm.trim() !== "DELETE"}
                className="px-4 py-1.5 rounded-xl bg-rose-500 hover:bg-rose-600 text-white font-bold disabled:opacity-40"
              >
                {wiping ? "جاري المسح..." : "تأكيد المسح"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default MemoryMapView;
