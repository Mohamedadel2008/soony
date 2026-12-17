from __future__ import annotations

import asyncio
import html
import io
import json
import re
import urllib.parse
from typing import Any

import httpx
from google import genai
from google.genai import types

from config import SoonySettings
from logging_hub import EventHub
from router.llm_router import LLMRouter, _LANG_LABELS, resolve_reply_language

_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ar,en-US;q=0.9,en;q=0.8",
}

_STOP_DOMAINS = (
    "youtube.com",
    "youtu.be",
    "facebook.com",
    "instagram.com",
    "tiktok.com",
    "pinterest.",
    "twitter.com",
    "x.com",
    "linkedin.com",
)

_BOILERPLATE_LINE_RE = re.compile(
    r"^(?:"
    r"accept\s+(?:all\s+)?cookies?|manage\s+cookies?|cookie\s+(?:policy|settings|preferences)|"
    r"privacy\s+policy|terms\s+(?:of\s+use|and\s+conditions|of\s+service)|"
    r"sign\s+(?:in|up)|log\s*in|subscribe(?:\s+now)?|newsletter|"
    r"all\s+rights\s+reserved|skip\s+to\s+(?:main\s+)?content|"
    r"share\s+this\s+article|follow\s+us|advertisement|sponsored|"
    r"سياسة\s+الخصوصية|ملفات\s+تعريف\s+الارتباط|جميع\s+الحقوق\s+محفوظة|"
    r"اشترك\s+الآن|تسجيل\s+الدخول|تخطي\s+إلى\s+المحتوى"
    r")[\s.!?:]*$",
    flags=re.I,
)

_GATE_PHRASES = (
    "enable javascript and cookies",
    "checking your browser",
    "attention required! | cloudflare",
    "just a moment...",
    "verify you are human",
    "are you a robot",
    "unusual traffic from your computer",
    "before you continue to google",
    "access denied",
    "403 forbidden",
    "404 not found",
    "page not found",
    "please turn javascript on",
)


def unwrap_search_url(url: str) -> str:
    """Unwraps DuckDuckGo / Google redirect wrapper URLs into clean direct URLs."""
    u = (url or "").strip()
    if u.startswith("//"):
        u = "https:" + u
    if "duckduckgo.com/l/?" in u or "uddg=" in u:
        m = re.search(r"[?&]uddg=([^&]+)", u)
        if m:
            u = urllib.parse.unquote(m.group(1))
    elif "google.com/url?" in u:
        m = re.search(r"[?&](?:q|url)=([^&]+)", u)
        if m:
            u = urllib.parse.unquote(m.group(1))
    return u


def is_gated_or_error_text(title: str, body: str) -> bool:
    """Detects CAPTCHA/bot-block/404 walls so gated pages are cleanly skipped."""
    sample = f"{title}\n{body[:1200]}".lower()
    if any(p in sample for p in _GATE_PHRASES):
        # Allow if the article itself is long and genuinely discusses security/HTTP 404
        if len(body) < 1200:
            return True
    return False


