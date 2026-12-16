from __future__ import annotations

import logging
import json
import re
from pathlib import Path
from typing import Any

from config import get_assets_dir

_log = logging.getLogger("soony.audio.voice_pack")

DEFAULT_FEMALE_PACK_VOICE = "Leda"
DEFAULT_MALE_PACK_VOICE = "Achird"

_AR_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670]")
_TOKEN_RE = re.compile(r"[a-z0-9\u0621-\u064A\u0660-\u0669]+")

_PACK_CACHE: dict[str, tuple[int, dict[str, Any]]] = {}


def get_voice_pack_dir() -> Path:
    """Returns the bundled pre-rendered Gemini Voice Pack asset directory."""
    return get_assets_dir() / "gemini_voice_pack"


def normalize_pack_text(text: str) -> str:
    """Normalizes Arabic/English utterance text into a canonical punctuation-free lookup key."""
    raw = str(text or "").strip().lower()
    if not raw:
        return ""
    cleaned = (
        _AR_DIACRITICS_RE.sub("", raw)
        .replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ٱ", "ا")
        .replace("ى", "ي")
        .replace("ة", "ه")
        .replace("ؤ", "و")
        .replace("ئ", "ي")
        .replace("'", "")
        .replace("’", "")
    )
    return " ".join(_TOKEN_RE.findall(cleaned))


def _build_pack_index(manifest: dict[str, Any], pack_dir: Path) -> dict[str, Any]:
    entries_raw = manifest.get("entries") or []
    entries: list[dict[str, Any]] = []
    exact_map: dict[tuple[str, str, str], dict[str, Any]] = {}
    gender_map: dict[tuple[str, str], dict[str, Any]] = {}

    for row in entries_raw:
        if not isinstance(row, dict):
            continue
        rel = str(row.get("file") or "").strip()
        if not rel:
            continue
        wav_path = (pack_dir / rel).resolve()
        try:
            wav_path.relative_to(pack_dir.resolve())
        except ValueError:
            continue
        if not wav_path.is_file():
            continue

        item = {
            **row,
            "path": wav_path,
            "gender": str(row.get("gender") or "female").strip().lower(),
            "voice": str(row.get("voice") or DEFAULT_FEMALE_PACK_VOICE).strip(),
            "size_bytes": int(row.get("size_bytes") or wav_path.stat().st_size),
        }
        entries.append(item)

        phrases = [item.get("text") or ""]
        if isinstance(item.get("phrases"), list):
            phrases.extend(str(p) for p in item["phrases"])

        for p in phrases:
            norm = normalize_pack_text(p)
            if not norm:
                continue
            exact_key = (norm, item["gender"], item["voice"].lower())
            exact_map.setdefault(exact_key, item)
            gender_map.setdefault((norm, item["gender"]), item)

    return {
        "pack_dir": pack_dir,
        "entries": entries,
        "exact_map": exact_map,
        "gender_map": gender_map,
        "total_duration_sec": float(manifest.get("total_duration_sec") or 0.0),
        "total_size_bytes": int(sum(int(e.get("size_bytes") or 0) for e in entries)),
    }


def load_voice_pack(pack_dir: Path | None = None) -> dict[str, Any]:
    """Loads and caches the bundled Gemini voice pack manifest indexed by normalized text & gender."""
    resolved = (pack_dir or get_voice_pack_dir()).resolve()
    manifest_path = resolved / "manifest.json"
    if not manifest_path.is_file():
        return {"pack_dir": resolved, "entries": [], "exact_map": {}, "gender_map": {}, "total_duration_sec": 0.0, "total_size_bytes": 0}

    try:
        mtime_ns = manifest_path.stat().st_mtime_ns
    except OSError:
        mtime_ns = -1

    cache_key = str(resolved)
    cached = _PACK_CACHE.get(cache_key)
    if cached is not None and cached[0] == mtime_ns:
        return cached[1]

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        index = _build_pack_index(manifest, resolved)
        _PACK_CACHE[cache_key] = (mtime_ns, index)
        return index
    except Exception as exc:
        _log.warning("Failed to load Gemini voice pack manifest (%s): %s", manifest_path, exc)
        return {"pack_dir": resolved, "entries": [], "exact_map": {}, "gender_map": {}, "total_duration_sec": 0.0, "total_size_bytes": 0}


