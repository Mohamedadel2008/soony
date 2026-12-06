from __future__ import annotations

import ast
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

from agent.safety import (
    DESTRUCTIVE_ACTIONS,
    DESTRUCTIVE_SKILLS,
    SENSITIVE_PATH_TOKENS,
    is_path_allowed,
)
from config import SoonySettings
from powershell import run_powershell_capture
from storage.db import SoonyDB


TIER_ANCHORS = {
    "core": (0.0, -140.0),
    "working": (165.0, 20.0),
    "episodic": (-165.0, 20.0),
    "archive": (0.0, 175.0),
}

_AR_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670]")


def _norm_txt(text: str) -> str:
    clean = _AR_DIACRITICS_RE.sub("", (text or "").strip().lower())
    return (
        clean.replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ة", "ه")
        .replace("ى", "ي")
    )


def build_memory_graph(memories: list[dict[str, Any]]) -> dict[str, Any]:
    """Computes clean 2D node & edge layout for the interactive Memory Map without extra graph dependencies."""
    nodes: list[dict[str, Any]] = [
        {
            "id": "root-soony",
            "label": "Soony Core",
            "content": "ذاكرة سوني المركزية",
            "tier": "root",
            "category": "system",
            "x": 0.0,
            "y": 0.0,
        }
    ]
    edges: list[dict[str, str]] = []

    tier_buckets: dict[str, list[dict[str, Any]]] = {
        "core": [],
        "working": [],
        "episodic": [],
        "archive": [],
    }
    for m in memories:
        t = m.get("tier", "core")
        tier_buckets.setdefault(t, []).append(m)

    for tier, items in tier_buckets.items():
        ax, ay = TIER_ANCHORS.get(tier, (0.0, 0.0))
        n = max(1, len(items))
        for idx, m in enumerate(items):
            angle = (2.0 * math.pi * idx) / n
            radius = 58.0 + (idx % 3) * 28.0
            nx = round(ax + math.cos(angle) * radius, 1)
            ny = round(ay + math.sin(angle) * radius, 1)
            nodes.append(
                {
                    "id": m["id"],
                    "label": m["content"][:34] + ("..." if len(m["content"]) > 34 else ""),
                    "content": m["content"],
                    "tier": tier,
                    "category": m.get("category", "general"),
                    "app_context": m.get("app_context", ""),
                    "created_at": m.get("created_at", ""),
                    "x": nx,
                    "y": ny,
                }
            )
            edges.append({"source": "root-soony", "target": m["id"], "kind": "tier"})

    # Link nodes sharing same non-general category
    by_cat: dict[str, list[str]] = {}
    for m in memories:
        cat = (m.get("category") or "").strip().lower()
        if cat and cat != "general":
            by_cat.setdefault(cat, []).append(m["id"])
    for cat, ids in by_cat.items():
        for i in range(len(ids) - 1):
            edges.append({"source": ids[i], "target": ids[i + 1], "kind": "category"})

    return {"nodes": nodes, "edges": edges}


def import_lore_text(raw_text: str, db: SoonyDB) -> list[dict[str, Any]]:
    """Parses exported notes/lore/system instructions into structured memory nodes."""
    created: list[dict[str, Any]] = []
    for raw_line in raw_text.splitlines():
        line = raw_line.strip().lstrip("-*•0123456789.) ").strip()
        if len(line) < 4:
            continue
        low = line.lower()
        tier = "core"
        cat = "preference"
        if any(k in low for k in ("project", "مشروع", "working", "حالياً", "شغال على")):
            tier = "working"
            cat = "project"
        elif any(k in low for k in ("prefer", "أفضل", "بحب", "name", "اسمي", "timezone")):
            tier = "core"
            cat = "preference"
        elif any(k in low for k in ("vs code", "cursor", "word", "excel", "chrome", "python")):
            cat = "tools"
        created.append(db.add_memory(content=line, tier=tier, category=cat))
    return created


MEMORY_TRIGGERS = (
    r"(?:افتكري|احفظي|تذكري|خليكي فاكرة)\s+(?:إني|اني|إن|ان)?\s*(.+)",
    r"(?:remember that|remember i|don't forget that)\s+(.+)",
)


def extract_explicit_memory_from_prompt(prompt: str) -> str | None:
    for pat in MEMORY_TRIGGERS:
        m = re.search(pat, prompt.strip(), flags=re.IGNORECASE)
        if m:
            fact = m.group(1).strip(" .!؟")
            if len(fact) >= 4:
                return fact
    return None