def clean_html_to_text(raw_html: str, max_chars: int = 18000) -> tuple[str, str]:
    """Extracts page <title> and clean main article text from arbitrary HTML, stripping boilerplate."""
    if not raw_html:
        return "", ""

    title_m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, flags=re.I | re.S)
    page_title = html.unescape(re.sub(r"<[^>]+>", "", title_m.group(1))).strip() if title_m else ""
    page_title = re.sub(r"\s+", " ", page_title).strip()

    cleaned = re.sub(r"<!--[\s\S]*?-->", " ", raw_html)
    cleaned = re.sub(
        r"<(script|style|noscript|svg|nav|footer|header|aside|form|iframe|button)[^>]*>[\s\S]*?</\1>",
        " ",
        cleaned,
        flags=re.I,
    )

    # Prefer semantic main/article container when substantial
    for pat in (
        r"<article[^>]*>([\s\S]*?)</article>",
        r"<main[^>]*>([\s\S]*?)</main>",
        r'<div[^>]+(?:role=["\']main["\']|id=["\'](?:mw-content-text|content|main-content|article)["\'])[^>]*>([\s\S]*?)</div>',
    ):
        art_m = re.search(pat, cleaned, flags=re.I)
        if art_m:
            candidate = art_m.group(1)
            plain_len = len(re.sub(r"<[^>]+>", "", candidate).strip())
            if plain_len > 450:
                cleaned = candidate
                break

    cleaned = re.sub(r"</(?:td|th)>", " | ", cleaned, flags=re.I)
    cleaned = re.sub(r"<(br|p|div|li|h[1-6]|tr|blockquote|section|article)[^>]*>", "\n", cleaned, flags=re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    text = html.unescape(cleaned)

    useful: list[str] = []
    seen_lines: set[str] = set()
    for ln in text.splitlines():
        norm_ln = re.sub(r"[ \t]+", " ", ln).strip()
        if not norm_ln:
            continue
        if _BOILERPLATE_LINE_RE.match(norm_ln):
            continue
        # Keep lines >= 22 chars OR compact data/heading lines containing digits or colons
        if len(norm_ln) < 22 and not re.search(r"\d|:", norm_ln):
            continue
        dedup_key = norm_ln.lower()
        if dedup_key in seen_lines and len(norm_ln) < 80:
            continue
        seen_lines.add(dedup_key)
        useful.append(norm_ln)

    body = "\n".join(useful)
    return page_title, body[:max_chars]


def extract_outbound_links(
    raw_html: str,
    base_url: str,
    *,
    max_links: int = 8,
    stop_domains: tuple[str, ...] = _STOP_DOMAINS,
) -> list[dict[str, str]]:
    """Extracts promising outbound informational links from an article for secondary research waves."""
    if not raw_html or not base_url:
        return []
    scope_html = raw_html
    art_m = re.search(r"<(?:article|main)[^>]*>([\s\S]*?)</(?:article|main)>", raw_html, flags=re.I)
    if art_m and len(art_m.group(1)) > 300:
        scope_html = art_m.group(1)

    base_domain = urllib.parse.urlparse(base_url).netloc.lower().lstrip("www.")
    seen: set[str] = set()
    scored: list[tuple[float, dict[str, str]]] = []

    for href, inner in re.findall(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', scope_html, flags=re.I | re.S):
        raw_href = html.unescape(href).strip()
        if not raw_href or raw_href.startswith(("#", "mailto:", "javascript:", "tel:")):
            continue
        abs_url = unwrap_search_url(urllib.parse.urljoin(base_url, raw_href))
        if not abs_url.startswith(("http://", "https://")):
            continue
        parsed = urllib.parse.urlparse(abs_url)
        dom = parsed.netloc.lower().lstrip("www.")
        if not dom or abs_url in seen:
            continue
        if any(sd in dom for sd in stop_domains):
            continue
        if parsed.path.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".svg", ".css", ".js", ".zip", ".mp4")):
            continue
        anchor = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", inner))).strip()
        if len(anchor) < 10:
            continue
        seen.add(abs_url)
        score = 1.0
        if dom != base_domain:
            score += 3.0
        if any(ext in dom for ext in (".gov", ".edu", ".org", "wikipedia.org", "arxiv.org", "who.int", "un.org")):
            score += 4.0
        if parsed.path.lower().endswith(".pdf"):
            score += 2.5
        if len(anchor) >= 24:
            score += 1.5
        scored.append((score, {"title": anchor[:140], "url": abs_url}))

    scored.sort(key=lambda item: item[0], reverse=True)
    return [item for _, item in scored[:max_links]]


async def _duckduckgo_search(
    query: str,
    max_results: int = 5,
    *,
    client: httpx.AsyncClient | None = None,
) -> list[dict[str, str]]:
    """Lightweight web search fallback via DuckDuckGo HTML endpoint."""
    q = (query or "").strip()
    if not q:
        return []
    try:
        if client is not None:
            resp = await client.post("https://html.duckduckgo.com/html/", data={"q": q})
            resp.raise_for_status()
            body = resp.text
        else:
            async with httpx.AsyncClient(
                timeout=15.0,
                follow_redirects=True,
                headers={"User-Agent": _DEFAULT_HEADERS["User-Agent"], "Accept-Language": _DEFAULT_HEADERS["Accept-Language"]},
            ) as local_client:
                resp = await local_client.post("https://html.duckduckgo.com/html/", data={"q": q})
                resp.raise_for_status()
                body = resp.text
    except Exception:
        return []

    links = re.findall(
        r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
        body,
        flags=re.DOTALL | re.I,
    )
    snippets = re.findall(
        r'<a[^>]+class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</a>',
        body,
        flags=re.DOTALL | re.I,
    )

    out: list[dict[str, str]] = []
    for idx, (raw_url, title_html) in enumerate(links[:max_results]):
        title = html.unescape(re.sub(r"<[^>]+>", "", title_html)).strip()
        snip = ""
        if idx < len(snippets):
            snip = html.unescape(re.sub(r"<[^>]+>", "", snippets[idx])).strip()
        clean_url = unwrap_search_url(html.unescape(raw_url))
        if clean_url.startswith(("http://", "https://")) and title:
            out.append({"title": title, "url": clean_url, "snippet": snip})
    return out


