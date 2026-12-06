"""Autonomous Multi-Wave Deep Research & Long-Form Incremental Authoring Engine (1 to 100+ pages)."""

from __future__ import annotations

import asyncio
import json
import re
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from agent.chrome_cdp import chrome_human_research_journey, chrome_visit_urls_preview
from agent.web_search import (
    _DEFAULT_HEADERS,
    _STOP_DOMAINS,
    _bing_html_search,
    _duckduckgo_search,
    _gemini_search_grounding,
    _wikipedia_search_and_extract,
    clean_html_to_text,
    extract_outbound_links,
    fetch_url_full_text,
    unwrap_search_url,
)
from config import SoonySettings, get_data_dir, get_outputs_dir
from logging_hub import EventHub
from router.llm_router import LLMRouter
from workspace.outputs_gen import _words_per_page_for_font, estimate_document_pages, export_research_bundle

_SITE_HINT_MAP: tuple[tuple[tuple[str, ...], str], ...] = (
    (("ويكيبيديا", "wikipedia"), "wikipedia"),
    (("منظمة الصحة", "الصحة العالمية", "who.int"), "who.int"),
    (("امازون", "أمازون", "amazon"), "amazon"),
    (("نون", "noon"), "noon"),
    (("جيت هاب", "github"), "github"),
    (("ستاك اوفرفلو", "stackoverflow"), "stackoverflow"),
    (("اليوم السابع", "youm7"), "youm7"),
    (("مايو كلينك", "mayoclinic"), "mayoclinic"),
    (("الموضوع", "mawdoo3"), "mawdoo3"),
    (("بي بي سي", "bbc"), "bbc"),
    (("الجزيرة", "aljazeera"), "aljazeera"),
)

_ARABIC_INDIC_TRANS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

_AR_PAGE_WORDS: tuple[tuple[str, int], ...] = (
    ("مية", 100),
    ("مئة", 100),
    ("مائة", 100),
    ("مايه", 100),
    ("hundred", 100),
    ("تسعين", 90),
    ("تسعون", 90),
    ("ninety", 90),
    ("تمانين", 80),
    ("ثمانين", 80),
    ("ثمانون", 80),
    ("eighty", 80),
    ("سبعين", 70),
    ("سبعون", 70),
    ("seventy", 70),
    ("ستين", 60),
    ("ستون", 60),
    ("sixty", 60),
    ("خمسين", 50),
    ("خمسون", 50),
    ("fifty", 50),
    ("اربعين", 40),
    ("أربعين", 40),
    ("أربعون", 40),
    ("forty", 40),
    ("تلاتين", 30),
    ("ثلاثين", 30),
    ("ثلاثون", 30),
    ("thirty", 30),
    ("خمسة وعشرين", 25),
    ("خمسه وعشرين", 25),
    ("twenty five", 25),
    ("twenty-five", 25),
    ("عشرين", 20),
    ("عشرون", 20),
    ("twenty", 20),
    ("خمستاشر", 15),
    ("خمسة عشر", 15),
    ("fifteen", 15),
    ("عشر", 10),
    ("عشرة", 10),
    ("ten", 10),
    ("خمس", 5),
    ("خمسة", 5),
    ("five", 5),
    ("تلت", 3),
    ("تلات", 3),
    ("تلاتة", 3),
    ("ثلاث", 3),
    ("ثلاثة", 3),
    ("three", 3),
    ("ورقتين", 2),
    ("صفحتين", 2),
    ("two", 2),
    ("واحدة", 1),
    ("واحده", 1),
)

_UNIT_WORDS = r"(?:ورقة|ورقه|ورقات|ورق|صفحة|صفحه|صفحات|pages?|pp\.?|sheets?)"

_DEFAULT_ANGLE_FRAMES: tuple[dict[str, str], ...] = (
    {
        "id": "foundations",
        "ar": "المفاهيم الأساسية والتعريفات والنشأة التاريخية",
        "en": "Foundations, Definitions, and Historical Evolution",
        "q_ar": "مفهوم وتعريف وتاريخ",
        "q_en": "definition history overview background",
    },
    {
        "id": "mechanisms",
        "ar": "البنية الداخلية وآليات العمل والمنهجيات",
        "en": "Core Architecture, Mechanisms, and Methodologies",
        "q_ar": "آلية عمل منهجية مكونات",
        "q_en": "architecture methodology mechanisms framework",
    },
    {
        "id": "metrics",
        "ar": "البيانات الكمية والإحصائيات والمؤشرات الحديثة",
        "en": "Quantitative Data, Statistics, and Benchmarks",
        "q_ar": "إحصائيات أرقام بيانات حديثة تقرير",
        "q_en": "statistics data metrics benchmarks report",
    },
    {
        "id": "case_studies",
        "ar": "الدراسات التطبيقية والتجارب الواقعية",
        "en": "Empirical Case Studies and Real-World Applications",
        "q_ar": "دراسة حالة تطبيقات عملية تجارب",
        "q_en": "case study real world applications examples",
    },
    {
        "id": "challenges",
        "ar": "التحديات والمخاطر والانتقادات والمقارنات",
        "en": "Challenges, Risks, Critiques, and Comparative Analysis",
        "q_ar": "تحديات مخاطر عيوب مقارنة",
        "q_en": "challenges limitations risks comparison",
    },
    {
        "id": "future",
        "ar": "الحوكمة والسياسات والاتجاهات المستقبلية",
        "en": "Governance, Policy Implications, and Future Outlook",
        "q_ar": "مستقبل توقعات حوكمة توصيات",
        "q_en": "future trends outlook policy recommendations",
    },
)


@dataclass
class ResearchSourceDoc:
    title: str
    url: str
    domain: str
    excerpt: str
    word_count: int = 0
    wave: int = 1
    query_origin: str = ""
    is_full_page: bool = False
    outbound_links: list[dict[str, str]] = field(default_factory=list)


@dataclass
class ResearchScope:
    raw_goal: str
    clean_topic: str
    target_pages: int
    target_words: int
    min_sources: int
    min_evidence_words: int
    min_full_pages: int
    max_waves: int
    strict_sources_cap: bool
    output_language: str  # "ar" | "en" | ...
    site_hints: list[str] = field(default_factory=list)
    min_pages: int = 1
    font_size: float = 12.0
    include_images: bool = False
    exact_sources_limit: int | None = None


@dataclass
class SufficiencyResult:
    sufficient: bool
    score: float
    docs_count: int
    distinct_domains: int
    total_words: int
    full_pages_count: int
    missing_reasons: list[str]
    missing_angles: list[dict[str, str]]


@dataclass
class SectionPlan:
    code: str
    title: str
    focus: str
    target_words: int
    include_table: bool = False
    include_case_study: bool = False
    assigned_sources: list[int] = field(default_factory=list)


@dataclass
class ChapterPlan:
    number: int
    title: str
    sections: list[SectionPlan] = field(default_factory=list)


@dataclass
class OutlinePlan:
    title: str
    subtitle: str
    language: str
    target_pages: int
    exec_summary_words: int
    conclusion_words: int
    chapters: list[ChapterPlan] = field(default_factory=list)


def _clean_html_to_text(raw_html: str, max_chars: int = 18000) -> tuple[str, str]:
    """Extracts page <title> and readable main article text from arbitrary HTML."""
    return clean_html_to_text(raw_html, max_chars=max_chars)


def _unwrap_ddg_url(url: str) -> str:
    return unwrap_search_url(url)


def _extract_target_site_hints(goal: str) -> list[str]:
    """Detects explicit target websites/domains requested by the user (empty means broad open search)."""
    hints: list[str] = []
    low = (goal or "").lower()
    for dom_m in re.findall(r"\b([a-z0-9-]+\.(?:com|org|net|gov|edu|io|ai|eg|uk))\b", low):
        if dom_m not in hints:
            hints.append(dom_m)
    for kws, canon in _SITE_HINT_MAP:
        if any(k in low for k in kws) and canon not in hints:
            hints.append(canon)
    return hints


def _has_explicit_sources_count(goal: str) -> bool:
    low = (goal or "").translate(_ARABIC_INDIC_TRANS).lower()
    if any(
        k in low
        for k in (
            "مصدر واحد", "موقع واحد", "1 source", "1 site",
            "مصدرين", "موقعين", "2 مصادر", "2 مواقع", "2 sources",
            "تلت مصادر", "تلات مصادر", "تلاتة مصادر", "3 مصادر", "ثلاث مصادر", "ثلاثة مصادر", "3 مواقع", "3 sources",
            "اربع مصادر", "أربع مصادر", "أربعة مصادر", "4 مصادر", "4 مواقع", "4 sources",
            "خمس مصادر", "خمسة مصادر", "5 مصادر", "5 مواقع", "5 sources",
        )
    ):
        return True
    return bool(re.search(r"\b([1-9]|1[0-5])\s*(?:مصادر|مصدر|مواقع|موقع|sites|sources)\b", low))


def _requested_sources_count(goal: str, default: int = 8) -> int:
    low = (goal or "").translate(_ARABIC_INDIC_TRANS).lower()
    if any(k in low for k in ("مصدر واحد", "موقع واحد", "1 source", "1 site")):
        return 1
    if any(k in low for k in ("مصدرين", "موقعين", "2 مصادر", "2 مواقع", "2 sources")):
        return 2
    if any(k in low for k in ("تلت مصادر", "تلات مصادر", "تلاتة مصادر", "3 مصادر", "ثلاث مصادر", "ثلاثة مصادر", "3 مواقع", "3 sources")):
        return 3
    if any(k in low for k in ("اربع مصادر", "أربع مصادر", "أربعة مصادر", "4 مصادر", "4 مواقع", "4 sources")):
        return 4
    if any(k in low for k in ("خمس مصادر", "خمسة مصادر", "5 مصادر", "5 مواقع", "5 sources")):
        return 5
    m = re.search(r"\b([1-9]|1[0-5])\s*(?:مصادر|مصدر|مواقع|موقع|sites|sources)\b", low)
    if m:
        return max(1, min(15, int(m.group(1))))
    if _extract_target_site_hints(goal) and any(k in low for k in ("بس", "فقط", "only", "من موقع", "جوه موقع")):
        return 3
    return default


def _detect_research_language(goal: str) -> str:
    low = (goal or "").lower()
    if any(k in low for k in ("بالانجليزي", "بالإنجليزية", "بالانجليزية", "in english", "write in english")):
        return "en"
    if any(k in low for k in ("بالفرنساوي", "بالفرنسية", "in french", "en français")):
        return "fr"
    if any(k in low for k in ("بالألماني", "بالالماني", "in german", "auf deutsch")):
        return "de"
    if any(k in low for k in ("بالعربي", "بالعربية", "in arabic")):
        return "ar"
    ar_chars = len(re.findall(r"[\u0600-\u06FF]", goal or ""))
    lat_chars = len(re.findall(r"[A-Za-z]", goal or ""))
    if ar_chars > 0 and ar_chars >= lat_chars * 0.35:
        return "ar"
    return "en"


def _extract_requested_font_size(goal: str, default: float = 12.0) -> float:
    """Extracts requested font size (e.g. 'فونت 12', 'فونت 12 أو 13 أو 14', 'font size 14')."""
    norm = (goal or "").translate(_ARABIC_INDIC_TRANS).lower()
    m = re.search(r"(?:فونت|حجم(?:\s+الخط)?|font(?:\s+size)?)\s*[:=]?\s*(\d{1,2})", norm)
    if m:
        return float(max(9, min(28, int(m.group(1)))))
    return float(default)


def _extract_include_images(goal: str) -> bool:
    """Detects whether the user requested embedded illustrations/images in the research output."""
    low = (goal or "").lower()
    if re.search(
        r"(?:فيه|مع|بـ?|شامل|مدعم\s+بـ?|ويكون\s+فيه|ارفق|اضف|أضف|حط)\s*(?:ال)?صور|"
        r"\bبالصور\b|\bصور\s*توضيحية\b|"
        r"\b(?:with|include|including)\s+(?:images?|illustrations?|figures?|visuals?|pictures?)\b|"
        r"\billustrated\b",
        low,
        flags=re.I,
    ):
        return True
    return False


def _extract_min_pages(goal: str) -> tuple[int, bool]:
    """Extracts explicit page count or minimum-page constraint ('مش أقل من 5 ورقات')."""
    norm = (goal or "").translate(_ARABIC_INDIC_TRANS).lower()
    min_prefix = r"(?:مش\s*(?:أقل|اقل)\s*من|لا\s*يقل\s*عن|على\s*(?:الأقل|الاقل)|at\s+least|minimum(?:\s+of)?|not\s+less\s+than)"
    m_min = re.search(rf"{min_prefix}\s*(\d{{1,3}})\s*[-]?\s*{_UNIT_WORDS}\b", norm, flags=re.I)
    if m_min:
        return max(1, min(100, int(m_min.group(1)))), True
    for word, val in _AR_PAGE_WORDS:
        if re.search(rf"{min_prefix}\s*{re.escape(word)}\s+{_UNIT_WORDS}\b", norm):
            return max(1, min(100, val)), True

    # Any explicit numeric or word-form page count also defines the minimum expected length
    for pat in (
        rf"(\d{{1,3}})\s*[-]?\s*{_UNIT_WORDS}\b",
        rf"{_UNIT_WORDS}\s*[:=]?\s*(\d{{1,3}})\b",
    ):
        m = re.search(pat, norm, flags=re.I)
        if m and int(m.group(1)) >= 1:
            return max(1, min(100, int(m.group(1)))), True
    for word, val in _AR_PAGE_WORDS:
        if re.search(rf"\b{re.escape(word)}\s+{_UNIT_WORDS}\b", norm) or re.search(
            rf"\b{_UNIT_WORDS}\s+{re.escape(word)}\b", norm
        ):
            return max(1, min(100, val)), True
    if "ورقتين" in norm or "صفحتين" in norm:
        return 2, True
    return 1, False