def extract_and_save_preferences(prompt: str, db: SoonyDB) -> list[dict[str, Any]]:
    """Extracts structured user preferences & workflow habits from natural prompts."""
    raw = (prompt or "").strip()
    if not raw or db is None:
        return []
    saved: list[dict[str, Any]] = []
    low = _norm_txt(raw)

    # Word font preference ("فونت 12" / "font size 14")
    m_font = re.search(r"(?:فونت|الخط|font(?:\s+size)?)\s*(?:مقاس|حجم)?\s*(\d{1,2})", low)
    if m_font and any(k in low for k in ("وورد", "word", "دايما", "عادة", "prefer", "always", "مستند", "فونت")):
        sz = int(m_font.group(1))
        if 8 <= sz <= 48:
            saved.append(
                db.upsert_user_preference(
                    "word.default_font_size",
                    str(sz),
                    category="office",
                    source="observed",
                    confidence=0.85,
                )
            )

    # Preferred research output format when user specifies explicit habit ("دايما اعمل البحث word/pdf")
    if any(k in low for k in ("دايما", "يفضل", "بحب", "prefer", "always", "default")):
        if any(k in low for k in ("وورد", "word", "docx")):
            saved.append(db.upsert_user_preference("research.default_format", "docx", category="research", source="explicit", confidence=0.9))
        elif "pdf" in low or "بي دي اف" in low:
            saved.append(db.upsert_user_preference("research.default_format", "pdf", category="research", source="explicit", confidence=0.9))
        elif any(k in low for k in ("باوربوينت", "بوربوينت", "powerpoint", "pptx")):
            saved.append(db.upsert_user_preference("research.default_format", "pptx", category="research", source="explicit", confidence=0.9))

    # Preferred code editor / workspace
    if any(k in low for k in ("بستخدم", "شغال ب", "i use", "prefer")) and any(k in low for k in ("vscode", "vs code", "cursor", "antigravity")):
        ed = "Cursor" if "cursor" in low else "VS Code"
        saved.append(db.upsert_user_preference("coding.preferred_editor", ed, category="coding", source="explicit", confidence=0.9))

    return [s for s in saved if s]


def _infer_app_context(goal: str, steps: list[Any] | None = None) -> str:
    low = _norm_txt(goal)
    for app_key, hints in (
        ("word", ("وورد", "word", "docx", "مستند")),
        ("excel", ("اكسيل", "اكسل", "excel", "xlsx")),
        ("powerpoint", ("باوربوينت", "بوربوينت", "powerpoint", "pptx", "سلايد")),
        ("photoshop", ("فوتوشوب", "photoshop", "psd")),
        ("paint", ("الرسام", "mspaint", "paint")),
        ("chrome", ("كروم", "chrome", "جوجل", "google", "http")),
        ("code", ("كود", "برمجه", "بايثون", "pytest", "python", "code", "git", "repo", "refactor")),
        ("windows", ("ويندوز", "windows", "باورشيل", "powershell", "شبكه", "صوت", "واي فاي")),
    ):
        if any(h in low for h in hints):
            return app_key
    if steps:
        txt = json.dumps(steps, ensure_ascii=False).lower()
        for app_key in ("word", "excel", "powerpoint", "photoshop", "chrome", "code", "powershell"):
            if app_key in txt:
                return app_key
    return "general"