async def _bing_html_search(
    query: str,
    max_results: int = 10,
    *,
    client: httpx.AsyncClient | None = None,
) -> list[dict[str, str]]:
    """Secondary open web search via Bing HTML results for broader cross-domain discovery."""
    q = (query or "").strip()
    if not q:
        return []
    has_ar = bool(re.search(r"[\u0600-\u06FF]", q))
    params = {"q": q, "count": str(max(5, min(20, max_results))), "setlang": "ar" if has_ar else "en"}
    try:
        if client is not None:
            resp = await client.get("https://www.bing.com/search", params=params)
        else:
            async with httpx.AsyncClient(
                timeout=12.0,
                follow_redirects=True,
                headers=_DEFAULT_HEADERS,
            ) as local_client:
                resp = await local_client.get("https://www.bing.com/search", params=params)
        if resp.status_code >= 400:
            return []
        body = resp.text
    except Exception:
        return []

    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for block_m in re.finditer(r'<li[^>]+class="[^"]*\bb_algo\b[^"]*"[^>]*>([\s\S]*?)</li>', body, flags=re.I):
        block = block_m.group(1)
        a_m = re.search(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>([\s\S]*?)</a>', block, flags=re.I)
        if not a_m:
            continue
        url = unwrap_search_url(html.unescape(a_m.group(1)))
        if not url.startswith(("http://", "https://")) or url in seen or "bing.com/" in url:
            continue
        title = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", a_m.group(2)))).strip()
        if not title:
            continue
        snip_m = re.search(r'<p[^>]*>([\s\S]*?)</p>', block, flags=re.I)
        snip = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", snip_m.group(1)))).strip() if snip_m else ""
        seen.add(url)
        out.append({"title": title, "url": url, "snippet": snip})
        if len(out) >= max_results:
            break
    return out


async def _wikipedia_search_and_extract(
    client: httpx.AsyncClient,
    query: str,
    *,
    langs: tuple[str, ...] = ("ar", "en"),
    limit_per_lang: int = 2,
    max_extract_chars: int = 6500,
) -> list[dict[str, str]]:
    """Queries Arabic & English Wikipedia search API and fetches clean plain-text article extracts."""
    q = (query or "").strip()
    if not q:
        return []
    hits: list[dict[str, str]] = []

    for lang in langs:
        try:
            r = await client.get(
                f"https://{lang}.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": q,
                    "srlimit": limit_per_lang,
                    "format": "json",
                    "utf8": 1,
                },
            )
            if r.status_code != 200:
                continue
            search_items = (r.json().get("query") or {}).get("search") or []
            titles = [str(it.get("title") or "").strip() for it in search_items if str(it.get("title") or "").strip()]
            if not titles:
                continue

            extracts_by_title: dict[str, str] = {}
            try:
                ex_r = await client.get(
                    f"https://{lang}.wikipedia.org/w/api.php",
                    params={
                        "action": "query",
                        "prop": "extracts",
                        "explaintext": 1,
                        "exsectionformat": "plain",
                        "titles": "|".join(titles[:limit_per_lang]),
                        "format": "json",
                        "utf8": 1,
                    },
                )
                if ex_r.status_code == 200:
                    pages = ((ex_r.json().get("query") or {}).get("pages") or {}).values()
                    for pg in pages:
                        pg_t = str(pg.get("title") or "").strip()
                        pg_ex = str(pg.get("extract") or "").strip()
                        if pg_t and pg_ex:
                            extracts_by_title[pg_t] = pg_ex[:max_extract_chars]
            except Exception:
                pass

            for item in search_items:
                title = str(item.get("title") or "").strip()
                if not title:
                    continue
                slug = urllib.parse.quote(title.replace(" ", "_"))
                snippet = re.sub(r"<[^>]+>", "", str(item.get("snippet") or "")).strip()
                full_extract = extracts_by_title.get(title, "")
                hits.append(
                    {
                        "title": f"Wikipedia ({lang.upper()}): {title}",
                        "url": f"https://{lang}.wikipedia.org/wiki/{slug}",
                        "snippet": snippet,
                        "full_text": full_extract,
                    }
                )
        except Exception:
            continue
    return hits