def get_voice_pack_status(pack_dir: Path | None = None) -> dict[str, Any]:
    """Returns summary counts & showcase preset metadata for the bundled Gemini voice pack."""
    idx = load_voice_pack(pack_dir)
    entries = idx["entries"]
    presets = [
        {
            "id": e["id"],
            "label": e["label"],
            "text": e["text"],
            "category": e["category"],
            "duration_sec": e.get("duration_sec", 0.0),
        }
        for e in entries
        if e.get("label") and e.get("gender") == "female"
    ]
    return {
        "ready": len(entries) > 0,
        "count": len(entries),
        "total_duration_sec": round(float(idx.get("total_duration_sec") or 0.0), 1),
        "total_size_mb": round(float(idx.get("total_size_bytes") or 0) / (1024.0 * 1024.0), 2),
        "presets": presets,
    }


def find_voice_pack_entry(
    text: str,
    *,
    gender: str = "female",
    voice_name: str = "",
    allow_gender_fallback: bool = True,
    pack_dir: Path | None = None,
) -> dict[str, Any] | None:
    """Looks up an exact pre-rendered Gemini WAV clip matching spoken text, gender, and optional voice."""
    norm = normalize_pack_text(text)
    if not norm:
        return None
    idx = load_voice_pack(pack_dir)
    if not idx["entries"]:
        return None

    g = "male" if str(gender or "").strip().lower() == "male" else "female"
    v_low = str(voice_name or "").strip().lower()
    if not v_low:
        v_low = DEFAULT_MALE_PACK_VOICE.lower() if g == "male" else DEFAULT_FEMALE_PACK_VOICE.lower()

    hit = idx["exact_map"].get((norm, g, v_low))
    if hit is not None:
        return hit
    if allow_gender_fallback:
        return idx["gender_map"].get((norm, g))
    return None


def match_offline_demo_reply(
    prompt: str,
    *,
    user_name: str = "",
    gender: str = "female",
) -> str | None:
    """Matches common demo greetings/questions to bundled Gemini Voice Pack replies when all online LLMs are unreachable."""
    norm = normalize_pack_text(prompt)
    if not norm:
        return None

    name_low = (user_name or "").strip().lower()
    if "باشمهندس" in (user_name or ""):
        greet_target = "باشمهندس محمد"
    elif "محمد" in (user_name or "") or "moham" in name_low or "muham" in name_low:
        greet_target = "محمد"
    else:
        greet_target = "صديقي"

    g = "male" if str(gender or "").strip().lower() == "male" else "female"
    if g == "male":
        greeting = f"أهلاً يا {greet_target}، أنا سوني! جاهز معاك وبسمعك وبفهمك، قولي تحب نبدأ بإيه دلوقتي؟"
    else:
        greeting = f"أهلاً يا {greet_target}، أنا سوني! معاك وبسمعك وبفهمك، قولي تحب نبدأ بإيه دلوقتي؟"

    tokens = set(norm.split())
    if any(k in norm for k in ("صباح الخير", "صباح الفل", "good morning")) and g == "female":
        return "صباح الفل والنشاط! جاهزة نبدأ يومنا وننجز الشغل سوا."
    if any(k in norm for k in ("اهلا", "ازيك", "ازييك", "السلام عليكم", "مساء الخير", "هاي سوني", "hello", "hey soony")) or tokens == {"hi"}:
        return greeting
    if any(k in norm for k in ("انتي مين", "انت مين", "مين سوني", "بتعرفي تعملي", "who are you")) and g == "female":
        return "أنا سوني، مساعدتك الذكية المصرية! بسمعك، بفهم الشاشة معاك، وبنفذ معاك الشغل خطوة بخطوة."
    if any(k in norm for k in ("تقدري تعملي ايه", "بتعملي ايه", "تقدر تعمل ايه", "امكانياتك", "قدراتك", "what can you do")) and g == "female":
        return "أنا أقدر أفتحلك البرامج، أرتب ملفاتك، أبحثلك على الويب، وأعملك عروض وملفات كاملة — قولي بس تحب نبدأ بإيه!"
    if any(k in norm for k in ("اوفلاين", "بدون نت", "النت قاطع", "الديمو", "العرض التقديمي")) and g == "female":
        return "حتى لو النت قطع، أنا لسه معاك وبشتغل محلياً بأقصى سرعة عشان الديمو يكمل من غير أي عطل!"
    return None