def _extract_knowledge_triples(text: str, *, app_context: str = "", artifact_path: str = "") -> tuple[list[tuple[str, str, str]], list[tuple[str, str, str, str, str]]]:
    """Deterministic local knowledge entity + relation extractor (zero LLM calls)."""
    low = _norm_txt(text)
    entities: list[tuple[str, str, str]] = []  # (name, type, summary)
    relations: list[tuple[str, str, str, str, str]] = []  # (src, src_t, rel, tgt, tgt_t)

    app_map = (
        ("photoshop", "Adobe Photoshop 2025"),
        ("illustrator", "Adobe Illustrator 2025"),
        ("indesign", "Adobe InDesign 2025"),
        ("premiere", "Adobe Premiere Pro 2025"),
        ("cursor", "Cursor"),
        ("vscode", "Visual Studio Code"),
        ("antigravity", "Antigravity"),
        ("word", "Microsoft Word"),
        ("excel", "Microsoft Excel"),
        ("powerpoint", "Microsoft PowerPoint"),
        ("visio", "Microsoft Visio"),
        ("chrome", "Google Chrome"),
        ("obs", "OBS Studio"),
        ("capcut", "CapCut"),
        ("winrar", "WinRAR"),
    )
    if app_context and app_context not in {"general", "windows", "pc"}:
        entities.append((app_context, "app", f"تطبيق مستخدم على الجهاز ({app_context})"))
        relations.append(("User", "person", "uses", app_context, "app"))
    for key, label in app_map:
        if key in low or (key == "photoshop" and "فوتوشوب" in low) or (key == "excel" and ("اكسيل" in low or "اكسل" in low)) or (key == "word" and ("وورد" in low)):
            entities.append((label, "app", f"تطبيق مفضل/مستخدم: {label}"))
            relations.append(("User", "person", "uses", label, "app"))

    # Windows paths & projects mentioned in request
    for m in re.finditer(r"([A-Za-z]:\\[^\s\"'<>|]+)", text or ""):
        raw_p = m.group(1).rstrip(".,;:)")
        if len(raw_p) >= 4:
            p_name = Path(raw_p).name or raw_p
            entities.append((p_name, "project" if "." not in p_name else "file", f"مسار مرتبط: {raw_p}"))
            relations.append(("User", "person", "works_on", p_name, "project" if "." not in p_name else "file"))

    if artifact_path:
        ap_name = Path(artifact_path).name
        entities.append((ap_name, "file", f"ملف مُنشأ: {artifact_path}"))
        relations.append(("User", "person", "created", ap_name, "file"))

    for loc_ar, loc_label in (
        ("اسكندرية", "Alexandria, Egypt"),
        ("الاسكندرية", "Alexandria, Egypt"),
        ("الإسكندرية", "Alexandria, Egypt"),
        ("القاهره", "Cairo, Egypt"),
        ("القاهرة", "Cairo, Egypt"),
        ("الجيزه", "Giza, Egypt"),
        ("مصر", "Egypt"),
    ):
        if _norm_txt(loc_ar) in low:
            entities.append((loc_label, "location", f"موقع جغرافي مهتم به المستخدم: {loc_label}"))
            relations.append(("User", "person", "interested_in_location", loc_label, "location"))
            break

    return entities, relations


def record_knowledge_from_execution(
    db: SoonyDB,
    goal: str,
    *,
    app_context: str = "",
    artifact_path: str = "",
    succeeded: bool = True,
) -> dict[str, int]:
    """Saves personal knowledge entities & relations into SQLite Knowledge Graph."""
    if db is None or not hasattr(db, "upsert_knowledge_entity") or not (goal or "").strip():
        return {"entities": 0, "relations": 0}
    entities, relations = _extract_knowledge_triples(goal, app_context=app_context, artifact_path=artifact_path)
    e_cnt = 0
    r_cnt = 0
    try:
        if entities or relations:
            db.upsert_knowledge_entity("User", entity_type="person", summary="المستخدم الرئيسي للجهاز")
        for ename, etype, summ in entities[:6]:
            if db.upsert_knowledge_entity(ename, entity_type=etype, summary=summ, confidence=0.9 if succeeded else 0.7):
                e_cnt += 1
        for src, src_t, rel, tgt, tgt_t in relations[:6]:
            if db.add_knowledge_relation(src, rel, tgt, source_type=src_t, target_type=tgt_t, weight=1.0 if succeeded else 0.5):
                r_cnt += 1
    except Exception:
        pass
    return {"entities": e_cnt, "relations": r_cnt}


def learn_from_execution(
    db: SoonyDB,
    *,
    goal: str,
    succeeded: bool,
    outcome_summary: str = "",
    app_context: str = "",
    action_kind: str = "",
    steps: list[Any] | None = None,
    error: str = "",
    workaround: str = "",
) -> dict[str, Any]:
    """
    Records an episodic execution reflection and distills a concrete lesson or workaround
    so Soony gets smarter over repeated commands on the user's PC.
    """
    if db is None or not (goal or "").strip():
        return {}
    ctx = (app_context or "").strip().lower() or _infer_app_context(goal, steps)
    kind = (action_kind or "").strip().lower() or ("coding" if ctx == "code" else "execution")
    lesson = (workaround or "").strip()
    if not lesson:
        if succeeded:
            step_names = []
            for st in (steps or [])[:5]:
                if isinstance(st, dict):
                    step_names.append(str(st.get("action") or st.get("skill_id") or ""))
                else:
                    step_names.append(str(st).split("->")[0].strip())
            chain = " -> ".join(s for s in step_names if s)
            lesson = (
                f"نجح التنفيذ عبر ({chain})"
                if chain
                else f"تم التنفيذ بنجاح على {ctx}: {(outcome_summary or goal)[:140]}"
            )
        else:
            err_clean = (error or outcome_summary or "فشل التنفيذ").strip()[:220]
            if "غير موجود" in err_clean or "not_found" in err_clean.lower() or "ملقيتش" in err_clean:
                lesson = f"تجنب التكرار على {ctx}: العنصر أو التطبيق غير موجود ({err_clean}) — اقترح بديل أو تثبيت winget."
            elif "تعذر العثور على العنصر" in err_clean or "control" in err_clean.lower():
                lesson = f"واجهة {ctx} لم تطابق الاسم المتوقع — استخدم UIA keywords بديلة أو اختصارات الكيبورد/COM."
            else:
                lesson = f"فشل على {ctx}: {err_clean} — تحقق من المسارات/الصلاحيات أو غيّر الأداة."

    refl = db.record_execution_reflection(
        goal=goal,
        app_context=ctx,
        action_kind=kind,
        succeeded=succeeded,
        outcome_summary=outcome_summary or error,
        lesson=lesson,
        steps=steps or [],
        confidence=0.92 if succeeded else 0.88,
    )
    extract_and_save_preferences(goal, db)
    record_knowledge_from_execution(db, goal, app_context=ctx, succeeded=succeeded)
    return refl