def _extract_pdf_bytes_text(raw_bytes: bytes, max_chars: int = 18000, max_pages: int = 16) -> str:
    """Safely extracts readable text from fetched PDF documents using pypdf."""
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw_bytes))
        chunks: list[str] = []
        total = 0
        for page in reader.pages[:max_pages]:
            txt = (page.extract_text() or "").strip()
            if txt:
                chunks.append(txt)
                total += len(txt)
                if total >= max_chars:
                    break
        return "\n\n".join(chunks)[:max_chars]
    except Exception:
        return ""


async def fetch_url_full_text(
    client: httpx.AsyncClient,
    url: str,
    *,
    max_chars: int = 18000,
    extract_links: bool = False,
) -> dict[str, Any]:
    """Fetches a web page or PDF URL and returns clean readable text + optional outbound links."""
    clean_url = unwrap_search_url(url)
    empty = {"ok": False, "url": clean_url, "title": "", "domain": "", "text": "", "word_count": 0, "links": []}
    if not clean_url.startswith(("http://", "https://")):
        return empty

    domain = urllib.parse.urlparse(clean_url).netloc.lower().lstrip("www.")
    try:
        resp = await client.get(clean_url)
        if resp.status_code >= 400:
            return empty
        ctype = (resp.headers.get("content-type") or "").lower()

        if "application/pdf" in ctype or clean_url.lower().split("?")[0].endswith(".pdf"):
            pdf_text = _extract_pdf_bytes_text(resp.content, max_chars=max_chars)
            if len(pdf_text.strip()) < 120:
                return empty
            title = clean_url.rstrip("/").split("/")[-1]
            return {
                "ok": True,
                "url": str(resp.url) or clean_url,
                "title": title,
                "domain": domain,
                "text": pdf_text.strip(),
                "word_count": len(pdf_text.split()),
                "links": [],
            }

        if "text/html" not in ctype and "text/plain" not in ctype and "application/xhtml" not in ctype:
            return empty

        if "text/plain" in ctype:
            body = resp.text.strip()[:max_chars]
            title = clean_url.rstrip("/").split("/")[-1]
            links: list[dict[str, str]] = []
        else:
            title, body = clean_html_to_text(resp.text, max_chars=max_chars)
            links = extract_outbound_links(resp.text, str(resp.url) or clean_url) if extract_links else []

        if len(body.strip()) < 100 or is_gated_or_error_text(title, body):
            return empty

        return {
            "ok": True,
            "url": str(resp.url) or clean_url,
            "title": title or domain,
            "domain": domain,
            "text": body.strip(),
            "word_count": len(body.split()),
            "links": links,
        }
    except Exception:
        return empty


async def _gemini_search_grounding(
    query: str,
    settings: SoonySettings,
    *,
    prompt_override: str = "",
    timeout_sec: float = 14.0,
) -> tuple[str, list[dict[str, str]]]:
    """Queries Gemini Live Google Search Grounding and returns synthesized notes + source citations."""
    api_key = (getattr(settings, "gemini_api_key", "") or "").strip()
    if not api_key:
        return "", []
    try:
        client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(api_version="v1beta"),
        )
        search_model = (
            "gemini-3-flash-preview"
            if getattr(settings, "gemini_balanced_model", "") in {"gemini-3.5-flash", "gemini-3.7-flash", "gemini-3.8-flash", "gemini-flash-latest"}
            else getattr(settings, "gemini_balanced_model", "gemini-3.1-flash-lite") or "gemini-3.1-flash-lite"
        )
        cfg_kw: dict[str, Any] = {
            "tools": [types.Tool(google_search=types.GoogleSearch())],
            "temperature": 0.2,
        }
        if search_model in {"gemini-3-flash-preview", "gemini-3.6-flash"}:
            cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="MINIMAL")
        prompt = prompt_override or f"اجمع أدق الحقائق والإحصائيات والمصادر الحديثة الموثوقة حول:\n{query}"
        resp = await asyncio.wait_for(
            client.aio.models.generate_content(
                model=search_model,
                contents=prompt,
                config=types.GenerateContentConfig(**cfg_kw),
            ),
            timeout=timeout_sec,
        )
        sources: list[dict[str, str]] = []
        grounding = getattr(resp.candidates[0], "grounding_metadata", None) if resp.candidates else None
        for ch in (getattr(grounding, "grounding_chunks", None) or [])[:12]:
            web = getattr(ch, "web", None)
            if web and getattr(web, "uri", None):
                sources.append(
                    {
                        "title": getattr(web, "title", None) or web.uri,
                        "url": unwrap_search_url(web.uri),
                    }
                )
        return (resp.text or "").strip(), sources
    except Exception:
        return "", []