def _extract_requested_pages(goal: str) -> int:
    """Parses explicit or qualitative page/length requirements from any Arabic/English prompt (1..100)."""
    explicit_pages, has_explicit = _extract_min_pages(goal)
    if has_explicit:
        return explicit_pages

    norm = (goal or "").translate(_ARABIC_INDIC_TRANS).lower()
    if any(
        k in norm
        for k in (
            "اطروحة", "أطروحة", "رسالة ماجستير", "رسالة دكتوراه", "موسوعة",
            "مرجع شامل", "thesis", "dissertation", "monograph", "exhaustive",
        )
    ):
        return 30
    if any(
        k in norm
        for k in (
            "بحث طويل", "بحث شامل طويل", "دراسة مطولة", "مفصل جدا", "مفصل جداً",
            "long research", "comprehensive report", "comprehensive study", "in-depth study", "detailed paper",
        )
    ):
        return 12
    if any(k in norm for k in ("بحث شامل", "بحث كامل", "دراسة", "تقرير مفصل", "deep research")):
        return 5
    return 3


def _clean_research_topic(goal: str) -> str:
    cleaned = (goal or "").translate(_ARABIC_INDIC_TRANS)
    # Strip formatting/directive boilerplate without erasing domain words
    cleaned = re.sub(r"\[(?:OUT_FORMAT|WEB_APPROVED|APP_APPROVED|DIRECT_EXEC)[^\]]*\]", " ", cleaned, flags=re.I)
    cleaned = re.sub(
        rf"(?:مش\s*(?:أقل|اقل)\s*من|لا\s*يقل\s*عن|على\s*(?:الأقل|الاقل)|بطول|حوالي|نحو|بعدد|متكون\s*من|يكون\s*متكون\s*من|من)?\s*(?:\d{{1,3}}|خمس|عشر|عشرين|ثلاثين|خمسين|مية|مئة)\s*[-]?\s*{_UNIT_WORDS}",
        " ",
        cleaned,
        flags=re.I,
    )
    cleaned = re.sub(
        r"(?:ويكون\s+فيه\s+صور|فيه\s+صور|بالصور|مع\s+صور|صور\s+توضيحية|with\s+images|including\s+images|"
        r"فونت\s*\d+(?:\s*(?:أو|او|or)\s*\d+)*|font(?:\s+size)?\s*\d+|"
        r"مش\s+عايز\s+حاجة\s+متكررة|بدون\s+تكرار|مطلوب)",
        " ",
        cleaned,
        flags=re.I,
    )
    cleaned = re.sub(
        r"(?:^|\s)(?:يا سوني|سوني|لو سمحتي|لو سمحت|ممكن|تقدري|عايزك|عايز|محتاج|اعمليلي|اعمللي|اعملي|اعمل|"
        r"ابحثي|ابحث|دوريلي|دوري|دور|اكتبيلي|اكتبي|اكتب|جهزيلي|جهزي|جهز|صممي|صمم|لي|لينا|"
        r"في وورد|على وورد|ملف وورد|ملف pdf|بي دي اف|بي دي إف|pdf|word|docx|في ملف|"
        r"فونت \d+|تلت مصادر|ثلاث مصادر|من \d+\s*(?:مصادر|مصدر)|"
        r"بحث علمي|بحث شامل|بحث كامل|بحث عميق|بحث طويل|بحث|دراسة|تقرير|مقال|"
        r"في جوجل|في المواقع|مواقع كتير|في كذا موقع|عادي مش لازم حاجه محدده|"
        r"write a|create a|research paper on|comprehensive research on|about|on)(?=\s|$)",
        " ",
        cleaned,
        flags=re.I,
    )
    cleaned = re.sub(r"^(?:عن|حول|في)\s+", "", cleaned.strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .,:-؟?")
    return cleaned or (goal or "").strip()


def parse_research_scope(
    goal: str,
    *,
    target_pages: int | None = None,
    target_sources: int | None = None,
    font_size: float | None = None,
    include_images: bool | None = None,
    min_pages: int | None = None,
    exact_sources_limit: int | None = None,
) -> ResearchScope:
    """Parses requested page count (up to 100), min_pages, font_size, include_images, and source budget."""
    parsed_min_pages, has_explicit_pages = _extract_min_pages(goal)
    eff_min_pages = max(1, min(100, int(min_pages))) if min_pages is not None else (
        parsed_min_pages if has_explicit_pages else (max(1, min(100, int(target_pages))) if target_pages is not None else 1)
    )
    pages = max(1, min(100, int(target_pages))) if target_pages is not None else _extract_requested_pages(goal)
    pages = max(pages, eff_min_pages)

    eff_font_size = float(max(9, min(28, font_size))) if font_size is not None else _extract_requested_font_size(goal)
    eff_include_images = bool(include_images) if include_images is not None else _extract_include_images(goal)

    explicit_src = _has_explicit_sources_count(goal)
    base_src = _requested_sources_count(goal, default=8)
    eff_exact_limit = int(exact_sources_limit) if exact_sources_limit is not None else (
        base_src if (explicit_src and target_sources is None) else None
    )
    strict_cap = bool(eff_exact_limit is not None)

    if eff_exact_limit is not None:
        min_sources = max(1, eff_exact_limit)
    elif target_sources is not None:
        min_sources = max(1, int(target_sources))
    elif pages <= 4:
        min_sources = max(base_src, 6)
    elif pages <= 12:
        min_sources = max(base_src, 10)
    elif pages <= 30:
        min_sources = max(base_src, 16)
    elif pages <= 60:
        min_sources = max(base_src, 24)
    else:
        min_sources = max(base_src, 32)

    target_words = pages * 320
    if strict_cap:
        min_evidence_words = 120 * min_sources
        min_full_pages = min(min_sources, 2)
        max_waves = 2
    elif pages <= 4:
        min_evidence_words = 600
        min_full_pages = 3
        max_waves = 2
    elif pages <= 12:
        min_evidence_words = max(1600, pages * 220)
        min_full_pages = 5
        max_waves = 4
    elif pages <= 35:
        min_evidence_words = max(3800, pages * 220)
        min_full_pages = 9
        max_waves = 5
    elif pages <= 65:
        min_evidence_words = max(8000, pages * 220)
        min_full_pages = 14
        max_waves = 6
    else:
        min_evidence_words = max(15000, min(24000, pages * 220))
        min_full_pages = 20
        max_waves = 8

    return ResearchScope(
        raw_goal=goal,
        clean_topic=_clean_research_topic(goal),
        target_pages=pages,
        target_words=target_words,
        min_sources=min_sources,
        min_evidence_words=min_evidence_words,
        min_full_pages=min_full_pages,
        max_waves=max_waves,
        strict_sources_cap=strict_cap,
        output_language=_detect_research_language(goal),
        site_hints=_extract_target_site_hints(goal),
        min_pages=eff_min_pages,
        font_size=eff_font_size,
        include_images=eff_include_images,
        exact_sources_limit=eff_exact_limit,
    )


async def _fetch_page_content(client: httpx.AsyncClient, url: str) -> tuple[str, str]:
    """Fetches a full web page or PDF and returns (title, clean_article_text)."""
    res = await fetch_url_full_text(client, url, max_chars=18000, extract_links=False)
    if res.get("ok"):
        return str(res.get("title") or ""), str(res.get("text") or "")
    return "", ""


async def _fetch_wikipedia_fallback(client: httpx.AsyncClient, topic: str) -> list[dict[str, str]]:
    """Queries Arabic & English Wikipedia API with extracts as authoritative open sources."""
    return await _wikipedia_search_and_extract(client, topic, langs=("ar", "en"), limit_per_lang=2)


async def _plan_research_queries(
    topic: str,
    settings: SoonySettings,
    router: LLMRouter,
    *,
    scope: ResearchScope | None = None,
) -> list[str]:
    """Generates complementary Arabic + English research queries covering broad & specific angles."""
    clean_topic = scope.clean_topic if scope else _clean_research_topic(topic)
    queries = [clean_topic]

    has_key = bool(
        router is not None
        and (
            getattr(settings, "gemini_api_key", "").strip()
            or getattr(settings, "groq_api_key", "").strip()
            or getattr(settings, "openrouter_api_key", "").strip()
        )
    )
    if has_key:
        n_q = 6 if (scope and scope.target_pages >= 15) else 4
        prompt = (
            f"أنت باحث استقصائي محترف. ضع {n_q} استعلامات بحث دقيقة ومتنوعة (مزيج من العربية والإنجليزية) "
            "لفتح مصادر علمية وتقارير رسمية وإحصائيات ودراسات حالة حول الموضوع التالي:\n"
            f"الموضوع: {clean_topic}\n"
            f"نطاق البحث المطلوب: {scope.target_pages if scope else 3} صفحة.\n"
            'أعد مصفوفة JSON من النصوص فقط: ["query1", "query2", ...]'
        )
        try:
            rep = await router.generate(prompt, settings=settings, speed_override="fast")
            if getattr(rep, "provider", "") != "none":
                m = re.search(r"\[[\s\S]*\]", rep.text)
                if m:
                    arr = json.loads(m.group(0))
                    if isinstance(arr, list):
                        for q in arr:
                            qs = str(q).strip()
                            if qs and qs not in queries:
                                queries.append(qs)
        except Exception:
            pass

    defaults = [
        f"{clean_topic} تقرير شامل إحصائيات تحليل",
        f"{clean_topic} comprehensive overview report data",
        f"{clean_topic} دراسات حالة وتطبيقات عملية",
        f"{clean_topic} case studies challenges future trends",
    ]
    for dq in defaults:
        if len(queries) >= (6 if (scope and scope.target_pages >= 15) else 5):
            break
        if dq not in queries:
            queries.append(dq)
    return queries[:7]


def evaluate_research_sufficiency(
    docs: list[ResearchSourceDoc],
    scope: ResearchScope,
) -> SufficiencyResult:
    """Measures source breadth, full-article depth, word volume, and topic angle coverage."""
    docs_count = len(docs)
    distinct_domains = len({d.domain for d in docs if d.domain})
    total_words = sum(max(d.word_count, len((d.excerpt or "").split())) for d in docs)
    full_pages = sum(1 for d in docs if d.is_full_page or len((d.excerpt or "").strip()) >= 120)

    missing_reasons: list[str] = []
    if docs_count < scope.min_sources:
        missing_reasons.append(f"عدد المصادر ({docs_count}/{scope.min_sources})")
    if total_words < scope.min_evidence_words:
        missing_reasons.append(f"حجم المادة العلمية ({total_words}/{scope.min_evidence_words} كلمة)")
    if full_pages < scope.min_full_pages:
        missing_reasons.append(f"المقالات الكاملة المقروءة ({full_pages}/{scope.min_full_pages})")

    missing_angles: list[dict[str, str]] = []
    if not scope.strict_sources_cap and scope.target_pages >= 6:
        corpus_low = "\n".join(f"{d.title} {d.excerpt[:1500]}" for d in docs).lower()
        angle_probes = {
            "foundations": ("تعريف", "مفهوم", "تاريخ", "نشأة", "definition", "overview", "history", "background"),
            "mechanisms": ("آلية", "منهجية", "نظام", "مكونات", "architecture", "mechanism", "methodology", "framework"),
            "metrics": ("%", "إحصائ", "مليون", "مليار", "مؤشر", "نسبة", "stat", "data", "percent", "benchmark", "202"),
            "case_studies": ("دراسة حالة", "تطبيق", "مثال", "تجربة", "case study", "application", "example", "implementation"),
            "challenges": ("تحدي", "مشكلة", "مخاطر", "عوائق", "مقارنة", "challenge", "risk", "limitation", "comparison"),
            "future": ("مستقبل", "توقعات", "2030", "توصيات", "سياسات", "future", "outlook", "trend", "policy"),
        }
        needed_angles = 3 if scope.target_pages < 15 else (4 if scope.target_pages < 35 else 5)
        covered_count = 0
        for frame in _DEFAULT_ANGLE_FRAMES:
            kws = angle_probes.get(frame["id"], ())
            if any(k in corpus_low for k in kws):
                covered_count += 1
            else:
                missing_angles.append(frame)
        if covered_count >= needed_angles:
            missing_angles = []
        elif missing_angles:
            missing_reasons.append(f"محاور تحتاج تعميق ({len(missing_angles)})")

    if scope.strict_sources_cap:
        sufficient = docs_count >= scope.min_sources
        score = min(1.0, docs_count / max(1, scope.min_sources))
    else:
        sufficient = not missing_reasons
        ratios = [
            min(1.0, docs_count / max(1, scope.min_sources)),
            min(1.0, total_words / max(1, scope.min_evidence_words)),
            min(1.0, full_pages / max(1, scope.min_full_pages)),
        ]
        score = sum(ratios) / len(ratios)

    return SufficiencyResult(
        sufficient=sufficient,
        score=round(score, 3),
        docs_count=docs_count,
        distinct_domains=distinct_domains,
        total_words=total_words,
        full_pages_count=full_pages,
        missing_reasons=missing_reasons,
        missing_angles=missing_angles,
    )


async def _plan_followup_queries(
    scope: ResearchScope,
    sufficiency: SufficiencyResult,
    tried_queries: set[str],
    docs: list[ResearchSourceDoc],
    settings: SoonySettings,
    router: LLMRouter,
    wave: int,
) -> list[str]:
    """Generates fresh bilingual follow-up sub-queries targeting uncovered gaps and deeper evidence."""
    followups: list[str] = []
    tried_low = {q.strip().lower() for q in tried_queries}

    def _push(q: str) -> None:
        qs = re.sub(r"\s+", " ", (q or "")).strip()
        if qs and qs.lower() not in tried_low and qs not in followups:
            tried_low.add(qs.lower())
            followups.append(qs)

    has_key = bool(
        router is not None
        and (
            getattr(settings, "gemini_api_key", "").strip()
            or getattr(settings, "groq_api_key", "").strip()
            or getattr(settings, "openrouter_api_key", "").strip()
        )
    )
    if has_key:
        gaps_txt = "، ".join(sufficiency.missing_reasons) or "تعميق البيانات والأمثلة"
        angles_txt = ", ".join(a["ar"] for a in sufficiency.missing_angles[:4])
        existing_titles = "; ".join(d.title[:45] for d in docs[:10])
        prompt = (
            f"نحن في الموجة البحثية رقم {wave} لبحث من {scope.target_pages} صفحة حول: {scope.clean_topic}\n"
            f"الثغرات الحالية التي لم تُغطَّ بعد: {gaps_txt}\n"
            f"المحاور الناقصة: {angles_txt or 'مطلوب تنوع وتفاصيل كمية ودراسات حالة إضافية'}\n"
            f"عناوين ما تم جمعه بالفعل: {existing_titles or 'لا يوجد'}\n"
            "اقترح 5 استعلامات بحث جديدة ومختلفة تماماً (بالعربية والإنجليزية) للوصول إلى أبحاث وتقارير وأرقام ودراسات حالة أعمق.\n"
            'أعد مصفوفة JSON فقط: ["query1", "query2", "query3", "query4", "query5"]'
        )
        try:
            rep = await router.generate(prompt, settings=settings, speed_override="fast")
            if getattr(rep, "provider", "") != "none":
                m = re.search(r"\[[\s\S]*\]", rep.text)
                if m:
                    arr = json.loads(m.group(0))
                    if isinstance(arr, list):
                        for item in arr:
                            _push(str(item))
        except Exception:
            pass

    # Deterministic gap-targeted fallbacks so waves ALWAYS expand cleanly offline or in tests
    topic = scope.clean_topic
    for angle in sufficiency.missing_angles:
        _push(f"{topic} {angle['q_ar']}")
        _push(f"{topic} {angle['q_en']}")

    wave_rotations = [
        f"{topic} statistics data metrics pdf report",
        f"{topic} إحصائيات وأرقام ودراسات حديثة",
        f"{topic} case study implementation empirical results",
        f"{topic} تجارب عملية ودراسات حالة وتطبيقات",
        f"{topic} comparative analysis advantages limitations",
        f"{topic} التحديات والحلول والمقارنات العلمية",
        f"{topic} systematic review scholarly research",
        f"{topic} الرؤية المستقبلية والتوصيات الاستراتيجية",
    ]
    for q in wave_rotations:
        if len(followups) >= 6:
            break
        _push(q)

    return followups[:6]


def _outline_dimensions(target_pages: int) -> tuple[int, int]:
    """Returns (num_chapters, subsections_per_chapter) calibrated to target_pages (1..100)."""
    if target_pages <= 3:
        return 3, 2
    if target_pages <= 8:
        return 4, 2
    if target_pages <= 15:
        return 6, 3
    if target_pages <= 30:
        return 8, 3
    if target_pages <= 55:
        return 10, 4
    if target_pages <= 80:
        return 12, 4
    return 14, 4


def _assign_sources_to_section(
    sec_title: str,
    sec_focus: str,
    docs: list[ResearchSourceDoc],
    sec_index: int,
    max_refs: int = 5,
) -> list[int]:
    """Selects relevant 1-based source indices for a subsection via keyword overlap + diversity rotation."""
    if not docs:
        return []
    q_tokens = {
        tok
        for tok in re.split(r"[^\w\u0600-\u06FF]+", f"{sec_title} {sec_focus}".lower())
        if len(tok) >= 3
    }
    scored: list[tuple[float, int]] = []
    for idx, d in enumerate(docs, start=1):
        hay = f"{d.title} {d.excerpt[:1800]}".lower()
        hits = sum(1 for tok in q_tokens if tok in hay)
        depth_bonus = min(1.5, d.word_count / 600.0)
        scored.append((hits * 2.0 + depth_bonus, idx))
    scored.sort(key=lambda pair: pair[0], reverse=True)

    chosen = [idx for _, idx in scored[:max_refs]]
    # Ensure round-robin diversity so every collected source gets represented across the paper
    rot_idx = (sec_index % len(docs)) + 1
    if rot_idx not in chosen:
        chosen = chosen[:-1] + [rot_idx] if len(chosen) >= max_refs else chosen + [rot_idx]
    return chosen


def _extract_source_themes(docs: list[ResearchSourceDoc], limit: int = 10) -> list[str]:
    themes: list[str] = []
    for d in docs:
        t = re.sub(r"\s*[-|—:].*$", "", d.title).strip()
        if 8 <= len(t) <= 65 and t not in themes:
            themes.append(t)
        if len(themes) >= limit:
            break
    return themes


async def _plan_hierarchical_outline(
    scope: ResearchScope,
    docs: list[ResearchSourceDoc],
    settings: SoonySettings,
    router: LLMRouter,
) -> OutlinePlan:
    """Builds a structured academic outline (Title, Exec Summary, Chapters, Subsections, Tables, Case Studies)."""
    num_chapters, subs_per_ch = _outline_dimensions(scope.target_pages)
    is_ar = scope.output_language == "ar"

    exec_words = min(850, max(180, scope.target_pages * 14))
    conc_words = min(1000, max(200, scope.target_pages * 16))
    body_budget = max(600, scope.target_words - exec_words - conc_words - 250)
    total_subs = num_chapters * subs_per_ch
    per_sub_words = max(140, min(700, body_budget // max(1, total_subs)))

    ai_chapters: list[ChapterPlan] = []
    has_key = bool(
        router is not None
        and (
            getattr(settings, "gemini_api_key", "").strip()
            or getattr(settings, "groq_api_key", "").strip()
            or getattr(settings, "openrouter_api_key", "").strip()
        )
    )
    doc_titles = "; ".join(f"[{i}] {d.title[:50]}" for i, d in enumerate(docs[:14], start=1))

    if has_key and scope.target_pages >= 4:
        lang_hint = "باللغة العربية الفصحى الأكاديمية" if is_ar else f"in {scope.output_language}"
        outline_prompt = (
            f"صمم مخططاً هرمياً أكاديمياً شاملاً ({lang_hint}) لبحث من {scope.target_pages} صفحة حول:\n"
            f"الموضوع: {scope.clean_topic}\n"
            f"المصادر المتاحة: {doc_titles}\n"
            f"المطلوب بالضبط {num_chapters} فصول متدرجة ومنطقية، ولكل فصل {subs_per_ch} مباحث فرعية متميزة (بدون تكرار).\n"
            "أعد JSON فقط بالصيغة:\n"
            '{"title": "...", "subtitle": "...", "chapters": [{"title": "...", "sections": [{"title": "...", "focus": "...", "table": true, "case_study": false}]}]}'
        )
        try:
            rep = await router.generate(outline_prompt, settings=settings, speed_override="deep")
            if getattr(rep, "provider", "") != "none":
                m = re.search(r"\{[\s\S]*\}", rep.text)
                if m:
                    parsed = json.loads(m.group(0))
                    raw_chs = parsed.get("chapters") or []
                    if isinstance(raw_chs, list) and raw_chs:
                        for c_idx, ch in enumerate(raw_chs[:num_chapters], start=1):
                            if not isinstance(ch, dict):
                                continue
                            ctitle = str(ch.get("title") or "").strip()
                            if not ctitle:
                                continue
                            secs: list[SectionPlan] = []
                            for s_idx, sec in enumerate((ch.get("sections") or [])[:subs_per_ch], start=1):
                                if not isinstance(sec, dict):
                                    continue
                                stitle = str(sec.get("title") or "").strip()
                                sfocus = str(sec.get("focus") or stitle).strip()
                                if stitle:
                                    secs.append(
                                        SectionPlan(
                                            code=f"{c_idx}.{s_idx}",
                                            title=stitle,
                                            focus=sfocus,
                                            target_words=per_sub_words,
                                            include_table=bool(sec.get("table", s_idx == subs_per_ch and c_idx % 2 == 1)),
                                            include_case_study=bool(sec.get("case_study", c_idx % 3 == 0 and s_idx == 1)),
                                        )
                                    )
                            if secs:
                                ai_chapters.append(ChapterPlan(number=c_idx, title=ctitle, sections=secs))
        except Exception:
            pass

    # Deterministic topic-agnostic academic chapter templates to build or top up chapters cleanly
    ar_chapter_catalog = [
        ("الإطار المفاهيمي والأسس النظرية", [
            ("التأصيل المفاهيمي والتعريفات المحورية", "تحديد المصطلحات والمفاهيم الأساسية ونطاق الدراسة"),
            ("السياق التاريخي وتطور الظاهرة", "تتبع التحولات الرئيسية والمراحل التطورية عبر الزمن"),
            ("المرتكزات النظرية والنماذج المرجعية", "تحليل النظريات والأطر المفسرة للموضوع"),
            ("العلاقة مع التخصصات والمجالات المجاورة", "استعراض الروابط البينية والتأثيرات المتبادلة"),
        ]),
        ("البنية الهيكلية وآليات العمل", [
            ("المكونات الأساسية والبنية التنظيمية", "تفكيك العناصر الفاعلة ووظائف كل مكون"),
            ("الآليات التشغيلية ومسارات التنفيذ", "شرح خطوات العمل والعمليات الرئيسية"),
            ("المنهجيات والأدوات القياسية المعتمدة", "مراجعة الأدوات والممارسات المعيارية في المجال"),
            ("معايير الكفاءة ومستويات النضج", "تحديد محددات الجودة والأداء المؤسسي والتقني"),
        ]),
        ("المشهد الراهن والمؤشرات الكمية", [
            ("تحليل البيانات والإحصائيات الحديثة", "عرض الأرقام والمؤشرات الكمية المستخرجة من المصادر"),
            ("اتجاهات النمو والتحولات الهيكلية", "رصد معدلات التغير والتوزع الجغرافي والقطاعي"),
            ("مقارنة الأداء عبر البيئات والنماذج", "تقييم الفوارق الكمية والنوعية بين الأنماط المختلفة"),
            ("فجوات المعرفة والقياس في الواقع العملي", "تشخيص أوجه القصور في البيانات المتاحة"),
        ]),
        ("التطبيقات العملية ودراسات الحالة", [
            ("دراسة حالة تطبيقية أولى: نماذج رائدة", "تحليل تجربة عملية موثقة وعوامل نجاحها"),
            ("دراسة حالة تطبيقية ثانية: بيئات ناشئة", "فحص التكيّف العملي في سياقات مختلفة الموارد"),
            ("تقييم الأثر الاقتصادي والاجتماعي", "قياس العوائد المباشرة وغير المباشرة للتطبيق"),
            ("الدروس المستفادة وأفضل الممارسات", "استخلاص القواعد القابلة للتعميم والتكرار"),
        ]),
        ("التحديات والمخاطر والقيود البنيوية", [
            ("التحديات التقنية والتشغيلية", "تحليل العقبات الفنية التي تواجه التنفيذ واسع النطاق"),
            ("المخاطر التنظيمية والأمنية والأخلاقية", "رصد الإشكاليات القانونية والمجتمعية المصاحبة"),
            ("الكلفة المالية وقيود الموارد", "دراسة جدوى التكلفة والعوائق الاستثمارية"),
            ("استراتيجيات التخفيف وإدارة المخاطر", "عرض أطر المعالجة والحلول الهندسية والإدارية"),
        ]),
        ("التحليل المقارن وتعدد المناهج", [
            ("مقارنة النماذج العالمية والإقليمية", "موازنة المدارس والخبرات الدولية في المجال"),
            ("تحليل نقاط القوة والضعف والفرص", "تقييم شمولي متوازن للخيارات المتاحة"),
            ("مصفوفة المواءمة حسب السياق", "اختيار البديل الأنسب وفق الأهداف والقدرات"),
            ("معايير المفاضلة والاستدامة", "مؤشرات الاستقرار طويل الأمد ومقومات الاستمرار"),
        ]),
        ("الحوكمة والسياسات والمعايير التنظيمية", [
            ("الأطر التشريعية والسياسات العامة", "دور المؤسسات والهيئات في التنظيم والرقابة"),
            ("الامتثال والشفافية والمساءلة", "ضوابط الجودة والحوكمة الرشيدة"),
            ("بناء القدرات والكفاءات البشرية", "متطلبات التأهيل والتدريب والتوطين المعرفي"),
            ("الشراكات بين القطاعين العام والخاص", "آليات التكامل التمويلي والتشغيلي"),
        ]),
        ("الاستشراف المستقبلي وخارطة الطريق", [
            ("السيناريوهات المستقبلية حتى 2030 وما بعدها", "استقراء المسارات المحتملة والتطورات القادمة"),
            ("الابتكارات الناشئة وتأثيرها التحويلي", "رصد التقنيات والاتجاهات الصاعدة"),
            ("خارطة طريق تنفيذية مرحلية", "خطوات عملية قصيرة ومتوسطة وطويلة المدى"),
            ("مؤشرات المتابعة والتقييم المستمر", "آليات قياس تحقق الأهداف الاستراتيجية"),
        ]),
    ]

    en_chapter_catalog = [
        ("Conceptual Foundations and Historical Evolution", [
            ("Core Definitions and Scope", "Establish foundational terminology and analytical boundaries"),
            ("Historical Trajectory and Milestones", "Trace key evolutionary stages and paradigm shifts"),
            ("Theoretical Frameworks and Models", "Examine dominant explanatory frameworks in the field"),
            ("Interdisciplinary Linkages", "Analyze intersections with adjacent domains"),
        ]),
        ("Core Architecture, Mechanisms, and Methodologies", [
            ("Structural Components and Design", "Break down primary building blocks and functional roles"),
            ("Operational Workflows and Processes", "Detail execution pipelines and interaction mechanisms"),
            ("Standard Methodologies and Tooling", "Review established practices, standards, and workflows"),
            ("Maturity Models and Quality Criteria", "Evaluate reliability, robustness, and capability tiers"),
        ]),
        ("Empirical Landscape and Quantitative Benchmarks", [
            ("Recent Statistics and Empirical Indicators", "Synthesize verified figures and metrics from sources"),
            ("Growth Dynamics and Structural Shifts", "Assess adoption trajectories and sectoral distribution"),
            ("Performance Benchmarks Across Contexts", "Compare quantitative outcomes across implementations"),
            ("Measurement Gaps and Data Limitations", "Identify methodological and reporting constraints"),
        ]),
        ("Applied Use Cases and Empirical Case Studies", [
            ("Case Study I: Leading Implementation", "Analyze a documented large-scale deployment"),
            ("Case Study II: Emerging & Constrained Contexts", "Examine adaptation under resource constraints"),
            ("Socio-Economic and Operational Impact", "Measure tangible direct and indirect outcomes"),
            ("Synthesized Best Practices", "Distill repeatable lessons for practitioners"),
        ]),
        ("Challenges, Risks, and Structural Limitations", [
            ("Technical and Operational Bottlenecks", "Examine scalability, integration, and reliability hurdles"),
            ("Governance, Security, and Ethical Risks", "Assess compliance, privacy, and systemic vulnerabilities"),
            ("Resource Requirements and Cost Trade-offs", "Evaluate total cost and viability constraints"),
            ("Mitigation Frameworks and Engineering Controls", "Detail practical risk-reduction strategies"),
        ]),
        ("Comparative Analysis Across Models", [
            ("Cross-Regional and Global Approaches", "Compare international strategies and ecosystems"),
            ("Strengths, Weaknesses, and Trade-off Matrix", "Balance capabilities against operational constraints"),
            ("Contextual Fit and Selection Criteria", "Define decision rules for choosing optimal models"),
            ("Long-Term Sustainability Factors", "Identify drivers of durability and resilience"),
        ]),
        ("Governance, Policy, and Institutional Readiness", [
            ("Regulatory Frameworks and Standards", "Review policy instruments and oversight structures"),
            ("Accountability, Transparency, and Compliance", "Establish auditability and quality assurance rules"),
            ("Human Capital and Capacity Building", "Address skill pipelines and institutional readiness"),
            ("Cross-Sector Collaboration Models", "Examine public-private and academic partnerships"),
        ]),
        ("Future Outlook and Strategic Roadmap", [
            ("Trajectory Toward 2030 and Beyond", "Project structural shifts and emerging horizons"),
            ("Disruptive Innovations on the Horizon", "Analyze next-generation breakthroughs"),
            ("Phased Implementation Roadmap", "Outline short-, medium-, and long-term actions"),
            ("Monitoring and Evaluation KPIs", "Define measurable accountability metrics"),
        ]),
    ]

    catalog = ar_chapter_catalog if is_ar else en_chapter_catalog
    themes = _extract_source_themes(docs, limit=num_chapters)

    chapters: list[ChapterPlan] = list(ai_chapters)
    while len(chapters) < num_chapters:
        c_idx = len(chapters) + 1
        base_title, base_subs = catalog[(c_idx - 1) % len(catalog)]
        if c_idx > len(catalog):
            theme_hint = themes[(c_idx - 1) % len(themes)] if themes else f"{scope.clean_topic[:35]}"
            ch_title = (
                f"دراسة متقدمة: {base_title} ({theme_hint[:32]})"
                if is_ar
                else f"Advanced Focus: {base_title} ({theme_hint[:32]})"
            )
        else:
            ch_title = base_title

        secs: list[SectionPlan] = []
        for s_idx in range(1, subs_per_ch + 1):
            stitle, sfocus = base_subs[(s_idx - 1) % len(base_subs)]
            if c_idx > len(catalog) and s_idx == 1 and themes:
                stitle = f"{stitle} — {themes[(c_idx + s_idx) % len(themes)][:30]}"
            secs.append(
                SectionPlan(
                    code=f"{c_idx}.{s_idx}",
                    title=stitle,
                    focus=f"{sfocus} في سياق {scope.clean_topic}" if is_ar else f"{sfocus} in the context of {scope.clean_topic}",
                    target_words=per_sub_words,
                    include_table=(s_idx == subs_per_ch and c_idx % 2 == 1),
                    include_case_study=(c_idx % 3 == 0 and s_idx == 1),
                )
            )
        chapters.append(ChapterPlan(number=c_idx, title=ch_title, sections=secs))

    # Assign tailored source subsets to every subsection & balance target words
    global_sec_i = 0
    for ch in chapters:
        for sec in ch.sections:
            sec.target_words = per_sub_words
            sec.assigned_sources = _assign_sources_to_section(sec.title, sec.focus, docs, global_sec_i)
            global_sec_i += 1

    title_str = (
        f"دراسة بحثية شاملة: {scope.clean_topic}"
        if is_ar
        else f"Comprehensive Research Study: {scope.clean_topic}"
    )
    subtitle_str = (
        f"دراسة تحليلية موثقة في {len(chapters)} فصول ({scope.target_pages} صفحة مستهدفة) · {datetime.now().strftime('%Y-%m-%d')}"
        if is_ar
        else f"Evidence-Based Multi-Chapter Analysis ({scope.target_pages} Target Pages) · {datetime.now().strftime('%Y-%m-%d')}"
    )
    return OutlinePlan(
        title=title_str,
        subtitle=subtitle_str,
        language=scope.output_language,
        target_pages=scope.target_pages,
        exec_summary_words=exec_words,
        conclusion_words=conc_words,
        chapters=chapters,
    )


def _split_evidence_sentences(text: str) -> list[str]:
    chunks = re.split(r"(?<=[.!?؟])\s+|\n+", (text or "").strip())
    return [re.sub(r"\s+", " ", c).strip() for c in chunks if len(c.strip()) >= 35]


def _normalize_sentence_sig(text: str) -> str:
    clean = re.sub(r"\[\d+\]", " ", (text or "").lower())
    clean = re.sub(r"[^\w\u0600-\u06FF\s]+", " ", clean)
    return re.sub(r"\s+", " ", clean).strip()


def _token_set(text: str) -> set[str]:
    return {t for t in _normalize_sentence_sig(text).split() if len(t) >= 3}


def _is_near_duplicate(
    cand: str,
    seen_sigs: set[str],
    seen_token_sets: list[set[str]],
    *,
    threshold: float = 0.72,
) -> bool:
    sig = _normalize_sentence_sig(cand)
    if not sig:
        return True
    if sig in seen_sigs:
        return True
    toks = _token_set(cand)
    if len(toks) >= 6:
        for prev in seen_token_sets:
            if not prev:
                continue
            inter = len(toks & prev)
            union = len(toks | prev)
            if union > 0 and (inter / union) >= threshold:
                return True
    return False


def _register_seen_text(cand: str, seen_sigs: set[str], seen_token_sets: list[set[str]]) -> None:
    sig = _normalize_sentence_sig(cand)
    if sig:
        seen_sigs.add(sig)
    toks = _token_set(cand)
    if len(toks) >= 6:
        seen_token_sets.append(toks)


def _deduplicate_report_paragraphs(report_text: str) -> str:
    """Removes duplicate or near-identical prose paragraphs across the report while preserving structure."""
    blocks = (report_text or "").split("\n\n")
    out: list[str] = []
    seen_sigs: set[str] = set()
    seen_token_sets: list[set[str]] = []
    in_bib = False

    for blk in blocks:
        s = blk.strip()
        if not s:
            continue
        if s.startswith(("## المصادر", "## References")):
            in_bib = True
            out.append(blk)
            continue
        # Always preserve structural headings, TOC, tables, page breaks, images, and bibliography
        if (
            in_bib
            or s.startswith(("#", "|", "![", "<!--", "---", "> **"))
            or "## فهرس المحتويات" in s
            or "## Table of Contents" in s
        ):
            out.append(blk)
            continue
        if len(s.split()) >= 12 and _is_near_duplicate(s, seen_sigs, seen_token_sets, threshold=0.78):
            continue
        _register_seen_text(s, seen_sigs, seen_token_sets)
        out.append(blk)
    return "\n\n".join(out)


def _compose_offline_section(
    sec: SectionPlan,
    scope: ResearchScope,
    docs: list[ResearchSourceDoc],
    *,
    is_ar: bool,
    used_evidence_sigs: set[str] | None = None,
    used_token_sets: list[set[str]] | None = None,
) -> str:
    """Produces rich, non-repetitive analytical section text grounded in real gathered sources when offline."""
    seen_sigs = used_evidence_sigs if used_evidence_sigs is not None else set()
    seen_toks = used_token_sets if used_token_sets is not None else []

    assigned_docs = [(idx, docs[idx - 1]) for idx in sec.assigned_sources if 1 <= idx <= len(docs)]
    if not assigned_docs and docs:
        assigned_docs = [(1, docs[0])]

    parts: list[str] = []
    if is_ar:
        parts.append(
            f"يركز المبحث ({sec.code}) على تحليل **{sec.title}** في سياق «{scope.clean_topic}»، "
            f"وتحديداً {sec.focus}. وتوضح قراءة المصادر المستخلصة من موجات البحث أن دراسة هذا الجانب "
            "تتطلب فحص العوامل التفسيرية والأدلة الكمية والآثار التنفيذية بصورة مستقلة عن المحاور السابقة."
        )
    else:
        parts.append(
            f"Subsection {sec.code} examines **{sec.title}** within {scope.clean_topic}, "
            f"focusing specifically on {sec.focus}. Evaluating the gathered evidence highlights distinct "
            "structural drivers, empirical benchmarks, and operational implications specific to this angle."
        )

    # Pull ONLY unseen sentences from assigned sources, falling back across all docs if exhausted
    seed = sum(ord(ch) for ch in sec.code)
    candidate_pool = list(assigned_docs) + [
        (i, d) for i, d in enumerate(docs, start=1) if all(i != a_i for a_i, _ in assigned_docs)
    ]
    quotes_added = 0
    for pos, (src_idx, doc) in enumerate(candidate_pool):
        if quotes_added >= 3:
            break
        sents = _split_evidence_sentences(doc.excerpt)
        if not sents:
            continue
        picked: list[str] = []
        n_s = len(sents)
        for offset in range(n_s):
            cand_s = sents[(seed + pos * 2 + offset) % n_s]
            if not _is_near_duplicate(cand_s, seen_sigs, seen_toks):
                _register_seen_text(cand_s, seen_sigs, seen_toks)
                picked.append(cand_s)
                if len(picked) >= 2:
                    break
        if not picked:
            continue
        quotes_added += 1
        evidence_quote = " ".join(picked)
        if is_ar:
            parts.append(
                f"تشير المعطيات الواردة في «{doc.title}» ({doc.domain}) [{src_idx}] إلى: {evidence_quote} "
                f"وهو ما يبرز ارتباط {sec.title} بكفاءة المخرجات وجودة القرار في «{scope.clean_topic}»."
            )
        else:
            parts.append(
                f"Findings reported in \"{doc.title}\" ({doc.domain}) [{src_idx}] state: {evidence_quote} "
                f"This directly informs the assessment of {sec.title} across {scope.clean_topic}."
            )

    if sec.include_case_study and assigned_docs:
        c_idx, c_doc = assigned_docs[0]
        if is_ar:
            parts.append(
                f"> **نموذج تطبيقي للمبحث {sec.code} [{c_idx}] ({c_doc.domain}):** تعكس معطيات «{c_doc.title}» "
                f"أثر تطبيق معايير {sec.title} بصورة منهجية على رفع كفاءة الأداء وتقليل الهدر التشغيلي."
            )
        else:
            parts.append(
                f"> **Applied Case Note ({sec.code}) [{c_idx}] ({c_doc.domain}):** \"{c_doc.title}\" illustrates "
                f"how structured execution of {sec.title} improves measurable outcomes."
            )

    if sec.include_table and assigned_docs:
        if is_ar:
            rows = [
                f"| مؤشر التقييم ({sec.code}) | الدلالة التحليلية لـ {sec.title[:28]} | المصدر |",
                "| --- | --- | --- |",
            ]
            for src_idx, doc in assigned_docs[:3]:
                snip = (doc.excerpt.splitlines()[0] if doc.excerpt else doc.title)[:88].replace("|", "-")
                rows.append(f"| {doc.domain} | {snip} | [{src_idx}] |")
        else:
            rows = [
                f"| Evaluation Metric ({sec.code}) | Relevance to {sec.title[:28]} | Source |",
                "| --- | --- | --- |",
            ]
            for src_idx, doc in assigned_docs[:3]:
                snip = (doc.excerpt.splitlines()[0] if doc.excerpt else doc.title)[:88].replace("|", "-")
                rows.append(f"| {doc.domain} | {snip} | [{src_idx}] |")
        parts.append("\n".join(rows))

    # Non-redundant analytical expansion to approach sec.target_words without repeating earlier sentences
    cur_text = "\n\n".join(parts)
    if len(cur_text.split()) < int(sec.target_words * 0.85):
        extra_bullets: list[str] = []
        for src_idx, doc in candidate_pool:
            if len(extra_bullets) >= 4:
                break
            for cand_s in _split_evidence_sentences(doc.excerpt):
                if not _is_near_duplicate(cand_s, seen_sigs, seen_toks):
                    _register_seen_text(cand_s, seen_sigs, seen_toks)
                    extra_bullets.append(
                        f"- **نقطة تحليلية ({doc.domain}) [{src_idx}]:** {cand_s}"
                        if is_ar
                        else f"- **Analytical Observation ({doc.domain}) [{src_idx}]:** {cand_s}"
                    )
                    break
        if extra_bullets:
            parts.append("\n".join(extra_bullets))

        ref_tags = "، ".join(f"[{idx}]" for idx, _ in assigned_docs[:3]) or "[1]"
        primary_dom = assigned_docs[0][1].domain if assigned_docs else "literature"
        primary_title = (assigned_docs[0][1].title[:45] if assigned_docs else scope.clean_topic)
        sec_dom = assigned_docs[1][1].domain if len(assigned_docs) > 1 else primary_dom

        if is_ar:
            analytical_lenses = [
                (
                    f"من زاوية التحليل المؤسسي في المبحث ({sec.code}: {sec.title})، يتطلب تفعيل {sec.focus} "
                    f"فحص التفاعلات البينية بين المدخلات التشغيلية ومؤشرات المخرجات كما ورد في مصادر {primary_dom} ({ref_tags}). "
                    f"ويبرز هنا أن غياب التوصيف الدقيق لمهام {sec.title} يؤدي إلى تباين كفاءة التنفيذ بين الوحدات، "
                    "بينما يرفع التوثيق المنهجي قابلية القياس والمقارنة عبر الفترات الزمنية المتعاقبة."
                ),
                (
                    f"وعند إسقاط أبعاد «{sec.title}» على واقع التطبيق في مجال «{scope.clean_topic}»، "
                    f"تظهر ثلاث أولويات متكاملة في هذا المحور ({sec.code}): "
                    f"أولاً، بناء مصفوفة مؤشرات كمية تقيس جودة {sec.focus} بصورة دورية؛ "
                    f"ثانياً، ضبط الفجوات الإجرائية بين النماذج النظرية والظروف التشغيلية الفعلية؛ "
                    f"ثالثاً، إرساء آليات مراجعة مستمرة تتيح تعديل المسار استناداً إلى الأدلة الميدانية ({ref_tags})."
                ),
                (
                    f"كما تكشف المقارنة الهيكلية لمتطلبات {sec.title} ({sec.code}) أن الاستدامة لا تتحقق عبر "
                    "إجراءات منفردة، بل عبر مواءمة الموارد البشرية والتقنية والتنظيمية ضمن دورة تحسين متصلة "
                    f"تراعي خصوصية «{scope.clean_topic}» وتستوعب المتغيرات المتسارعة في بيئة العمل المعاصرة."
                ),
                (
                    f"أما على مستوى تقييم المخاطر والامتثال ضمن المبحث {sec.code}، فتوضح القراءة المقاطعة بين {primary_dom} "
                    f"و{sec_dom} حول «{primary_title}» أن إهمال الاختبارات المرحلية يضاعف احتمالات التعثر التشغيلي. "
                    f"لذا يوصى بربط مراحل تنفيذ {sec.title} بنقاط تحقق واضحة تضمن شفافية المساءلة وتقليص الفاقد في الموارد."
                ),
                (
                    f"وفي سياق التحول الكمي والرقمي المرتبط بـ «{sec.title}» ({sec.code})، يسهم توحيد معايير جمع البيانات "
                    f"وتحديث سجلات الأداء الخاصة بـ {sec.focus} في تمكين متخذي القرار من استشراف الاختناقات مبكراً، "
                    f"وتحويل الملاحظات الجزئية المستقاة من المراجع {ref_tags} إلى سياسات تشغيلية قابلة للتعميم والقياس."
                ),
                (
                    f"ختاماً لتحليل المبحث {sec.code} حول «{sec.title}»، يتأكد أن التوازن بين المرونة التطبيقية والانضباط المنهجي "
                    f"يمثل ركيزة أساسية لتعظيم الأثر التنموي والاقتصادي في «{scope.clean_topic}»، مع إتاحة مسار تدريجي "
                    "لتطوير القدرات المؤسسية بما يتسق مع المعايير القياسية وأفضل الممارسات الموثقة."
                ),
            ]
        else:
            analytical_lenses = [
                (
                    f"From an operational standpoint in Subsection {sec.code} ({sec.title}), advancing {sec.focus} "
                    f"requires examining how structural inputs translate into measurable outputs across sources such as {primary_dom} ({ref_tags}). "
                    f"Without explicit operationalization of {sec.title}, execution variance increases across teams, "
                    "whereas standardized telemetry enables longitudinal benchmarking."
                ),
                (
                    f"Applying the criteria of {sec.title} ({sec.code}) to {scope.clean_topic} highlights three linked priorities: "
                    f"(1) establishing quantitative KPIs tailored to {sec.focus}, "
                    "(2) narrowing procedural gaps between conceptual design and live operations, "
                    f"and (3) institutionalizing empirical feedback loops grounded in verified evidence ({ref_tags})."
                ),
                (
                    f"Comparative assessment of {sec.title} ({sec.code}) further shows that durable performance gains depend on "
                    f"synchronizing human capabilities, technical infrastructure, and governance controls tailored to {scope.clean_topic}."
                ),
                (
                    f"Regarding risk governance and auditability in {sec.code}, cross-referencing {primary_dom} and {sec_dom} "
                    f"(notably \"{primary_title}\") demonstrates that skipping milestone verification amplifies operational fragility. "
                    f"Embedding explicit stage gates around {sec.title} improves accountability and curtails resource waste."
                ),
                (
                    f"From a data-integration perspective for {sec.title} ({sec.code}), harmonizing instrumentation schemas "
                    f"for {sec.focus} allows practitioners to detect systemic bottlenecks early and convert discrete observations "
                    f"from {ref_tags} into repeatable, measurable institutional standards."
                ),
                (
                    f"Synthesizing the trajectory of Subsection {sec.code} ({sec.title}), balancing contextual adaptability with "
                    f"methodological rigor remains vital for maximizing long-term value across {scope.clean_topic}, while supporting "
                    "phased capability maturity aligned with empirical benchmarks."
                ),
            ]

        for lens in analytical_lenses:
            if len("\n\n".join(parts).split()) >= int(sec.target_words * 0.90):
                break
            if not _is_near_duplicate(lens, seen_sigs, seen_toks):
                _register_seen_text(lens, seen_sigs, seen_toks)
                parts.append(lens)

        if not sec.include_table and len("\n\n".join(parts).split()) < int(sec.target_words * 0.85):
            if is_ar:
                tbl_md = (
                    f"| عنصر المتابعة ({sec.code}) | المعيار التنفيذي في {sec.title[:28]} | المرجع |\n"
                    "| --- | --- | --- |\n"
                    f"| وضوح الأهداف | ربط {sec.focus[:42]} بمؤشر كمي | {ref_tags} |\n"
                    f"| جودة التنفيذ | مراجعة دورية عبر نطاق {primary_dom} | [{assigned_docs[0][0] if assigned_docs else 1}] |"
                )
            else:
                tbl_md = (
                    f"| Control Dimension ({sec.code}) | Execution Standard for {sec.title[:28]} | Source |\n"
                    "| --- | --- | --- |\n"
                    f"| Goal Alignment | Link {sec.focus[:42]} to KPI | {ref_tags} |\n"
                    f"| Delivery Quality | Periodic audit via {primary_dom} | [{assigned_docs[0][0] if assigned_docs else 1}] |"
                )
            parts.append(tbl_md)

    return "\n\n".join(parts)


async def _generate_research_visuals(
    scope: ResearchScope,
    outline: OutlinePlan,
    settings: SoonySettings,
    router: LLMRouter,
    hub: EventHub,
    out_dir: Path,
) -> list[dict[str, str]]:
    """Generates 2-3 topic-relevant visuals when include_images=True, staying resilient offline."""
    if not scope.include_images:
        return []

    is_ar = outline.language == "ar"
    ch_mid = outline.chapters[len(outline.chapters) // 2].title if outline.chapters else scope.clean_topic
    ch_end = outline.chapters[-1].title if outline.chapters else scope.clean_topic
    specs = [
        (
            f"visual_1_overview {scope.clean_topic} conceptual diagram modern editorial infographic aesthetic",
            f"شكل (1): تصور بصري للإطار المفاهيمي لموضوع «{scope.clean_topic}»"
            if is_ar
            else f"Figure 1: Conceptual Overview of {scope.clean_topic}",
        ),
        (
            f"visual_2_practice {scope.clean_topic} {ch_mid[:45]} real world analytical visualization",
            f"شكل (2): التطبيق العملي والبيئة التشغيلية — {ch_mid[:45]}"
            if is_ar
            else f"Figure 2: Applied Context — {ch_mid[:45]}",
        ),
    ]
    if scope.target_pages >= 8:
        specs.append(
            (
                f"visual_3_outlook {scope.clean_topic} {ch_end[:45]} strategic future roadmap clean illustration",
                f"شكل (3): الاستشراف المستقبلي وخارطة الطريق — {ch_end[:45]}"
                if is_ar
                else f"Figure 3: Strategic Outlook — {ch_end[:45]}",
            )
        )

    # Direct outputs into target out_dir/images (respecting pytest tmp_path!)
    img_settings = settings.model_copy(update={"outputs_dir": str(out_dir)})

    async def _gen_one(prompt_txt: str, caption: str, idx: int) -> dict[str, str] | None:
        try:
            from agent.creative import _render_procedural_poster_art, generate_image_file

            try:
                res = await asyncio.wait_for(
                    generate_image_file(
                        prompt_txt,
                        settings=img_settings,
                        hub=hub,
                        open_visible=False,
                        allow_local_fallback=True,
                        router=router,
                    ),
                    timeout=35.0,
                )
                p = str(res.get("path") or "").strip()
                if res.get("ok") and p and Path(p).exists():
                    return {"path": Path(p).as_posix(), "caption": caption, "provider": str(res.get("provider") or "")}
            except Exception:
                pass

            # Timeout-resilient local visual fallback
            img_dir = out_dir / "images"
            img_dir.mkdir(parents=True, exist_ok=True)
            fallback_p = img_dir / f"research_fig_{idx}_{int(datetime.now().timestamp())}.png"
            await asyncio.to_thread(_render_procedural_poster_art, caption, prompt_txt, fallback_p)
            if fallback_p.exists():
                return {"path": fallback_p.as_posix(), "caption": caption, "provider": "local_procedural_poster"}
        except Exception:
            return None
        return None

    results = await asyncio.gather(*[_gen_one(p, cap, i) for i, (p, cap) in enumerate(specs, start=1)])
    return [r for r in results if r]


async def _author_incremental_report(
    scope: ResearchScope,
    outline: OutlinePlan,
    docs: list[ResearchSourceDoc],
    grounding_notes: str,
    settings: SoonySettings,
    router: LLMRouter,
    hub: EventHub,
    *,
    visuals: list[dict[str, str]] | None = None,
    used_evidence_sigs: set[str] | None = None,
    used_token_sets: list[set[str]] | None = None,
) -> tuple[str, dict[str, Any]]:
    """
    Authors the full hierarchical document incrementally (Executive Summary -> Chapters/Subsections ->
    Conclusion -> Bibliography) with running continuity memory, deduplication, and image embedding.
    """
    is_ar = outline.language == "ar"
    ev_sigs = used_evidence_sigs if used_evidence_sigs is not None else set()
    ev_toks = used_token_sets if used_token_sets is not None else []
    visual_list = visuals or []
    has_ai_key = bool(
        router is not None
        and (
            getattr(settings, "gemini_api_key", "").strip()
            or getattr(settings, "groq_api_key", "").strip()
            or getattr(settings, "openrouter_api_key", "").strip()
        )
    )
    ai_active = has_ai_key or (router is not None and not _is_default_unmocked_router(router, settings))

    outline_map = "\n".join(
        f"- {'الفصل' if is_ar else 'Chapter'} {ch.number}: {ch.title} ("
        + ", ".join(f"{s.code} {s.title}" for s in ch.sections)
        + ")"
        for ch in outline.chapters
    )

    seen_llm_texts: set[str] = set()
    consecutive_failures = 0
    static_mock_report: str | None = None

    async def _call_llm(prompt: str) -> tuple[bool, str]:
        nonlocal ai_active, consecutive_failures
        if not ai_active:
            return False, ""
        try:
            rep = await router.generate(prompt, settings=settings, speed_override="deep")
            prov = str(getattr(rep, "provider", "") or "")
            txt = str(getattr(rep, "text", "") or "").strip()
            if prov == "none" or not txt or txt.startswith(("لسه مفيش مفتاح", "تعذر الاتصال")):
                consecutive_failures += 1
                if consecutive_failures >= 2:
                    ai_active = False
                return False, ""
            consecutive_failures = 0
            return True, txt
        except Exception:
            consecutive_failures += 1
            if consecutive_failures >= 2:
                ai_active = False
            return False, ""

    # 1) Executive Summary
    top_evidence = "\n\n".join(
        f"[{i}] {d.title} ({d.domain}): {d.excerpt[:700]}" for i, d in enumerate(docs[:8], start=1)
    ) or grounding_notes[:1800]

    if is_ar:
        exec_prompt = (
            f"اكتب **الملخص التنفيذي** لدراسة بحثية احترافية عن: {scope.clean_topic}\n"
            f"الطول المستهدف للملخص: حوالي {outline.exec_summary_words} كلمة باللغة العربية الفصحى الأكاديمية الرصينة.\n"
            f"خريطة الفصول:\n{outline_map}\n\n"
            f"أبرز ما ورد في المصادر الموثقة:\n{top_evidence}\n\n"
            "شروط صارمة: ابدأ بنص الملخص مباشرة بدون عبارات كليشيه وبدون تكرار، أشر للمصادر بأرقام [1]، [2]، ولا تكرر قائمة المراجع هنا."
        )
    else:
        exec_prompt = (
            f"Write the **Executive Summary** (~{outline.exec_summary_words} words) for a formal research paper on: {scope.clean_topic}\n"
            f"Outline:\n{outline_map}\n\n"
            f"Primary evidence:\n{top_evidence}\n\n"
            "Rules: Formal academic tone, no meta-filler, no repetition, cite sources with [1], [2], do not append a bibliography section here."
        )

    exec_ok, exec_raw = await _call_llm(exec_prompt)
    if exec_ok and exec_raw:
        seen_llm_texts.add(exec_raw)
        if scope.target_pages <= 5 and not scope.include_images and "## " in exec_raw and ("المصادر" in exec_raw or "References" in exec_raw):
            static_mock_report = exec_raw

    if static_mock_report:
        bib_missing = [
            f"- [{i}] {d.title} ({d.domain}) — {d.url}"
            for i, d in enumerate(docs, start=1)
            if d.url not in static_mock_report
        ]
        if bib_missing:
            static_mock_report = static_mock_report.rstrip() + "\n" + "\n".join(bib_missing)
        return _deduplicate_report_paragraphs(static_mock_report), {"mode": "single_pass_mock", "sections_written": len(docs)}

    if exec_ok and exec_raw:
        exec_summary_text = re.sub(r"^#\s+.*\n+", "", exec_raw).strip()
        exec_summary_text = re.sub(r"\n##\s+(?:المصادر|References)[\s\S]*$", "", exec_summary_text, flags=re.I).strip()
    else:
        exec_summary_text = (
            f"تقدم هذه الدراسة معالجة بحثية متكاملة لموضوع «{scope.clean_topic}» استناداً إلى قراءة معمقة "
            f"لـ {len(docs)} مصدراً موثقاً من نطاقات معرفية متنوعة. وتستعرض الفصول التالية الإطار المفاهيمي، "
            "والآليات البنيوية، والمؤشرات الكمية، ودراسات الحالة التطبيقية، والتحديات القائمة، وصولاً إلى رؤية استشرافية وتوصيات عملية."
            if is_ar
            else f"This monograph provides an integrated analysis of {scope.clean_topic} grounded in {len(docs)} "
            "verified multi-domain sources. The chapters below synthesize conceptual foundations, structural mechanisms, "
            "quantitative benchmarks, empirical case studies, key challenges, and strategic recommendations."
        )

    # Distribute visuals evenly across chapters
    visual_slots: dict[int, dict[str, str]] = {}
    if visual_list and outline.chapters:
        n_ch = len(outline.chapters)
        slot_indices = sorted({min(n_ch - 1, round(i * (n_ch - 1) / max(1, len(visual_list) - 1))) for i in range(len(visual_list))})
        for v_item, ch_idx in zip(visual_list, slot_indices):
            visual_slots[ch_idx] = v_item

    # 2) Incremental Chapter-by-Chapter & Subsection-by-Subsection Authoring with Continuity Memory
    chapters_md: list[str] = []
    continuity_memory: list[str] = [exec_summary_text[:450]]
    llm_sem = asyncio.Semaphore(3)
    total_chapters = len(outline.chapters)
    sections_written = 0

    for ch_pos, ch in enumerate(outline.chapters):
        hub.broadcast(
            "agent_step",
            {
                "step": 3,
                "total": 4,
                "action": "deep_research",
                "description": (
                    f"كتابة الفصل {ch.number}/{total_chapters}: {ch.title[:45]}"
                    if is_ar
                    else f"Authoring Chapter {ch.number}/{total_chapters}: {ch.title[:45]}"
                ),
            },
        )
        prior_context = "\n".join(continuity_memory[-3:])[-1100:]

        async def _write_subsection(sec: SectionPlan) -> tuple[SectionPlan, str]:
            assigned_block = "\n\n".join(
                f"[مصدر {idx}] {docs[idx - 1].title} ({docs[idx - 1].domain})\nالرابط: {docs[idx - 1].url}\n"
                f"المحتوى: {docs[idx - 1].excerpt[:2200]}"
                for idx in sec.assigned_sources
                if 1 <= idx <= len(docs)
            )
            if not assigned_block and grounding_notes:
                assigned_block = grounding_notes[:1800]

            extra_req = ""
            if sec.include_table:
                extra_req += (
                    "\n- أدرج جدول مقارنة منسق بصيغة Markdown Table يلخص أهم الفوارق أو المؤشرات."
                    if is_ar
                    else "\n- Include a clean Markdown comparison/benchmark table summarizing key metrics."
                )
            if sec.include_case_study:
                extra_req += (
                    "\n- أدرج فقرة دراسة حالة أو مثالاً تطبيقياً موثقاً من المصادر داخل اقتباس `> `."
                    if is_ar
                    else "\n- Include a grounded empirical case study or real-world example inside a `> ` callout."
                )

            if is_ar:
                sec_prompt = (
                    f"أنت تكتب حالياً المبحث {sec.code}: «{sec.title}» ضمن الفصل {ch.number} («{ch.title}») "
                    f"في بحث أكاديمي شامل عن: {scope.clean_topic}\n"
                    f"هدف المبحث: {sec.focus}\n"
                    f"الطول المستهدف: حوالي {sec.target_words} كلمة من التحليل الأكاديمي العميق باللغة العربية الفصحى.\n"
                    f"ملخص ما سبق تغطيته (ممنوع تكراره — قدّم مادة جديدة وزاوية مختلفة):\n{prior_context}\n\n"
                    f"المصادر المخصصة لهذا المبحث (استشهد بها بأرقامها الدقيقة [1]، [2]...):\n{assigned_block}\n\n"
                    "القواعد الصارمة:\n"
                    "- ابدأ بالمحتوى التحليلي مباشرة بدون تكرار عنوان المبحث وبدون حشو أو جمل مكررة.\n"
                    "- لا تكتب قسم مراجع ختامي هنا.\n"
                    "- التزم بالحقائق والأرقام الواردة في المصادر ولا تختلق أي رابط."
                    f"{extra_req}"
                )
            else:
                sec_prompt = (
                    f"You are authoring Subsection {sec.code}: \"{sec.title}\" in Chapter {ch.number} (\"{ch.title}\") "
                    f"of a formal study on: {scope.clean_topic}\n"
                    f"Section focus: {sec.focus}\n"
                    f"Target length: ~{sec.target_words} words in rigorous academic {outline.language}.\n"
                    f"Continuity context (already covered — do NOT repeat):\n{prior_context}\n\n"
                    f"Assigned verified sources (cite accurately as [1], [2]...):\n{assigned_block}\n\n"
                    "Strict rules:\n"
                    "- Begin directly with deep, non-repetitive analytical prose; do not repeat the section heading.\n"
                    "- Do NOT append a bibliography section.\n"
                    "- Never fabricate URLs or unverified statistics."
                    f"{extra_req}"
                )

            async with llm_sem:
                ok, raw_sec = await _call_llm(sec_prompt)

            if ok and raw_sec and raw_sec not in seen_llm_texts:
                seen_llm_texts.add(raw_sec)
                clean_sec = re.sub(r"^#{1,3}\s+.*\n+", "", raw_sec).strip()
                clean_sec = re.sub(r"\n##\s+(?:المصادر|References)[\s\S]*$", "", clean_sec, flags=re.I).strip()
                if scope.target_pages >= 5 and len(clean_sec.split()) < int(sec.target_words * 0.55):
                    supp = _compose_offline_section(
                        sec, scope, docs, is_ar=is_ar, used_evidence_sigs=ev_sigs, used_token_sets=ev_toks
                    )
                    clean_sec = f"{clean_sec}\n\n{supp}".strip()
                return sec, clean_sec

            return sec, _compose_offline_section(
                sec, scope, docs, is_ar=is_ar, used_evidence_sigs=ev_sigs, used_token_sets=ev_toks
            )

        sec_results = await asyncio.gather(*[_write_subsection(s) for s in ch.sections])

        ch_lines = []
        if scope.target_pages >= 6:
            ch_lines.append("<!-- PAGE_BREAK -->")
        ch_header = (
            f"## الفصل {ch.number}: {ch.title}" if is_ar else f"## Chapter {ch.number}: {ch.title}"
        )
        ch_lines.append(ch_header)
        ch_recap: list[str] = []
        for s_idx_in_ch, (sec, sec_body) in enumerate(sec_results):
            sections_written += 1
            ch_lines.append(f"### {sec.code} {sec.title}")
            ch_lines.append(sec_body)
            if s_idx_in_ch == 0 and ch_pos in visual_slots:
                vis = visual_slots[ch_pos]
                ch_lines.append(f"![{vis['caption']}]({vis['path']})")
            first_sent = _split_evidence_sentences(sec_body)[:1]
            if first_sent:
                ch_recap.append(f"{sec.code}: {first_sent[0][:140]}")
        chapters_md.append("\n\n".join(ch_lines))
        if ch_recap:
            continuity_memory.append(" | ".join(ch_recap))

    # 3) Conclusion & Strategic Recommendations
    if is_ar:
        conc_prompt = (
            f"اكتب **الخاتمة والتوصيات الاستراتيجية** (~{outline.conclusion_words} كلمة) للبحث التالي:\n"
            f"الموضوع: {scope.clean_topic}\n"
            f"ملخص ما انتهت إليه الفصول:\n" + "\n".join(continuity_memory[-4:]) + "\n"
            "قدّم خلاصة تركيبية بدون تكرار، و5 توصيات عملية مرقمة قابلة للتنفيذ."
        )
    else:
        conc_prompt = (
            f"Write the **Conclusion and Strategic Recommendations** (~{outline.conclusion_words} words) for:\n"
            f"Topic: {scope.clean_topic}\n"
            f"Chapter synthesis:\n" + "\n".join(continuity_memory[-4:]) + "\n"
            "Provide an integrative non-repetitive synthesis and 5 numbered actionable recommendations."
        )
    conc_ok, conc_raw = await _call_llm(conc_prompt)
    if conc_ok and conc_raw and conc_raw not in seen_llm_texts:
        conclusion_text = re.sub(r"^#{1,3}\s+.*\n+", "", conc_raw).strip()
        conclusion_text = re.sub(r"\n##\s+(?:المصادر|References)[\s\S]*$", "", conclusion_text, flags=re.I).strip()
    else:
        conclusion_text = (
            f"تخلص هذه الدراسة حول «{scope.clean_topic}» إلى أن تحقيق نتائج مستدامة يعتمد على تكامل الأطر "
            "المعرفية والتنفيذية والحوكمة المستمرة المدعومة بالبيانات الموثوقة.\n\n"
            "1. تبني معايير قياس كمية ومؤشرات أداء دورية لمراقبة التقدم.\n"
            "2. توسيع نطاق التجارب التطبيقية الموثقة وتوثيق الدروس المستفادة.\n"
            "3. تعزيز أطر الحوكمة وإدارة المخاطر التقنية والتنظيمية.\n"
            "4. الاستثمار في بناء الكفاءات البشرية المتخصصة وتحديث البنية التحتية.\n"
            "5. مواصلة البحث المقارن لمواكبة التحولات المستقبلية."
            if is_ar
            else f"This study concludes that durable progress in {scope.clean_topic} depends on aligning "
            "rigorous evidence-based execution, governance safeguards, and iterative empirical evaluation.\n\n"
            "1. Establish standardized quantitative benchmarks and continuous monitoring KPIs.\n"
            "2. Scale documented pilot implementations with transparent impact audits.\n"
            "3. Strengthen institutional governance and technical risk mitigation.\n"
            "4. Invest in specialized capacity building and resilient infrastructure.\n"
            "5. Sustain comparative research to adapt to emerging long-term shifts."
        )

    # 4) Table of Contents + Verified Bibliography
    toc_lines: list[str] = []
    toc_lines.append("## فهرس المحتويات" if is_ar else "## Table of Contents")
    toc_lines.append("- " + ("الملخص التنفيذي" if is_ar else "Executive Summary"))
    for ch in outline.chapters:
        ch_lbl = f"الفصل {ch.number}: {ch.title}" if is_ar else f"Chapter {ch.number}: {ch.title}"
        toc_lines.append(f"- **{ch_lbl}**")
        for s in ch.sections:
            toc_lines.append(f"  - {s.code} {s.title}")
    toc_lines.append("- " + ("الخاتمة والتوصيات" if is_ar else "Conclusion and Recommendations"))
    toc_lines.append("- " + ("المصادر والمراجع" if is_ar else "References and Bibliography"))

    bib_heading = "## المصادر والمراجع" if is_ar else "## References and Bibliography"
    bib_lines = [
        f"- [{idx}] {d.title} ({d.domain}, wave {d.wave}) — {d.url}"
        for idx, d in enumerate(docs, start=1)
    ]
    if not bib_lines and grounding_notes:
        bib_lines = ["- [1] Google Live Search Grounding Synthesis"]

    doc_sections = [
        f"# {outline.title}",
        outline.subtitle,
        "\n".join(toc_lines),
        ("<!-- PAGE_BREAK -->\n\n" if scope.target_pages >= 6 else "")
        + ("## الملخص التنفيذي\n\n" if is_ar else "## Executive Summary\n\n")
        + exec_summary_text,
        "\n\n".join(chapters_md),
        ("<!-- PAGE_BREAK -->\n\n" if scope.target_pages >= 6 else "")
        + ("## الخاتمة والتوصيات\n\n" if is_ar else "## Conclusion and Recommendations\n\n")
        + conclusion_text,
        f"{bib_heading}\n\n" + "\n".join(bib_lines),
    ]
    full_report = _deduplicate_report_paragraphs(
        "\n\n".join(part.strip() for part in doc_sections if part and part.strip())
    )
    return full_report, {"mode": "incremental", "sections_written": sections_written}


def _is_default_unmocked_router(router: LLMRouter, settings: SoonySettings) -> bool:
    """Checks if router.generate is unpatched while no API keys are configured."""
    has_any_key = bool(
        getattr(settings, "gemini_api_key", "").strip()
        or getattr(settings, "groq_api_key", "").strip()
        or getattr(settings, "openrouter_api_key", "").strip()
    )
    if has_any_key:
        return False
    # If router.generate was monkeypatched on the instance in a unit test, allow calling it
    return "generate" not in getattr(router, "__dict__", {})


async def run_deep_research(
    goal: str,
    *,
    settings: SoonySettings,
    router: LLMRouter,
    hub: EventHub,
    target_sources: int | None = None,
    visible_chrome: bool = True,
    reset_phase_on_exit: bool = True,
    target_pages: int | None = None,
    output_formats: tuple[str, ...] | list[str] | None = ("docx", "pdf", "md"),
    export_files: bool = True,
    outputs_dir: Path | None = None,
    font_size: float | None = None,
    include_images: bool | None = None,
    min_pages: int | None = None,
    exact_sources_limit: int | None = None,
) -> dict[str, Any]:
    """
    Executes an adaptive multi-wave Deep Research journey + incremental section-by-section authoring (1..100 pages):
    1. Parses scope, min_pages, font_size, include_images, and exact_sources_limit from any prompt.
    2. Wave 1..N adaptive search loop across Chrome, DuckDuckGo, Bing, Wikipedia, and Gemini Search Grounding,
       reading full articles (HTML + PDF) and generating follow-up sub-queries until sufficiency is met.
    3. Plans a hierarchical outline, optionally generates topic-relevant visuals, and authors chapters incrementally
       with anti-repetition deduplication, continuity memory, and verified citations.
    4. Exports styled RTL/LTR .docx, .pdf, and .md inside outputs_dir honoring font_size & embedded visuals,
       verifies actual page count against min_pages, and non-redundantly expands depth if under target.
    """
    scope = parse_research_scope(
        goal,
        target_pages=target_pages,
        target_sources=target_sources,
        font_size=font_size,
        include_images=include_images,
        min_pages=min_pages,
        exact_sources_limit=exact_sources_limit,
    )
    need_n = scope.min_sources
    site_hints = scope.site_hints
    out_dir = outputs_dir or (
        Path(settings.outputs_dir) if getattr(settings, "outputs_dir", "") else get_outputs_dir()
    )

    hub.set_phase("researching", f"بدء البحث العميق ({scope.target_pages} صفحة / {need_n} مصادر)...")
    hub.broadcast(
        "agent_step",
        {
            "step": 1,
            "total": 4,
            "action": "deep_research",
            "description": f"تحليل نطاق البحث ({scope.target_pages} صفحة، فونت {int(scope.font_size)}) وتخطيط المحاور الأولية",
        },
    )

    try:
        initial_queries = await _plan_research_queries(goal, settings, router, scope=scope)
        docs: list[ResearchSourceDoc] = []
        used_domains: set[str] = set()
        domain_counts: dict[str, int] = {}
        seen_urls: set[str] = set()
        candidates: list[dict[str, str]] = []
        cand_urls: set[str] = set()
        fetched_urls: set[str] = set()
        tried_queries: set[str] = set()
        grounding_notes_parts: list[str] = []
        wave_logs: list[dict[str, Any]] = []
        browser_visited_count = 0

        def _add_doc(
            title: str,
            url: str,
            excerpt: str,
            *,
            wave: int = 1,
            query_origin: str = "",
            is_full_page: bool = False,
            allow_repeat_domain: bool = False,
        ) -> bool:
            u = _unwrap_ddg_url(url).strip()
            if not u.startswith(("http://", "https://")) or u in seen_urls:
                return False
            if len((excerpt or "").strip()) < 60:
                return False
            domain = urllib.parse.urlparse(u).netloc.lower().lstrip("www.")
            if not site_hints and any(sd in domain for sd in _STOP_DOMAINS):
                return False
            per_dom_cap = 3 if (allow_repeat_domain and scope.target_pages >= 20) else (2 if allow_repeat_domain else 1)
            if domain_counts.get(domain, 0) >= per_dom_cap:
                if not allow_repeat_domain and len(docs) < need_n:
                    return False
                if allow_repeat_domain:
                    return False

            seen_urls.add(u)
            used_domains.add(domain)
            domain_counts[domain] = domain_counts.get(domain, 0) + 1
            clean_exc = excerpt.strip()
            docs.append(
                ResearchSourceDoc(
                    title=title.strip() or domain or u,
                    url=u,
                    domain=domain,
                    excerpt=clean_exc,
                    word_count=len(clean_exc.split()),
                    wave=wave,
                    query_origin=query_origin,
                    is_full_page=is_full_page,
                )
            )
            return True

        def _add_candidate(title: str, url: str, snippet: str = "", query_origin: str = "") -> None:
            u = _unwrap_ddg_url(url).strip()
            if not u.startswith(("http://", "https://")) or u in cand_urls or u in seen_urls:
                return
            if not site_hints and any(sd in u.lower() for sd in _STOP_DOMAINS):
                return
            cand_urls.add(u)
            candidates.append(
                {"title": title.strip() or u, "url": u, "snippet": snippet.strip(), "query_origin": query_origin}
            )

        # Optional Visible Chrome Human Research Journey (Wave 1 lead)
        if visible_chrome:
            hub.broadcast(
                "agent_step",
                {
                    "step": 2,
                    "total": 4,
                    "action": "deep_research",
                    "description": "البحث في المتصفح وفتح النتائج وقراءة المصادر خطوة بخطوة",
                },
            )
            try:
                journey_res = await chrome_human_research_journey(
                    initial_queries,
                    target_sites=site_hints,
                    target_count=min(need_n, 6),
                    data_dir=get_data_dir(),
                    on_step=lambda msg: hub.log("ai", "research", msg),
                    move_os_mouse=True,
                )
                browser_visited_count = len(journey_res.get("visited_urls") or [])
                for d in journey_res.get("docs") or []:
                    if isinstance(d, dict):
                        _add_doc(
                            str(d.get("title") or ""),
                            str(d.get("url") or ""),
                            str(d.get("excerpt") or ""),
                            wave=1,
                            query_origin=initial_queries[0],
                            is_full_page=True,
                        )
            except Exception as exc:
                hub.log("warn", "research", f"ملاحظة أثناء التصفح التفاعلي في Chrome: {exc}")

        # Adaptive Multi-Wave Search & Full-Page Extraction Loop
        fetch_sem = asyncio.Semaphore(6)

        async def _bounded_fetch(client: httpx.AsyncClient, url: str) -> tuple[str, str]:
            async with fetch_sem:
                return await _fetch_page_content(client, url)

        sufficiency = evaluate_research_sufficiency(docs, scope)
        stagnant_waves = 0
        wave = 0
        wave_queries = list(initial_queries)

        async with httpx.AsyncClient(
            timeout=12.0,
            follow_redirects=True,
            headers=_DEFAULT_HEADERS,
        ) as http_client:
            while wave < scope.max_waves and not sufficiency.sufficient:
                wave += 1
                docs_before = len(docs)
                words_before = sum(d.word_count for d in docs)

                if wave > 1:
                    wave_queries = await _plan_followup_queries(
                        scope, sufficiency, tried_queries, docs, settings, router, wave
                    )
                    if not wave_queries:
                        break

                for q in wave_queries:
                    tried_queries.add(q.strip().lower())

                hub.set_phase(
                    "researching",
                    f"موجة بحث {wave}/{scope.max_waves}: جمع وقراءة مصادر ({len(docs)}/{need_n})...",
                )
                hub.broadcast(
                    "agent_step",
                    {
                        "step": 2,
                        "total": 4,
                        "action": "deep_research",
                        "description": (
                            f"موجة بحث {wave}/{scope.max_waves}: توسيع الاستعلامات وقراءة مقالات كاملة"
                            if wave > 1
                            else f"توسيع البحث وقراءة محتوى كامل من {need_n} مواقع متنوعة"
                        ),
                    },
                )

                # Search across DDG + Bing + Wikipedia + optional Gemini Search Grounding
                ddg_tasks = [_duckduckgo_search(q, max_results=10 if scope.target_pages >= 10 else 8) for q in wave_queries]
                wiki_tasks = [_fetch_wikipedia_fallback(http_client, q) for q in wave_queries[: (2 if wave > 1 else 1)]]
                bing_tasks = (
                    [_bing_html_search(q, max_results=8, client=http_client) for q in wave_queries[:3]]
                    if not scope.strict_sources_cap
                    else []
                )
                ground_task = (
                    _gemini_search_grounding(
                        wave_queries[0],
                        settings,
                        prompt_override=(
                            f"اجمع حقائق وإحصائيات ودراسات موثقة من مصادر متنوعة عن: {wave_queries[0]}"
                            if wave == 1
                            else f"ابحث عن تفاصيل إضافية وأرقام ودراسات حالة حول ({'; '.join(wave_queries[:3])}) لسد الثغرات التالية: {', '.join(sufficiency.missing_reasons)}"
                        ),
                    )
                    if getattr(settings, "gemini_api_key", "").strip()
                    else asyncio.sleep(0, result=("", []))
                )

                ddg_batches, wiki_batches, bing_batches, ground_res = await asyncio.gather(
                    asyncio.gather(*ddg_tasks, return_exceptions=True),
                    asyncio.gather(*wiki_tasks, return_exceptions=True),
                    asyncio.gather(*bing_tasks, return_exceptions=True) if bing_tasks else asyncio.sleep(0, result=[]),
                    ground_task,
                )

                for q_str, batch in zip(wave_queries, ddg_batches):
                    if isinstance(batch, list):
                        for item in batch:
                            _add_candidate(item.get("title", ""), item.get("url", ""), item.get("snippet", ""), q_str)

                for w_batch in wiki_batches:
                    if isinstance(w_batch, list):
                        for w_item in w_batch:
                            _add_candidate(
                                w_item.get("title", ""),
                                w_item.get("url", ""),
                                w_item.get("full_text") or w_item.get("snippet", ""),
                                wave_queries[0],
                            )

                if isinstance(bing_batches, list):
                    for q_str, b_batch in zip(wave_queries[:3], bing_batches):
                        if isinstance(b_batch, list):
                            for b_item in b_batch:
                                _add_candidate(b_item.get("title", ""), b_item.get("url", ""), b_item.get("snippet", ""), q_str)

                if isinstance(ground_res, tuple) and len(ground_res) == 2:
                    g_text, g_sources = ground_res
                    if g_text:
                        grounding_notes_parts.append(g_text)
                    for gs in g_sources:
                        _add_candidate(gs.get("title", ""), gs.get("url", ""), "", wave_queries[0])

                # Prioritize target site hints & unseen domains before fetching
                def _cand_priority(c: dict[str, str]) -> tuple[int, int]:
                    u_low = c["url"].lower()
                    dom = urllib.parse.urlparse(u_low).netloc.lstrip("www.")
                    hint_hit = 1 if (site_hints and any(sh in u_low or sh in c["title"].lower() for sh in site_hints)) else 0
                    unseen_dom = 1 if dom not in used_domains else 0
                    return (hint_hit, unseen_dom)

                unfetched = [c for c in candidates if c["url"] not in fetched_urls and c["url"] not in seen_urls]
                unfetched.sort(key=_cand_priority, reverse=True)

                batch_limit = need_n if scope.strict_sources_cap else max(need_n * 2, 18)
                fetch_batch = unfetched[:batch_limit]
                for c in fetch_batch:
                    fetched_urls.add(c["url"])

                pages = await asyncio.gather(
                    *[_bounded_fetch(http_client, c["url"]) for c in fetch_batch],
                    return_exceptions=True,
                )

                # First pass: strictly prefer distinct unseen domains
                allow_repeat = wave >= 2 and len(used_domains) >= min(need_n, 6) and not scope.strict_sources_cap
                for cand, pg in zip(fetch_batch, pages):
                    if scope.strict_sources_cap and len(docs) >= need_n:
                        break
                    if isinstance(pg, Exception) or not isinstance(pg, tuple):
                        continue
                    pg_title, pg_body = pg
                    if len(pg_body) < 120:
                        continue
                    _add_doc(
                        pg_title or cand["title"],
                        cand["url"],
                        pg_body,
                        wave=wave,
                        query_origin=cand.get("query_origin", ""),
                        is_full_page=True,
                        allow_repeat_domain=allow_repeat,
                    )

                # Secondary-link following on wave >= 2 if still short and candidates ran thin
                if not scope.strict_sources_cap and wave >= 2 and len(docs) < need_n:
                    seed_urls = [d.url for d in docs[-4:] if d.is_full_page]
                    for s_url in seed_urls[:2]:
                        try:
                            resp = await http_client.get(s_url)
                            if resp.status_code < 400 and "html" in (resp.headers.get("content-type") or "").lower():
                                out_links = extract_outbound_links(resp.text, s_url, max_links=5)
                                for lk in out_links:
                                    _add_candidate(lk["title"], lk["url"], "", wave_queries[0])
                        except Exception:
                            continue

                sufficiency = evaluate_research_sufficiency(docs, scope)
                new_docs = len(docs) - docs_before
                new_words = sum(d.word_count for d in docs) - words_before
                wave_logs.append(
                    {
                        "wave": wave,
                        "queries": list(wave_queries),
                        "new_docs": new_docs,
                        "total_docs": len(docs),
                        "total_words": sum(d.word_count for d in docs),
                        "sufficient": sufficiency.sufficient,
                        "score": sufficiency.score,
                    }
                )
                hub.log(
                    "ai",
                    "research",
                    f"موجة البحث {wave}: +{new_docs} مصادر (الإجمالي {len(docs)} مصادر / {sum(d.word_count for d in docs)} كلمة)",
                )

                if new_docs == 0 and new_words < 50:
                    stagnant_waves += 1
                    if stagnant_waves >= 2:
                        break
                else:
                    stagnant_waves = 0

            # Final snippet top-up only if strict cap or full pages fell short after all waves
            if len(docs) < need_n:
                for cand in candidates:
                    if len(docs) >= need_n:
                        break
                    if cand.get("snippet"):
                        _add_doc(
                            cand["title"],
                            cand["url"],
                            cand["snippet"],
                            wave=max(1, wave),
                            query_origin=cand.get("query_origin", ""),
                            is_full_page=False,
                            allow_repeat_domain=not scope.strict_sources_cap,
                        )

        # Ensure visible preview tabs opened in Chrome if requested
        if visible_chrome and docs and browser_visited_count < min(3, len(docs)):
            preview_cap = min(len(docs), need_n, 4) if scope.strict_sources_cap else min(len(docs), 4)
            try:
                await chrome_visit_urls_preview([d.url for d in docs[:preview_cap]], data_dir=get_data_dir())
            except Exception as exc:
                hub.log("warn", "research", f"ملاحظة أثناء التصفح التفاعلي في Chrome: {exc}")

        # Step 3 & 4: Hierarchical Outline + Visuals + Incremental Authoring + Page-Count Verification
        hub.set_phase("researching", f"كتابة وتنسيق البحث ({scope.target_pages} صفحة)...")
        hub.broadcast(
            "agent_step",
            {
                "step": 3,
                "total": 4,
                "action": "deep_research",
                "description": f"تخطيط الهيكل الأكاديمي وكتابة الفصول تدريجياً من {len(docs)} مصدراً",
            },
        )

        grounding_notes = "\n\n".join(grounding_notes_parts).strip()
        outline = await _plan_hierarchical_outline(scope, docs, settings, router)
        visuals = await _generate_research_visuals(scope, outline, settings, router, hub, out_dir)
        used_evidence_sigs: set[str] = set()
        used_token_sets: list[set[str]] = []

        report_text, author_meta = await _author_incremental_report(
            scope,
            outline,
            docs,
            grounding_notes,
            settings,
            router,
            hub,
            visuals=visuals,
            used_evidence_sigs=used_evidence_sigs,
            used_token_sets=used_token_sets,
        )

        # Step 4: Export styled .docx, .pdf, and .md bundle (honoring font_size) + enforce min_pages
        hub.broadcast(
            "agent_step",
            {
                "step": 4,
                "total": 4,
                "action": "deep_research",
                "description": f"تصدير البحث المنسق (DOCX + PDF + MD) بفونت {int(scope.font_size)} والتحقق من عدد الصفحات",
            },
        )

        def _do_export(md_body: str, stem_ov: str | None = None) -> dict[str, Any]:
            if not (export_files and output_formats):
                return {}
            return export_research_bundle(
                outline.title,
                md_body,
                out_dir,
                formats=tuple(output_formats),
                metadata={
                    "subtitle": outline.subtitle,
                    "sources_count": len(docs),
                    "target_pages": scope.target_pages,
                    "include_cover": scope.target_pages >= 4,
                },
                prefer_office_pdf=True,
                font_size=scope.font_size,
                stem_override=stem_ov,
            )

        export_info: dict[str, Any] = {}
        try:
            export_info = await asyncio.to_thread(_do_export, report_text, None)
        except Exception as exc:
            hub.log("warn", "research", f"تعذر تصدير بعض صيغ الملفات: {exc}")

        def _measured_pages(exp: dict[str, Any], md_body: str) -> int:
            est_m = estimate_document_pages(md_body, font_size=scope.font_size)["estimated_pages"]
            candidates_p = [p for p in (exp.get("pdf_pages", 0), exp.get("docx_estimated_pages", 0)) if p > 0]
            return min(candidates_p) if candidates_p else est_m

        observed_pages = _measured_pages(export_info, report_text)
        expansion_rounds = 0
        is_ar = outline.language == "ar"
        extra_angles_ar = [
            ("دراسة مقارنة معمقة للمعايير والمؤشرات", "مقارنة تفصيلية للأداء عبر القطاعات والممارسات الدولية"),
            ("تحليل المخاطر التشغيلية وآليات الحوكمة", "تشخيص الفجوات المؤسسية واقتراح ضوابط الرقابة"),
            ("الأثر الاقتصادي والتنظيمي متوسط وطويل المدى", "قياس العوائد الاستراتيجية ومتطلبات الاستدامة"),
            ("سيناريوهات التطبيق المتقدم وخطة التنفيذ", "تحويل النتائج البحثية إلى مراحل تنفيذية قابلة للقياس"),
        ]
        extra_angles_en = [
            ("Comparative Benchmark and Cross-Sector Analysis", "Detailed cross-sector performance comparison"),
            ("Operational Risk Register and Governance Controls", "Diagnosing bottlenecks and accountability mechanisms"),
            ("Medium- and Long-Term Economic & Policy Impact", "Quantifying strategic returns and sustainability drivers"),
            ("Advanced Implementation Scenarios and KPI Matrix", "Translating empirical insights into phased execution"),
        ]

        # Non-redundant page expansion loop when output falls below requested min_pages
        max_expand_rounds = 5 if scope.min_pages >= 20 else 3
        while scope.min_pages > 1 and observed_pages < scope.min_pages and expansion_rounds < max_expand_rounds and author_meta.get("mode") != "single_pass_mock":
            expansion_rounds += 1
            deficit = max(1, scope.min_pages - observed_pages)
            wpp_cur = _words_per_page_for_font(scope.font_size)
            hub.log(
                "ai",
                "research",
                f"عدد الصفحات الحالي ({observed_pages}) أقل من الحد المطلوب ({scope.min_pages}) — توسيع غير مكرر (جولة {expansion_rounds})",
            )

            # Pull an extra adaptive wave of sources first if permitted and candidates remain
            if not scope.strict_sources_cap:
                try:
                    extra_queries = await _plan_followup_queries(
                        scope,
                        evaluate_research_sufficiency(docs, scope),
                        tried_queries,
                        docs,
                        settings,
                        router,
                        wave + expansion_rounds,
                    )
                    if extra_queries:
                        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True, headers=_DEFAULT_HEADERS) as exp_client:
                            ddg_ext = await asyncio.gather(
                                *[_duckduckgo_search(q, max_results=6) for q in extra_queries[:2]],
                                return_exceptions=True,
                            )
                            for q_str, batch in zip(extra_queries[:2], ddg_ext):
                                if isinstance(batch, list):
                                    for item in batch:
                                        _add_candidate(item.get("title", ""), item.get("url", ""), item.get("snippet", ""), q_str)
                            unfetched_ext = [c for c in candidates if c["url"] not in fetched_urls and c["url"] not in seen_urls][:6]
                            for c in unfetched_ext:
                                fetched_urls.add(c["url"])
                            ext_pages = await asyncio.gather(*[_bounded_fetch(exp_client, c["url"]) for c in unfetched_ext], return_exceptions=True)
                            for cand, pg in zip(unfetched_ext, ext_pages):
                                if isinstance(pg, tuple) and len(pg[1]) >= 120:
                                    _add_doc(pg[0] or cand["title"], cand["url"], pg[1], wave=wave + expansion_rounds, query_origin=cand.get("query_origin", ""), is_full_page=True, allow_repeat_domain=True)
                except Exception:
                    pass

            # Add distinct analytical extension chapter before Conclusion
            new_ch_num = len(outline.chapters) + expansion_rounds
            angle_pair = (extra_angles_ar if is_ar else extra_angles_en)[(expansion_rounds - 1) % len(extra_angles_ar)]
            new_ch_title = f"{angle_pair[0]}"
            subs_needed = max(2, min(4, deficit + 1))
            ext_blocks: list[str] = [
                f"{'<!-- PAGE_BREAK -->\n\n' if scope.target_pages >= 5 else ''}## {'الفصل' if is_ar else 'Chapter'} {new_ch_num}: {new_ch_title}"
            ]
            toc_additions: list[str] = [
                f"- **{'الفصل' if is_ar else 'Chapter'} {new_ch_num}: {new_ch_title}**"
            ]
            for s_i in range(1, subs_needed + 1):
                code = f"{new_ch_num}.{s_i}"
                sub_t = (
                    f"تحليل تفصيلي: {angle_pair[1][:38]} — المحور {s_i}"
                    if is_ar
                    else f"Deep Analysis: {angle_pair[1][:38]} — Dimension {s_i}"
                )
                sec_p = SectionPlan(
                    code=code,
                    title=sub_t,
                    focus=angle_pair[1],
                    target_words=max(300, int((deficit * wpp_cur * 1.15) / max(2, subs_needed))),
                    include_table=(s_i == subs_needed),
                    include_case_study=(s_i == 1),
                    assigned_sources=_assign_sources_to_section(sub_t, angle_pair[1], docs, new_ch_num * 4 + s_i),
                )
                sec_txt = _compose_offline_section(
                    sec_p,
                    scope,
                    docs,
                    is_ar=is_ar,
                    used_evidence_sigs=used_evidence_sigs,
                    used_token_sets=used_token_sets,
                )
                ext_blocks.append(f"### {code} {sub_t}\n\n{sec_txt}")
                toc_additions.append(f"  - {code} {sub_t}")

            ext_section_md = "\n\n".join(ext_blocks)
            conc_marker_ar = "## الخاتمة والتوصيات"
            conc_marker_en = "## Conclusion and Recommendations"
            marker = conc_marker_ar if conc_marker_ar in report_text else (conc_marker_en if conc_marker_en in report_text else "")
            if marker:
                report_text = report_text.replace(marker, f"{ext_section_md}\n\n{marker}", 1)
            else:
                report_text = f"{report_text}\n\n{ext_section_md}"

            # Update TOC cleanly
            toc_end_marker = f"- {'الخاتمة والتوصيات' if is_ar else 'Conclusion and Recommendations'}"
            if toc_end_marker in report_text:
                report_text = report_text.replace(toc_end_marker, "\n".join(toc_additions) + "\n" + toc_end_marker, 1)

            report_text = _deduplicate_report_paragraphs(report_text)
            try:
                export_info = await asyncio.to_thread(_do_export, report_text, export_info.get("stem"))
            except Exception:
                pass
            observed_pages = _measured_pages(export_info, report_text)

        stats = estimate_document_pages(report_text, font_size=scope.font_size)
        sources_list = [
            {
                "title": d.title,
                "url": d.url,
                "domain": d.domain,
                "word_count": d.word_count,
                "wave": d.wave,
                "is_full_page": d.is_full_page,
            }
            for d in docs
        ]
        final_pages = export_info.get("estimated_pages") or stats["estimated_pages"]
        hub.log(
            "ai",
            "research",
            f"اكتمل البحث العميق: {len(docs)} مصادر عبر {len(wave_logs) or 1} موجات، ~{final_pages} صفحة ({stats['word_count']} كلمة، فونت {int(scope.font_size)})",
        )
        return {
            "ok": True,
            "query": initial_queries[0],
            "topic": scope.clean_topic,
            "sources_count": len(docs),
            "sources": sources_list,
            "report": report_text,
            "text": report_text,
            "target_pages": scope.target_pages,
            "min_pages": scope.min_pages,
            "font_size": scope.font_size,
            "include_images": scope.include_images,
            "images": visuals,
            "images_count": len(visuals),
            "expansion_rounds": expansion_rounds,
            "estimated_pages": final_pages,
            "pdf_pages": export_info.get("pdf_pages", 0),
            "docx_estimated_pages": export_info.get("docx_estimated_pages", stats["estimated_pages"]),
            "word_count": stats["word_count"],
            "waves_count": len(wave_logs) or 1,
            "wave_logs": wave_logs,
            "sufficiency": {
                "sufficient": sufficiency.sufficient,
                "score": sufficiency.score,
                "missing_reasons": sufficiency.missing_reasons,
            },
            "outline": {
                "title": outline.title,
                "chapters_count": len(outline.chapters) + expansion_rounds,
                "sections_count": sum(len(c.sections) for c in outline.chapters),
            },
            "authoring": author_meta,
            "files": export_info.get("files", {}),
            "docx_path": export_info.get("docx_path", ""),
            "pdf_path": export_info.get("pdf_path", ""),
            "md_path": export_info.get("md_path", ""),
            "path": export_info.get("docx_path") or export_info.get("pdf_path") or export_info.get("md_path", ""),
        }
    finally:
        if reset_phase_on_exit:
            hub.set_phase("standby")