def build_learning_context_for_prompt(
    db: SoonyDB | None,
    user_prompt: str = "",
    *,
    app_context: str = "",
    max_chars: int = 850,
) -> str:
    """
    Builds a compact, token-efficient summary of active user preferences, relevant episodic
    reflections/workarounds, and registered dynamic learned skills (<2ms local SQLite read).
    """
    if db is None:
        return ""
    sections: list[str] = []
    try:
        prefs = db.list_user_preferences(limit=5)
        if prefs:
            pref_lines = [f"- {p['pref_key']} = {p['pref_value']}" for p in prefs[:4]]
            sections.append("تفضيلات المستخدم المتعلمة:\n" + "\n".join(pref_lines))
    except Exception:
        pass

    try:
        ctx = app_context or (_infer_app_context(user_prompt) if user_prompt else "")
        refls = db.search_relevant_reflections(user_prompt or "", app_context=ctx if ctx != "general" else "", limit=3)
        if not refls and not user_prompt:
            refls = db.list_execution_reflections(limit=3)
        if refls:
            r_lines = []
            for r in refls[:3]:
                tag = "✓" if r.get("succeeded") else "⚠"
                r_lines.append(f"- [{tag} {r.get('app_context') or 'pc'}] {str(r.get('lesson') or r.get('outcome_summary') or '')[:140]}")
            sections.append("دروس وخبرات تنفيذ سابقة:\n" + "\n".join(r_lines))
    except Exception:
        pass

    try:
        learned = db.list_learned_skills(limit=6)
        if learned:
            l_lines = [
                f"- {sk['skill_id']} ({sk['name']}): {', '.join((sk.get('trigger_patterns') or [])[:3]) or sk.get('description', '')[:60]}"
                for sk in learned[:5]
            ]
            sections.append("مهارات ذاتية مكتسبة متاحة:\n" + "\n".join(l_lines))
    except Exception:
        pass

    try:
        if hasattr(db, "query_knowledge_graph"):
            kg = db.query_knowledge_graph(user_prompt or "", limit=4)
            rels = kg.get("relations") or []
            if rels:
                k_lines = [
                    f"- {r.get('source_name')} --[{r.get('relation')}]--> {r.get('target_name')}"
                    for r in rels[:4]
                ]
                sections.append("علاقات معرفية شخصية:\n" + "\n".join(k_lines))
    except Exception:
        pass

    out = "\n".join(sections).strip()
    if len(out) > max_chars:
        out = out[: max_chars - 3].rstrip() + "..."
    return out


# ---------------- Dynamic Self-Created Skills / Playbooks ----------------

_BLOCKED_PY_IMPORTS = {
    "ctypes",
    "subprocess",
    "winreg",
    "pty",
    "importlib",
    "socket",
    "multiprocessing",
}
_BLOCKED_PY_CALLS = {
    "eval",
    "exec",
    "compile",
    "__import__",
    "breakpoint",
}
_DANGEROUS_PS_PATTERNS = (
    r"\bformat-volume\b",
    r"\bformat\s+[a-z]:",
    r"\bdel\s+[a-z]:\\",
    r"\brm\s+-rf\b",
    r"\bremove-item\s+[^\n]*-recurse[^\n]*[a-z]:\\",
    r"\breg\s+delete\s+hklm",
    r"\bbcdedit\b",
    r"\bdiskpart\b",
    r"\bcipher\s+/w",
    r"\bshutdown\s+/[sr]",
)