_SEARCH_FILLER_PREFIX_RE = re.compile(
    r"^(?:"
    r"(?:يا\s+سوني|سوني|لو\s+سمحتي?|من\s+فضلك|بعد\s+اذنك|ممكن|تقدري?|عايزك|عاوزك|عايز|عاوز|محتاج|محتاجة|ابغى|اريد|أريد)\s+|"
    r"(?:تبحثي?لي|ابحثي?لي|ابحثي?|دوري?لي|دوري?|اعملي?\s+بحث|اعمل\s+بحث|شوفي?لي|شوفي?|هاتي?لي|هاتي?|قوليلي|قولي)\s+|"
    r"(?:كده|كدا|بسرعه|بسرعة|دلوقتي|على\s+جوجل|في\s+جوجل|في\s+النت|على\s+النت|على\s+الإنترنت|على\s+الانترنت|في\s+جوجل\s+كروم|على\s+جوجل\s+كروم|في\s+كروم)\s+|"
    r"(?:عن|على|عشان|بخصوص|حول)\s+|"
    r"(?:hey\s+soony[\s,]*|soony[\s,]*|please\s+|can\s+you\s+|could\s+you\s+|would\s+you\s+|i\s+want\s+you\s+to\s+)|"
    r"(?:open\s+(?:google\s+)?chrome\s+(?:and\s+)?|search\s+(?:google|the\s+web|online)?\s*(?:for|about)?\s*|google\s+search\s+(?:for\s+)?|look\s+up\s+|find\s+(?:me\s+)?(?:info|information|details|latest|news)?\s*(?:on|about|for)?\s*)|"
    r"(?:ouvre\s+chrome\s+(?:et\s+)?|cherche(?:r)?\s+(?:sur\s+google\s+)?(?:des\s+infos\s+sur\s+)?)|"
    r"(?:abre\s+chrome\s+(?:y\s+)?|busca(?:r)?\s+(?:en\s+google\s+)?(?:información\s+sobre\s+)?)|"
    r"(?:öffne\s+chrome\s+(?:und\s+)?|suche?\s+(?:bei\s+google\s+)?(?:nach\s+)?)|"
    r"(?:google(?:'da|da)?\s+ara\s+|ara\s+)"
    r")+",
    flags=re.I,
)

_SEARCH_FILLER_TAIL_RE = re.compile(
    r"(?:\s+(?:على\s+جوجل|في\s+جوجل|في\s+النت|على\s+النت|من\s+فضلك|لو\s+سمحتي?|بسرعة|بسرعه|دلوقتي|كده|كدا|"
    r"on\s+google|in\s+google|on\s+the\s+web|online|please|for\s+me|sur\s+google|en\s+google|bei\s+google|lütfen|bitte|por\s+favor|svp))+$",
    flags=re.I,
)