def _slugify_skill_id(name_or_id: str) -> str:
    raw = (name_or_id or "").strip().lower()
    if raw.startswith("learned."):
        body = raw[len("learned.") :]
    else:
        body = raw
    slug = re.sub(r"[^a-z0-9_]+", "_", body).strip("_")
    if not slug:
        # Stable short hash fallback for non-ASCII Arabic titles
        import hashlib

        h = hashlib.sha1((name_or_id or "skill").encode("utf-8")).hexdigest()[:8]
        slug = f"skill_{h}"
    return f"learned.{slug[:64]}"


def _validate_python_ast(code: str) -> tuple[bool, str]:
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return False, f"خطأ في صيغة كود Python: {exc.msg} (line {exc.lineno})"

    low_code = code.lower()
    if any(tok in low_code for tok in SENSITIVE_PATH_TOKENS):
        return False, "الكود يشير لمسار أو كلمة حساسة محظورة أمنياً."

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0].lower()
                if root_mod in _BLOCKED_PY_IMPORTS:
                    return False, f"استيراد المكتبة «{root_mod}» محظور داخل المهارات المكتسبة للأمان."
        elif isinstance(node, ast.ImportFrom):
            root_mod = (node.module or "").split(".")[0].lower()
            if root_mod in _BLOCKED_PY_IMPORTS:
                return False, f"استيراد من «{root_mod}» محظور داخل المهارات المكتسبة للأمان."
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _BLOCKED_PY_CALLS:
                return False, f"الدالة «{node.func.id}» محظورة للأمان."
            if isinstance(node.func, ast.Attribute):
                attr = node.func.attr.lower()
                val_name = node.func.value.id.lower() if isinstance(node.func.value, ast.Name) else ""
                if (val_name == "os" and attr in {"system", "popen", "remove", "unlink", "rmdir"}) or (
                    val_name == "shutil" and attr in {"rmtree"}
                ):
                    return False, f"العملية «{val_name}.{attr}» محظورة داخل المهارات المكتسبة للأمان."
    return True, "ok"


def _validate_learned_skill_safety(kind: str, definition: dict[str, Any]) -> tuple[bool, str, str]:
    """
    Validates a self-created skill definition against safety rules.
    Returns (is_valid, safety_level, reason).
    """
    k = (kind or "workflow").strip().lower()
    raw_dump = json.dumps(definition, ensure_ascii=False).lower()
    if any(tok in raw_dump for tok in SENSITIVE_PATH_TOKENS):
        return False, "restricted", "تعريف المهارة يتضمن مسارات أو عناصر حساسة محظورة."

    if k in {"workflow", "json_steps"}:
        steps = definition.get("steps")
        if not isinstance(steps, list) or not steps:
            return False, "restricted", "سلسلة المهارة لازم تحتوي على خطوة واحدة على الأقل (steps)."
        needs_confirm = False
        for idx, st in enumerate(steps, start=1):
            if not isinstance(st, dict):
                return False, "restricted", f"الخطوة رقم {idx} ليست كائن JSON صالح."
            sid = str(st.get("skill_id") or "").strip()
            act = str(st.get("action") or "").strip().lower()
            if not sid and not act:
                return False, "restricted", f"الخطوة رقم {idx} يجب أن تحدد skill_id أو action."
            if sid in DESTRUCTIVE_SKILLS or act in DESTRUCTIVE_ACTIONS:
                needs_confirm = True
            if sid == "system.shutdown":
                return False, "restricted", "لا يُسمح بتسجيل إغلاق الجهاز التلقائي داخل مهارة مكتسبة."
        return True, ("confirm" if needs_confirm else "safe"), "ok"

    if k == "python_playbook":
        code = str(definition.get("code") or "").strip()
        if not code:
            return False, "restricted", "كود Python فارغ."
        if len(code) > 12000:
            return False, "restricted", "كود Python أطول من الحد المسموح (12000 حرف)."
        ok_ast, msg = _validate_python_ast(code)
        if not ok_ast:
            return False, "restricted", msg
        return True, "confirm", "ok"

    if k == "powershell_playbook":
        cmd = str(definition.get("command") or "").strip()
        if not cmd:
            return False, "restricted", "أمر PowerShell فارغ."
        low_cmd = cmd.lower()
        for pat in _DANGEROUS_PS_PATTERNS:
            if re.search(pat, low_cmd):
                return False, "restricted", "أمر PowerShell يحتوي على تعليمات تدميرية محظورة."
        return True, "confirm", "ok"

    return False, "restricted", f"نوع المهارة غير مدعوم: {k}"