def _deterministic_craft_search_query(raw_request: str, target_lang: str) -> dict[str, Any]:
    """Fast zero-latency deterministic query analyzer & cleaner (also serves as offline fallback)."""
    raw = (raw_request or "").strip()
    if not raw:
        return {"intent": "search", "search_query": "", "target_lang": target_lang, "was_refined": False}

    cleaned = re.sub(r"\s+", " ", raw).strip(" ؟?!.,\"'«»")
    # Remove conversational filler prefixes & suffixes iteratively
    prev = ""
    while cleaned != prev:
        prev = cleaned
        cleaned = _SEARCH_FILLER_PREFIX_RE.sub("", cleaned).strip(" ؟?!.,\"'«»")
        cleaned = _SEARCH_FILLER_TAIL_RE.sub("", cleaned).strip(" ؟?!.,\"'«»")

    # Strip mid-sentence filler like "ادخلي جوجل كروم وابحثي عن" / "واكتبيه في وورد"
    cleaned = re.sub(
        r"(?:ادخلي?|افتحي?|شغلي?)\s+(?:على\s+|في\s+)?(?:جوجل\s*كروم|جوجل\s*كورم|كروم|جوجل)\s*(?:و(?:ابحثي?|دوري?|اعملي?\s+بحث)\s*(?:لي\s+)?(?:عن|على)?)?\s*",
        " ",
        cleaned,
        flags=re.I,
    )
    cleaned = re.sub(
        r"\s+(?:و(?:اكتب(?:ي|يه|ه)?|حط(?:ي|يه|ه)?|انسخ(?:ي|يه|ه)?)\s+(?:في|على)\s+(?:وورد|الورد|word|ملف|مستند).*)$",
        "",
        cleaned,
        flags=re.I,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ؟?!.,\"'«»")

    if len(cleaned) < 2:
        cleaned = raw

    low = cleaned.lower()
    if any(k in low for k in ("سعر", "بكام", "price", "cost", "stock", "dollar", "دولار", "ذهب", "gold")):
        intent = "price_or_market"
    elif any(k in low for k in ("اخبار", "أخبار", "اخر", "آخر", "احدث", "أحدث", "latest", "news", "today", "2025", "2026")):
        intent = "latest_news"
    elif any(k in low for k in ("مقارن", "فرق بين", "vs", "versus", "compare", "comparison", "افضل", "أفضل", "best")):
        intent = "comparison"
    elif any(k in low for k in ("ازاي", "إزاي", "كيف", "طريقة", "طريقه", "how to", "tutorial", "guide", "fix", "error")):
        intent = "how_to"
    elif any(k in low for k in ("هل صحيح", "حقيقة", "حقيقه", "إشاعة", "اشاعة", "fact check", "is it true", "verify")):
        intent = "fact_check"
    else:
        intent = "factual_lookup"

    return {
        "intent": intent,
        "search_query": cleaned[:160],
        "target_lang": target_lang,
        "was_refined": cleaned.lower() != raw.lower(),
    }


async def analyze_and_craft_search_query(
    raw_request: str,
    settings: SoonySettings,
    router: LLMRouter | None = None,
) -> dict[str, Any]:
    """Analyzes user intent, strips conversational filler, and crafts a crisp search query before searching.

    Uses a fast bounded LLM call (timeout=1.4s, max_output_tokens=90) when online credentials exist,
    falling back immediately to the deterministic offline analyzer so latency never spikes.
    """
    raw = (raw_request or "").strip()
    target_lang, _ = resolve_reply_language(raw, history=None)
    base = _deterministic_craft_search_query(raw, target_lang)
    if not raw:
        return base

    # If the request is already short and clean (<= 5 words with no filler), skip network roundtrip
    if len(base["search_query"].split()) <= 5 and not base["was_refined"] and len(raw) <= 45:
        return base

    prompt = (
        "Extract the user's core search intent and craft ONE focused, high-precision web search query "
        "(3-9 keywords, preserve entities, years, numbers, and language; remove all conversational filler).\n"
        f"User request: {raw}\n"
        'Return JSON ONLY: {"intent": "short_label", "search_query": "focused keywords"}'
    )

    api_key = (getattr(settings, "gemini_api_key", "") or "").strip()
    groq_key = (getattr(settings, "groq_api_key", "") or "").strip()
    raw_json_text = ""

    try:
        if groq_key and router is not None and hasattr(router, "_call_openai_compat"):
            groq_model = getattr(settings, "groq_fast_model", "") or "llama-3.1-8b-instant"
            raw_json_text = await asyncio.wait_for(
                router._call_openai_compat(
                    url="https://api.groq.com/openai/v1/chat/completions",
                    api_key=groq_key,
                    model_name=groq_model,
                    system_prompt="You are a search query optimizer. Output valid compact JSON only.",
                    prompt=prompt,
                    history=[],
                    screen=None,
                    timeout_sec=1.35,
                    temperature=0.1,
                ),
                timeout=1.4,
            )
        elif api_key:
            client = (
                router._get_gemini_client(api_key)
                if (router is not None and hasattr(router, "_get_gemini_client"))
                else genai.Client(api_key=api_key, http_options=types.HttpOptions(api_version="v1beta"))
            )
            fast_model = getattr(settings, "gemini_fast_model", "") or "gemini-3.1-flash-lite"
            if fast_model in {"gemini-3.5-flash", "gemini-3.7-flash", "gemini-3.8-flash", "gemini-flash-latest", "gemini-2.5-flash-lite"}:
                fast_model = "gemini-3.1-flash-lite"
            cfg_kw: dict[str, Any] = {
                "temperature": 0.1,
                "max_output_tokens": 90,
            }
            if fast_model.startswith(("gemini-2.5-", "gemini-3.1-", "gemini-3.5-")):
                cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
            resp = await asyncio.wait_for(
                client.aio.models.generate_content(
                    model=fast_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(**cfg_kw),
                ),
                timeout=1.4,
            )
            raw_json_text = (resp.text or "").strip()
    except Exception:
        raw_json_text = ""

    if raw_json_text:
        m = re.search(r"\{[\s\S]*\}", raw_json_text)
        if m:
            try:
                parsed = json.loads(m.group(0))
                if isinstance(parsed, dict):
                    q_out = str(parsed.get("search_query") or "").strip().strip('"').strip("'")
                    intent_out = str(parsed.get("intent") or base["intent"]).strip()
                    if 2 <= len(q_out) <= 160:
                        return {
                            "intent": intent_out or base["intent"],
                            "search_query": q_out,
                            "target_lang": target_lang,
                            "was_refined": q_out.lower() != raw.lower(),
                        }
            except Exception:
                pass

    return base