def _coerce_definition(kind: str, definition: Any) -> tuple[str, dict[str, Any]]:
    k = (kind or "workflow").strip().lower()
    if isinstance(definition, list):
        return ("workflow" if k not in {"workflow", "json_steps"} else k), {"steps": definition}
    if isinstance(definition, str):
        s = definition.strip()
        if (s.startswith("{") and s.endswith("}")) or (s.startswith("[") and s.endswith("]")):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, list):
                    return ("workflow" if k not in {"workflow", "json_steps"} else k), {"steps": parsed}
                if isinstance(parsed, dict):
                    return k, parsed
            except Exception:
                pass
        if k == "python_playbook":
            return k, {"code": s}
        if k == "powershell_playbook":
            return k, {"command": s}
        return k, {"steps": []}
    if isinstance(definition, dict):
        return k, definition
    return k, {}


def learn_and_register_skill(
    db: SoonyDB,
    *,
    name: str,
    description: str = "",
    kind: str = "workflow",
    trigger_patterns: list[str] | None = None,
    definition: dict[str, Any] | list[dict[str, Any]] | str = "",
    skill_id: str = "",
    safety_level: str = "",
) -> dict[str, Any]:
    """
    Validates safely (respecting safety.py & AST checks), persists, and registers
    a new dynamic learned skill/playbook into SQLite so Soony can reuse it across sessions.
    """
    if db is None:
        return {"ok": False, "text": "قاعدة البيانات غير متاحة لتسجيل المهارة."}
    clean_name = (name or "").strip()
    if not clean_name:
        return {"ok": False, "text": "حدد اسم المهارة المكتسبة أولاً."}

    coerced_kind, def_dict = _coerce_definition(kind, definition)
    ok_safe, computed_level, reason = _validate_learned_skill_safety(coerced_kind, def_dict)
    if not ok_safe:
        return {"ok": False, "error": reason, "text": f"تم رفض تسجيل المهارة لأسباب الأمان: {reason}"}

    # Never let caller downgrade a confirm-level playbook to 'safe'
    final_level = computed_level
    if safety_level == "confirm":
        final_level = "confirm"

    sid = _slugify_skill_id(skill_id or clean_name)
    triggers = [str(t).strip() for t in (trigger_patterns or [clean_name]) if str(t).strip()]
    if clean_name not in triggers:
        triggers.append(clean_name)

    saved = db.save_learned_skill(
        skill_id=sid,
        name=clean_name,
        description=description or clean_name,
        kind=coerced_kind,
        trigger_patterns=triggers,
        definition=def_dict,
        safety_level=final_level,
    )
    return {
        "ok": True,
        "skill_id": saved.get("skill_id", sid),
        "skill": saved,
        "text": f"تم تعلم وتسجيل المهارة الجديدة «{clean_name}» ({sid}) بنجاح وبأمان!",
    }


def list_learned_skills(db: SoonyDB, query: str = "") -> list[dict[str, Any]]:
    if db is None:
        return []
    return db.list_learned_skills(query=query)


def match_learned_skill(db: SoonyDB, goal: str) -> dict[str, Any] | None:
    """Matches a natural user goal against registered dynamic skills' triggers or names."""
    if db is None or not (goal or "").strip():
        return None
    norm_goal = _norm_txt(goal)
    best: tuple[int, dict[str, Any]] | None = None
    for sk in db.list_learned_skills(limit=100):
        candidates = [sk.get("name", ""), sk.get("skill_id", "")] + list(sk.get("trigger_patterns") or [])
        for pat in candidates:
            p_str = str(pat or "").strip()
            if not p_str:
                continue
            p_norm = _norm_txt(p_str)
            if p_norm and (p_norm == norm_goal):
                return sk
            if len(p_norm) >= 4 and p_norm in norm_goal:
                score = len(p_norm) + int(sk.get("success_count", 0))
                if best is None or score > best[0]:
                    best = (score, sk)
            elif p_str.startswith("re:"):
                try:
                    if re.search(p_str[3:], goal, flags=re.I):
                        score = 40 + int(sk.get("success_count", 0))
                        if best is None or score > best[0]:
                            best = (score, sk)
                except re.error:
                    continue
    return best[1] if best else None


def _render_template(val: Any, params: dict[str, Any]) -> Any:
    if isinstance(val, str):
        out = val
        for k, v in params.items():
            out = out.replace(f"{{{{{k}}}}}", str(v))
        return out
    if isinstance(val, dict):
        return {k: _render_template(v, params) for k, v in val.items()}
    if isinstance(val, list):
        return [_render_template(v, params) for v in val]
    return val


def _run_python_playbook(code: str, args: dict[str, Any], settings: SoonySettings | None) -> dict[str, Any]:
    for key in ("path", "src", "dst"):
        if args.get(key) and settings is not None:
            if not is_path_allowed(str(args[key]), settings):
                return {"ok": False, "text": f"المسار «{args[key]}» خارج المجلدات المسموحة."}

    prelude = (
        "import json, os\n"
        "SOONY_ARGS = json.loads(os.environ.get('SOONY_SKILL_ARGS', '{}'))\n"
    )
    with tempfile.NamedTemporaryFile("w", suffix=".py", encoding="utf-8", delete=False) as tf:
        tf.write(prelude + "\n" + code)
        script_path = tf.name
    try:
        env = os.environ.copy()
        env["SOONY_SKILL_ARGS"] = json.dumps(args or {}, ensure_ascii=False)
        proc = subprocess.run(
            [sys.executable, script_path],
            capture_output=True,
            text=True,
            timeout=20,
            env=env,
        )
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        txt = out if proc.returncode == 0 else f"exit={proc.returncode}\n{out}\n{err}".strip()
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "text": txt[:4000] or ("تم تنفيذ المهارة بنجاح." if proc.returncode == 0 else "تعذر تنفيذ المهارة."),
        }
    except Exception as exc:
        return {"ok": False, "text": f"تعذر تشغيل المهارة البرمجية: {exc}"}
    finally:
        try:
            Path(script_path).unlink(missing_ok=True)
        except Exception:
            pass


def run_learned_skill(
    db: SoonyDB,
    skill_id_or_name: str,
    *,
    args: dict[str, Any] | None = None,
    settings: SoonySettings | None = None,
    skill_executor: Callable[[str, dict[str, Any], SoonySettings], dict[str, Any]] | None = None,
    step_executor: Callable[[str, dict[str, Any], SoonySettings], Any] | None = None,
) -> dict[str, Any]:
    """Synchronously executes a registered learned skill/playbook with safety validation and tracking."""
    if db is None:
        return {"ok": False, "text": "قاعدة البيانات غير متاحة."}
    sk = db.get_learned_skill(skill_id_or_name)
    if not sk:
        return {"ok": False, "text": f"لم يتم العثور على مهارة مكتسبة باسم «{skill_id_or_name}»."}

    kind = sk.get("kind", "workflow")
    defn = sk.get("definition") or {}
    ok_safe, _lvl, reason = _validate_learned_skill_safety(kind, defn)
    if not ok_safe:
        db.mark_learned_skill_run(sk["skill_id"], succeeded=False, error=reason)
        return {"ok": False, "skill_id": sk["skill_id"], "text": f"تم إيقاف المهارة لأسباب الأمان: {reason}"}

    params = dict(args or {})
    cfg = settings or SoonySettings()

    if kind == "python_playbook":
        res = _run_python_playbook(str(defn.get("code") or ""), params, cfg)
        db.mark_learned_skill_run(sk["skill_id"], succeeded=bool(res.get("ok")), error=res.get("text", ""))
        learn_from_execution(
            db,
            goal=f"run_learned_skill:{sk['name']}",
            succeeded=bool(res.get("ok")),
            outcome_summary=res.get("text", ""),
            action_kind="learned_skill",
        )
        return {"skill_id": sk["skill_id"], **res}

    if kind == "powershell_playbook":
        cmd = str(_render_template(str(defn.get("command") or ""), params))
        ps_res = run_powershell_capture(cmd, timeout=30)
        ok_ps = bool(ps_res.get("ok"))
        out_txt = str(ps_res.get("output") or "").strip() or ("تم التنفيذ." if ok_ps else "فشل التنفيذ.")
        db.mark_learned_skill_run(sk["skill_id"], succeeded=ok_ps, error=out_txt)
        learn_from_execution(
            db,
            goal=f"run_learned_skill:{sk['name']}",
            succeeded=ok_ps,
            outcome_summary=out_txt,
            action_kind="learned_skill",
        )
        return {"ok": ok_ps, "skill_id": sk["skill_id"], "text": out_txt[:4000]}

    # Workflow / JSON steps
    steps = defn.get("steps") or []
    step_logs: list[str] = []
    all_ok = True
    for idx, raw_step in enumerate(steps, start=1):
        st = _render_template(raw_step, params)
        sid = str(st.get("skill_id") or "").strip()
        act = str(st.get("action") or "").strip()
        if sid:
            if skill_executor is None:
                from agent.skills import SkillRegistry

                skill_executor = SkillRegistry().execute
            sres = skill_executor(sid, st.get("args") or {}, cfg)
            ok_s = bool(sres.get("ok"))
            msg_s = str(sres.get("text") or "")
            step_logs.append(f"[{idx}] {sid} -> {msg_s[:220]}")
            if not ok_s:
                all_ok = False
                break
        elif act:
            if step_executor is None:
                all_ok = False
                step_logs.append(f"[{idx}] {act} -> يتطلب مشغّل CUA غير متزامن")
                break
            out_s = str(step_executor(act, st.get("params") or {}, cfg))
            step_logs.append(f"[{idx}] {act} -> {out_s[:220]}")

    summary = "\n".join(step_logs) or "اكتملت خطوات المهارة."
    db.mark_learned_skill_run(sk["skill_id"], succeeded=all_ok, error="" if all_ok else summary)
    learn_from_execution(
        db,
        goal=f"run_learned_skill:{sk['name']}",
        succeeded=all_ok,
        outcome_summary=summary,
        action_kind="learned_skill",
        steps=step_logs,
    )
    return {"ok": all_ok, "skill_id": sk["skill_id"], "results": step_logs, "text": summary}