async def web_search_and_fact_check(
    query: str,
    settings: SoonySettings,
    router: LLMRouter,
    hub: EventHub,
    fact_check: bool = False,
) -> dict[str, Any]:
    """Performs live web search or claim verification with smart query crafting, clickable sources, and language locking."""
    hub.set_phase("researching", "جاري تحليل الطلب والبحث على الإنترنت...")
    sources: list[dict[str, str]] = []
    analysis = await analyze_and_craft_search_query(query or "", settings=settings, router=router)
    crafted_query = str(analysis.get("search_query") or (query or "")).strip()
    target_lang = str(analysis.get("target_lang") or "ar")
    target_label = _LANG_LABELS.get(target_lang, target_lang)
    is_ar = target_lang == "ar"
    if analysis.get("was_refined") and crafted_query:
        hub.log("ai", "web", f"Smart Search Query [{analysis.get('intent', 'search')}]: {crafted_query}")

    try:
        if settings.gemini_api_key.strip():
            try:
                client = genai.Client(
                    api_key=settings.gemini_api_key.strip(),
                    http_options=types.HttpOptions(api_version="v1beta"),
                )
                if fact_check:
                    prompt = (
                        f"تحقق من صحة هذا الادعاء بدقة بالاعتماد على البحث الحي، واذكر الحكم بوضوح (صحيح / غير دقيق / مضلل) بالعامية المصرية:\n"
                        f"الطلب الأصلي: {query}\nاستعلام البحث: {crafted_query}"
                        if is_ar
                        else (
                            f"[STRICT TURN LANGUAGE LOCK: {target_lang}] Fact-check this claim rigorously using live search "
                            f"and state a clear verdict with evidence 100% natively in {target_label} ONLY (ZERO Arabic words):\n"
                            f"Original request: {query}\nFocused search query: {crafted_query}"
                        )
                    )
                else:
                    prompt = (
                        f"ابحث عن أحدث المعلومات حول هذا الموضوع وأجب بإيجاز ووضوح بالعامية المصرية:\n"
                        f"الطلب الأصلي: {query}\nاستعلام البحث: {crafted_query}"
                        if is_ar
                        else (
                            f"[STRICT TURN LANGUAGE LOCK: {target_lang}] Search for the latest verified information on this topic "
                            f"and answer clearly and concisely 100% natively in {target_label} ONLY (ZERO Arabic words):\n"
                            f"Original request: {query}\nFocused search query: {crafted_query}"
                        )
                    )
                search_model = (
                    "gemini-3-flash-preview"
                    if settings.gemini_balanced_model in {"gemini-3.5-flash", "gemini-3.7-flash", "gemini-3.8-flash", "gemini-flash-latest"}
                    else settings.gemini_balanced_model
                )
                cfg_kw: dict[str, Any] = {
                    "tools": [types.Tool(google_search=types.GoogleSearch())],
                    "temperature": 0.2,
                }
                if search_model in {"gemini-3-flash-preview", "gemini-3.6-flash"}:
                    cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="MINIMAL")
                elif search_model.startswith(("gemini-2.5-", "gemini-3.1-", "gemini-3.5-")):
                    cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
                resp = await asyncio.wait_for(
                    client.aio.models.generate_content(
                        model=search_model,
                        contents=prompt,
                        config=types.GenerateContentConfig(**cfg_kw),
                    ),
                    timeout=4.5,
                )
                grounding = getattr(resp.candidates[0], "grounding_metadata", None) if resp.candidates else None
                if grounding and getattr(grounding, "grounding_chunks", None):
                    for chunk in grounding.grounding_chunks[:8]:
                        web = getattr(chunk, "web", None)
                        if web and getattr(web, "uri", None):
                            sources.append(
                                {
                                    "title": getattr(web, "title", None) or web.uri,
                                    "url": unwrap_search_url(web.uri),
                                }
                            )
                answer = (resp.text or "").strip()
                if answer:
                    hub.log("ai", "web", f"تم البحث بنجاح ({len(sources)} مصادر)")
                    return {
                        "answer": answer,
                        "sources": sources,
                        "provider": "gemini-search",
                        "search_query": crafted_query,
                        "intent": analysis.get("intent", ""),
                        "target_lang": target_lang,
                    }
            except Exception as exc:
                hub.log("warn", "web", f"تعذر بحث Gemini المباشر، جاري التحويل للبحث المفتوح: {exc}")

        async with httpx.AsyncClient(
            timeout=4.5,
            follow_redirects=True,
            headers=_DEFAULT_HEADERS,
        ) as http_client:
            ddg_res, bing_res = await asyncio.gather(
                _duckduckgo_search(crafted_query or query, max_results=6, client=http_client),
                _bing_html_search(crafted_query or query, max_results=6, client=http_client),
                return_exceptions=True,
            )
            results: list[dict[str, str]] = []
            seen_u: set[str] = set()
            for batch in (ddg_res, bing_res):
                if not isinstance(batch, list):
                    continue
                for r in batch:
                    u = unwrap_search_url(r.get("url", ""))
                    if u and u not in seen_u:
                        seen_u.add(u)
                        results.append({"title": r.get("title", ""), "url": u, "snippet": r.get("snippet", "")})

            # Read top 3 articles' actual full text instead of relying only on 1-line snippets
            top_fetch = await asyncio.gather(
                *[fetch_url_full_text(http_client, r["url"], max_chars=4500) for r in results[:3]],
                return_exceptions=True,
            )

        sources = [{"title": r["title"], "url": r["url"]} for r in results[:8]]
        context_parts: list[str] = []
        for idx, r in enumerate(results[:6]):
            extra_txt = ""
            if idx < len(top_fetch) and isinstance(top_fetch[idx], dict) and top_fetch[idx].get("ok"):
                extra_txt = f"\n  Page excerpt: {top_fetch[idx]['text'][:1800]}"
            context_parts.append(f"- {r['title']} ({r['url']}): {r['snippet']}{extra_txt}")
        context = "\n".join(context_parts)

        if is_ar:
            synth_prompt = (
                f"الطلب: {query}\nاستعلام البحث المركّز: {crafted_query}\n\nنتائج البحث الحية:\n{context or 'لم تتوفر نتائج كافية.'}\n\n"
                + (
                    "أعط حكماً واضحاً على صحة المعلومة مع ذكر الأدلة بإيجاز بالعامية المصرية."
                    if fact_check
                    else "لخص الإجابة الحديثة بدقة وبالعامية المصرية."
                )
            )
        else:
            synth_prompt = (
                f"[STRICT TURN LANGUAGE LOCK: {target_lang}]\n"
                f"Request: {query}\nFocused search query: {crafted_query}\n\nLive search findings:\n{context or 'No sufficient results.'}\n\n"
                + (
                    f"Provide a clear verdict on the claim with concise supporting evidence 100% natively in {target_label} ONLY (ZERO Arabic words)."
                    if fact_check
                    else f"Summarize the up-to-date answer accurately and concisely 100% natively in {target_label} ONLY (ZERO Arabic words)."
                )
            )
        reply = await router.generate(synth_prompt, settings=settings, speed_override="fast")
        return {
            "answer": reply.text,
            "sources": sources,
            "provider": reply.provider,
            "search_query": crafted_query,
            "intent": analysis.get("intent", ""),
            "target_lang": target_lang,
        }
    finally:
        hub.set_phase("standby")