async def arun_learned_skill(
    db: SoonyDB,
    skill_id_or_name: str,
    *,
    args: dict[str, Any] | None = None,
    settings: SoonySettings | None = None,
    skill_executor: Callable[[str, dict[str, Any], SoonySettings], Any] | None = None,
    async_step_executor: Callable[[str, dict[str, Any], SoonySettings], Any] | None = None,
) -> dict[str, Any]:
    """Async runner for learned skills supporting both SkillRegistry and async ComputerUseAgent steps."""
    import asyncio
    import inspect

    if db is None:
        return {"ok": False, "text": "قاعدة البيانات غير متاحة."}
    sk = db.get_learned_skill(skill_id_or_name)
    if not sk:
        return {"ok": False, "text": f"لم يتم العثور على مهارة مكتسبة باسم «{skill_id_or_name}»."}

    kind = sk.get("kind", "workflow")
    defn = sk.get("definition") or {}
    ok_safe, _lvl, reason = _validate_learned_skill_safety(kind, defn)
    if not ok_safe:
        db.mark_learned_skill_run(sk["skill_id"], succeeded=False, error=reason)
        return {"ok": False, "skill_id": sk["skill_id"], "text": f"تم إيقاف المهارة لأسباب الأمان: {reason}"}

    if kind in {"python_playbook", "powershell_playbook"}:
        return await asyncio.to_thread(
            run_learned_skill,
            db,
            skill_id_or_name,
            args=args,
            settings=settings,
        )

    params = dict(args or {})
    cfg = settings or SoonySettings()
    steps = defn.get("steps") or []
    step_logs: list[str] = []
    all_ok = True
    for idx, raw_step in enumerate(steps, start=1):
        st = _render_template(raw_step, params)
        sid = str(st.get("skill_id") or "").strip()
        act = str(st.get("action") or "").strip()
        if sid:
            if skill_executor is None:
                from agent.skills import SkillRegistry

                reg = SkillRegistry()
                sres = await asyncio.to_thread(reg.execute, sid, st.get("args") or {}, cfg)
            else:
                res_maybe = skill_executor(sid, st.get("args") or {}, cfg)
                sres = await res_maybe if inspect.isawaitable(res_maybe) else res_maybe
            ok_s = bool(sres.get("ok"))
            msg_s = str(sres.get("text") or "")
            step_logs.append(f"[{idx}] {sid} -> {msg_s[:220]}")
            if not ok_s:
                all_ok = False
                break
        elif act and async_step_executor is not None:
            res_step = await async_step_executor(act, st.get("params") or {}, cfg)
            step_logs.append(f"[{idx}] {act} -> {str(res_step)[:220]}")
        else:
            all_ok = False
            step_logs.append(f"[{idx}] {act or '?'} -> أداة غير متاحة")
            break

    summary = "\n".join(step_logs) or "اكتملت خطوات المهارة."
    db.mark_learned_skill_run(sk["skill_id"], succeeded=all_ok, error="" if all_ok else summary)
    learn_from_execution(
        db,
        goal=f"run_learned_skill:{sk['name']}",
        succeeded=all_ok,
        outcome_summary=summary,
        action_kind="learned_skill",
        steps=step_logs,
    )
    return {"ok": all_ok, "skill_id": sk["skill_id"], "results": step_logs, "text": summary}
