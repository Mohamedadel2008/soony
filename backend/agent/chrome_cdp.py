from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable

import httpx

from config import get_data_dir

_STOP_DOMAINS = (
    "youtube.com",
    "youtu.be",
    "facebook.com",
    "instagram.com",
    "tiktok.com",
    "pinterest.",
    "twitter.com",
    "x.com",
)


def _find_chrome_exe() -> str | None:
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        str(Path.home() / r"AppData\Local\Google\Chrome\Application\chrome.exe"),
    ]
    for p in candidates:
        if os.path.exists(p):
            return p
    return None


def _glide_os_mouse_sync(x: int, y: int, *, click: bool = False, duration: float = 0.42) -> None:
    """Moves the real Windows cursor smoothly along a human Bezier arc toward screen coords (x, y)."""
    try:
        from agent.human_input import human_click_sync, human_move_mouse_sync

        if click:
            human_click_sync(int(x), int(y), clicks=1, duration=duration)
        else:
            human_move_mouse_sync(int(x), int(y), duration=duration)
    except Exception:
        pass


def _scroll_os_mouse_sync(clicks: int = -4) -> None:
    try:
        from agent.human_input import human_scroll_sync

        human_scroll_sync(int(clicks))
    except Exception:
        pass


async def _cdp_call(ws: Any, mid: int, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    await ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
    while True:
        raw = await asyncio.wait_for(ws.recv(), timeout=12.0)
        msg = json.loads(raw)
        if msg.get("id") == mid:
            return msg.get("result", {})


async def _cdp_eval(ws: Any, mid_box: list[int], expression: str) -> Any:
    mid_box[0] += 1
    res = await _cdp_call(
        ws,
        mid_box[0],
        "Runtime.evaluate",
        {"expression": expression, "returnByValue": True},
    )
    return (res.get("result") or {}).get("value")


async def _viewport_point_to_screen(ws: Any, mid_box: list[int], vx: float, vy: float) -> tuple[int, int] | None:
    metrics = await _cdp_eval(
        ws,
        mid_box,
        """(() => ({
            sx: window.screenX || 0,
            sy: window.screenY || 0,
            ow: window.outerWidth || window.innerWidth || 1280,
            oh: window.outerHeight || window.innerHeight || 720,
            iw: window.innerWidth || 1280,
            ih: window.innerHeight || 720,
            sw_js: window.screen.width || window.innerWidth || 1280,
            sh_js: window.screen.height || window.innerHeight || 720,
            dpr: window.devicePixelRatio || 1
        }))()""",
    )
    if not isinstance(metrics, dict):
        return None
    dpr = float(metrics.get("dpr") or 1.0)
    scale_x = dpr
    scale_y = dpr
    sw_out, sh_out = 1920, 1080
    try:
        import pyautogui

        sw_out, sh_out = pyautogui.size()
        sw_js = float(metrics.get("sw_js") or 0)
        sh_js = float(metrics.get("sh_js") or 0)
        if sw_js > 0 and sh_js > 0:
            scale_x = float(sw_out) / sw_js
            scale_y = float(sh_out) / sh_js
    except Exception:
        pass
    chrome_top = max(0.0, float(metrics["oh"]) - float(metrics["ih"]))
    chrome_left = max(0.0, (float(metrics["ow"]) - float(metrics["iw"])) * 0.5)
    screen_x = (float(metrics["sx"]) + chrome_left + float(vx)) * scale_x
    screen_y = (float(metrics["sy"]) + chrome_top + float(vy)) * scale_y
    return max(4, min(int(sw_out) - 5, int(round(screen_x)))), max(4, min(int(sh_out) - 5, int(round(screen_y))))


async def _human_type_cdp(ws: Any, mid_box: list[int], text: str) -> None:
    chunk_size = 2
    for i in range(0, len(text), chunk_size):
        mid_box[0] += 1
        await _cdp_call(ws, mid_box[0], "Input.insertText", {"text": text[i : i + chunk_size]})
        await asyncio.sleep(0.055)
    for ev_type in ("keyDown", "keyUp"):
        mid_box[0] += 1
        await _cdp_call(
            ws,
            mid_box[0],
            "Input.dispatchKeyEvent",
            {"type": ev_type, "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13},
        )


async def _human_scroll_page(
    ws: Any, mid_box: list[int], *, scrolls: int = 3, step_px: int = 420, move_os_mouse: bool = True
) -> None:
    for _ in range(scrolls):
        await _cdp_eval(
            ws,
            mid_box,
            f"window.scrollBy({{top: {int(step_px)}, left: 0, behavior: 'smooth'}}); true;",
        )
        if move_os_mouse:
            await asyncio.to_thread(_scroll_os_mouse_sync, -3)
        await asyncio.sleep(0.45)


async def _ensure_chrome_cdp_ws(
    initial_url: str, data_dir: Path | None = None, port: int = 9225
) -> str | None:
    """Connects to or launches visible Chrome with remote debugging enabled."""
    chrome_exe = _find_chrome_exe()
    if not chrome_exe:
        return None
    profile_dir = (data_dir or get_data_dir()) / "chrome_agent_profile"
    profile_dir.mkdir(parents=True, exist_ok=True)

    async with httpx.AsyncClient(timeout=2.0) as client:
        try:
            r = await client.get(f"http://127.0.0.1:{port}/json/list")
            if r.status_code == 200:
                pages = [p for p in r.json() if p.get("type") == "page"]
                if pages and pages[0].get("webSocketDebuggerUrl"):
                    from vision.ui_auto import focus_window

                    await focus_window("Chrome", maximize=True)
                    return str(pages[0]["webSocketDebuggerUrl"])
        except Exception:
            pass

        subprocess.Popen(
            [
                chrome_exe,
                f"--remote-debugging-port={port}",
                f"--user-data-dir={profile_dir}",
                "--start-maximized",
                "--no-first-run",
                "--no-default-browser-check",
                initial_url,
            ],
            shell=False,
        )
        deadline = time.monotonic() + 8.5
        while time.monotonic() < deadline:
            await asyncio.sleep(0.4)
            try:
                r = await client.get(f"http://127.0.0.1:{port}/json/list")
                if r.status_code == 200:
                    pages = [p for p in r.json() if p.get("type") == "page"]
                    if pages and pages[0].get("webSocketDebuggerUrl"):
                        from vision.ui_auto import focus_window

                        await focus_window("Chrome", maximize=True)
                        return str(pages[0]["webSocketDebuggerUrl"])
            except Exception:
                continue
    return None


def _engine_spec(engine: str) -> dict[str, Any]:
    if engine == "bing":
        return {
            "name": "Bing",
            "home": "https://www.bing.com",
            "input_sel": "input#sb_form_q, textarea#sb_form_q, input[name='q']",
            "extract_js": """(() => {
                const items = [];
                const seen = new Set();
                document.querySelectorAll('li.b_algo h2 a, .b_algo h2 a').forEach((a) => {
                    const title = (a.innerText || '').trim();
                    const href = a.href || '';
                    if (!title || !href || !href.startsWith('http') || seen.has(href)) return;
                    seen.add(href);
                    const li = a.closest('li.b_algo') || a.parentElement;
                    const snip = li ? (li.innerText || '').replace(/\\s+/g, ' ').slice(0, 260) : '';
                    const r = a.getBoundingClientRect();
                    items.push({ title, url: href, snippet: snip, cx: r.left + r.width / 2, cy: r.top + r.height / 2, idx: items.length });
                });
                return { blocked: false, items: items.slice(0, 10) };
            })()""",
        }
    if engine == "duckduckgo":
        return {
            "name": "DuckDuckGo",
            "home": "https://duckduckgo.com",
            "input_sel": "input[name='q'], input#searchbox_input",
            "extract_js": """(() => {
                const bodyLow = (document.body.innerText || '').toLowerCase();
                const blocked = bodyLow.includes('anomaly.js') || bodyLow.includes('are you human');
                const items = [];
                const seen = new Set();
                document.querySelectorAll('article h2 a, a[data-testid="result-title-a"], .result__a').forEach((a) => {
                    const title = (a.innerText || '').trim();
                    const href = a.href || '';
                    if (!title || !href || !href.startsWith('http') || seen.has(href)) return;
                    seen.add(href);
                    const box = a.closest('article, .result') || a.parentElement;
                    const snip = box ? (box.innerText || '').replace(/\\s+/g, ' ').slice(0, 260) : '';
                    const r = a.getBoundingClientRect();
                    items.push({ title, url: href, snippet: snip, cx: r.left + r.width / 2, cy: r.top + r.height / 2, idx: items.length });
                });
                return { blocked, items: items.slice(0, 10) };
            })()""",
        }
    return {
        "name": "Google",
        "home": "https://www.google.com",
        "input_sel": "textarea[name='q'], input[name='q']",
        "extract_js": """(() => {
            const hrefNow = location.href || '';
            const bodyLow = (document.body.innerText || '').toLowerCase();
            const blocked = hrefNow.includes('/sorry/') || bodyLow.includes('unusual traffic') || bodyLow.includes('before you continue');
            const items = [];
            const seen = new Set();
            document.querySelectorAll('#search a h3, #rso a h3, a h3').forEach((h3) => {
                const a = h3.closest('a');
                const title = (h3.innerText || '').trim();
                const href = a ? a.href : '';
                if (!title || !href || !href.startsWith('http') || href.includes('google.com/search') || seen.has(href)) return;
                seen.add(href);
                const container = a.closest('div.g, div[data-sokoban-container], div') || a.parentElement;
                const snip = container ? (container.innerText || '').replace(/\\s+/g, ' ').slice(0, 260) : '';
                const r = h3.getBoundingClientRect();
                items.push({ title, url: href, snippet: snip, cx: r.left + r.width / 2, cy: r.top + r.height / 2, idx: items.length });
            });
            return { blocked, items: items.slice(0, 10) };
        })()""",
    }


def _score_visible_candidate(
    item: dict[str, Any],
    query: str,
    target_sites: list[str],
    used_domains: set[str],
    seen_urls: set[str],
) -> float:
    url = str(item.get("url") or "")
    title = str(item.get("title") or "").lower()
    snip = str(item.get("snippet") or "").lower()
    if not url.startswith(("http://", "https://")) or url in seen_urls:
        return -1000.0
    domain = urllib.parse.urlparse(url).netloc.lower().lstrip("www.")
    if not target_sites and any(sd in domain for sd in _STOP_DOMAINS):
        return -500.0

    score = 10.0
    if target_sites:
        for ts in target_sites:
            ts_l = ts.lower().strip()
            if ts_l and (ts_l in domain or ts_l in url.lower() or ts_l in title):
                score += 120.0
    if domain in used_domains:
        score -= 40.0
    q_words = [w for w in re.split(r"\s+", query.lower()) if len(w) >= 3]
    for w in q_words:
        if w in title:
            score += 8.0
        if w in snip:
            score += 3.0
    if any(auth in domain for auth in (".org", ".gov", ".edu", "wikipedia.org", "who.int", "un.org", "nih.gov")):
        score += 14.0
    return score


async def _extract_open_page_article(ws: Any, mid_box: list[int], max_chars: int = 4500) -> tuple[str, str]:
    data = await _cdp_eval(
        ws,
        mid_box,
        f"""(() => {{
            const title = (document.title || '').trim();
            const root = document.querySelector('article, main, [role="main"]') || document.body;
            const raw = root ? (root.innerText || '') : '';
            const lines = raw.split(/\\n+/).map(l => l.replace(/\\s+/g, ' ').trim()).filter(l => l.length >= 25);
            const txt = lines.join('\\n').slice(0, {int(max_chars)});
            const low = (title + ' ' + txt).toLowerCase();
            const isGate = low.includes('enable javascript and cookies') || low.includes('access denied') || low.includes('404 not found') || low.includes('are you a robot');
            return {{ title, text: txt, isGate }};
        }})()""",
    )
    if not isinstance(data, dict) or data.get("isGate"):
        return "", ""
    return str(data.get("title") or "").strip(), str(data.get("text") or "").strip()


async def chrome_human_research_journey(
    queries: list[str],
    *,
    target_sites: list[str] | None = None,
    target_count: int = 8,
    data_dir: Path | None = None,
    port: int = 9225,
    on_step: Callable[[str], None] | None = None,
    move_os_mouse: bool = True,
) -> dict[str, Any]:
    """
    Executes a genuine, visible human-like research journey in Chrome:
    1. Opens Chrome and moves the OS cursor smoothly into the search bar.
    2. Types search query naturally & presses Enter.
    3. Scrolls visible search results, scans matching sites from the shown list,
       moves cursor right over the chosen result, clicks it, and scrolls down to read.
    4. If a search engine blocks/gives poor hits or pages lack content, adapts query phrasing
       and switches engines (Bing <-> DuckDuckGo <-> Google) until rich multi-site findings are gathered.
    """
    clean_queries = [q.strip() for q in queries if q and q.strip()]
    if not clean_queries:
        return {"ok": False, "docs": [], "visited_urls": [], "queries_tried": [], "engines_used": []}

    ws_url = await _ensure_chrome_cdp_ws("https://www.google.com", data_dir=data_dir, port=port)
    if not ws_url:
        return {"ok": False, "docs": [], "visited_urls": [], "queries_tried": [], "engines_used": []}

    site_hints = [s.strip() for s in (target_sites or []) if s and s.strip()]
    collected_docs: list[dict[str, Any]] = []
    visited_urls: list[str] = []
    seen_urls: set[str] = set()
    used_domains: set[str] = set()
    queries_tried: list[str] = []
    engines_used: list[str] = []
    engine_cycle = ["google", "bing", "duckduckgo"]

    try:
        import websockets

        mid_box = [1]
        async with asyncio.timeout(55.0):
            async with websockets.connect(
                ws_url, open_timeout=5.0, close_timeout=2.0, max_size=12 * 1024 * 1024
            ) as ws:
                mid_box[0] += 1
                await _cdp_call(ws, mid_box[0], "Page.enable")
                mid_box[0] += 1
                await _cdp_call(ws, mid_box[0], "Page.bringToFront")
                try:
                    from vision.ui_auto import focus_window

                    await focus_window("Chrome", maximize=True)
                except Exception:
                    pass
                if move_os_mouse:
                    try:
                        import pyautogui

                        sw, sh = pyautogui.size()
                        await asyncio.to_thread(_glide_os_mouse_sync, int(sw * 0.5), int(sh * 0.42), click=False, duration=0.35)
                    except Exception:
                        pass

                attempt = 0
                max_attempts = max(4, min(7, len(clean_queries) * 2))
                per_search_budget = max(2, min(4, (target_count + 1) // 2))

                while len(collected_docs) < target_count and attempt < max_attempts:
                    q = clean_queries[attempt % len(clean_queries)]
                    eng_id = engine_cycle[attempt % len(engine_cycle)]
                    spec = _engine_spec(eng_id)
                    attempt += 1
                    queries_tried.append(q)
                    if eng_id not in engines_used:
                        engines_used.append(eng_id)

                    if on_step:
                        on_step(f"فتح {spec['name']} والبحث عن «{q[:42]}» بالماوس والكيبورد")

                    mid_box[0] += 1
                    await _cdp_call(ws, mid_box[0], "Page.navigate", {"url": spec["home"]})
                    await asyncio.sleep(1.3)

                    box_coords = await _cdp_eval(
                        ws,
                        mid_box,
                        f"""(() => {{
                            const box = document.querySelector({json.dumps(spec['input_sel'])});
                            if (!box) return null;
                            box.scrollIntoView({{block: 'center'}});
                            const r = box.getBoundingClientRect();
                            box.focus();
                            box.value = '';
                            return {{ cx: r.left + r.width / 2, cy: r.top + r.height / 2 }};
                        }})()""",
                    )

                    if isinstance(box_coords, dict):
                        if move_os_mouse:
                            pt = await _viewport_point_to_screen(ws, mid_box, box_coords["cx"], box_coords["cy"])
                            if pt:
                                await asyncio.to_thread(_glide_os_mouse_sync, pt[0], pt[1], click=True, duration=0.35)
                        mid_box[0] += 1
                        await _cdp_call(
                            ws,
                            mid_box[0],
                            "Input.dispatchMouseEvent",
                            {"type": "mousePressed", "x": box_coords["cx"], "y": box_coords["cy"], "button": "left", "clickCount": 1},
                        )
                        mid_box[0] += 1
                        await _cdp_call(
                            ws,
                            mid_box[0],
                            "Input.dispatchMouseEvent",
                            {"type": "mouseReleased", "x": box_coords["cx"], "y": box_coords["cy"], "button": "left", "clickCount": 1},
                        )
                        await _human_type_cdp(ws, mid_box, q)
                        await asyncio.sleep(2.1)
                    else:
                        if eng_id == "bing":
                            nav_u = "https://www.bing.com/search?q=" + urllib.parse.quote_plus(q)
                        elif eng_id == "duckduckgo":
                            nav_u = "https://duckduckgo.com/?q=" + urllib.parse.quote_plus(q)
                        else:
                            nav_u = "https://www.google.com/search?q=" + urllib.parse.quote_plus(q)
                        mid_box[0] += 1
                        await _cdp_call(ws, mid_box[0], "Page.navigate", {"url": nav_u})
                        await asyncio.sleep(2.0)

                    # Scroll visibly down the search results list before scanning
                    await _human_scroll_page(ws, mid_box, scrolls=1, step_px=260, move_os_mouse=move_os_mouse)
                    extracted = await _cdp_eval(ws, mid_box, spec["extract_js"])
                    if not isinstance(extracted, dict) or extracted.get("blocked") or not extracted.get("items"):
                        if on_step:
                            on_step(f"{spec['name']} مظهرش نتائج كافية — بغير صيغة البحث ومكان البحث")
                        continue

                    visible_items = list(extracted.get("items") or [])
                    scored = sorted(
                        visible_items,
                        key=lambda it: _score_visible_candidate(it, q, site_hints, used_domains, seen_urls),
                        reverse=True,
                    )
                    chosen_list = [
                        it for it in scored if _score_visible_candidate(it, q, site_hints, used_domains, seen_urls) > -200
                    ][:per_search_budget]

                    for item in chosen_list:
                        if len(collected_docs) >= target_count:
                            break
                        target_url = str(item.get("url") or "")
                        seen_urls.add(target_url)
                        domain = urllib.parse.urlparse(target_url).netloc.lower().lstrip("www.")

                        # Locate & scroll the exact item from the visible list into viewport and glide cursor over it
                        coords_now = await _cdp_eval(
                            ws,
                            mid_box,
                            f"""(() => {{
                                const anchors = Array.from(document.querySelectorAll('a[href]'));
                                const match = anchors.find(a => a.href === {json.dumps(target_url)});
                                if (!match) return null;
                                match.scrollIntoView({{block: 'center', behavior: 'smooth'}});
                                const r = match.getBoundingClientRect();
                                return {{ cx: r.left + r.width / 2, cy: r.top + r.height / 2 }};
                            }})()""",
                        )
                        await asyncio.sleep(0.35)
                        if isinstance(coords_now, dict) and move_os_mouse:
                            pt_link = await _viewport_point_to_screen(ws, mid_box, coords_now["cx"], coords_now["cy"])
                            if pt_link:
                                await asyncio.to_thread(_glide_os_mouse_sync, pt_link[0], pt_link[1], click=False, duration=0.38)
                                await asyncio.sleep(0.18)

                        if on_step:
                            on_step(f"فتح موقع من القائمة: {str(item.get('title') or domain)[:44]}")

                        mid_box[0] += 1
                        await _cdp_call(ws, mid_box[0], "Page.navigate", {"url": target_url})
                        visited_urls.append(target_url)
                        await asyncio.sleep(1.5)

                        # Read down the opened article smoothly like a human
                        await _human_scroll_page(ws, mid_box, scrolls=2, step_px=480, move_os_mouse=move_os_mouse)
                        pg_title, pg_text = await _extract_open_page_article(ws, mid_box)

                        if len(pg_text) >= 140:
                            used_domains.add(domain)
                            collected_docs.append(
                                {
                                    "title": pg_title or str(item.get("title") or domain),
                                    "url": target_url,
                                    "domain": domain,
                                    "excerpt": pg_text,
                                    "word_count": len(pg_text.split()),
                                }
                            )
                        elif item.get("snippet") and len(str(item["snippet"])) >= 60:
                            used_domains.add(domain)
                            snip_txt = str(item["snippet"])
                            collected_docs.append(
                                {
                                    "title": pg_title or str(item.get("title") or domain),
                                    "url": target_url,
                                    "domain": domain,
                                    "excerpt": snip_txt,
                                    "word_count": len(snip_txt.split()),
                                }
                            )

        return {
            "ok": len(collected_docs) > 0,
            "docs": collected_docs,
            "visited_urls": visited_urls,
            "queries_tried": queries_tried,
            "engines_used": engines_used,
        }
    except Exception as exc:
        return {
            "ok": len(collected_docs) > 0,
            "error": str(exc),
            "docs": collected_docs,
            "visited_urls": visited_urls,
            "queries_tried": queries_tried,
            "engines_used": engines_used,
        }


async def chrome_visit_urls_preview(
    urls: list[str],
    data_dir: Path | None = None,
    port: int = 9225,
) -> dict[str, Any]:
    """Visibly navigates Chrome across researched URLs and scrolls them so the user watches the browsing journey."""
    clean_urls = [u for u in urls if isinstance(u, str) and u.startswith(("http://", "https://"))][:6]
    if not clean_urls:
        return {"ok": False, "visited": 0}
    ws_url = await _ensure_chrome_cdp_ws(clean_urls[0], data_dir=data_dir, port=port)
    if not ws_url:
        return {"ok": False, "visited": 0}
    visited = 0
    try:
        import websockets

        mid_box = [1]
        async with asyncio.timeout(26.0):
            async with websockets.connect(
                ws_url, open_timeout=5.0, close_timeout=2.0, max_size=8 * 1024 * 1024
            ) as ws:
                mid_box[0] += 1
                await _cdp_call(ws, mid_box[0], "Page.enable")
                mid_box[0] += 1
                await _cdp_call(ws, mid_box[0], "Page.bringToFront")
                for target_u in clean_urls:
                    mid_box[0] += 1
                    await _cdp_call(ws, mid_box[0], "Page.navigate", {"url": target_u})
                    visited += 1
                    await asyncio.sleep(1.1)
                    await _human_scroll_page(ws, mid_box, scrolls=1, step_px=380, move_os_mouse=True)
        return {"ok": True, "visited": visited}
    except Exception:
        return {"ok": visited > 0, "visited": visited}


async def chrome_visible_google_search(
    query: str,
    data_dir: Path | None = None,
    port: int = 9225,
    *,
    click_top_result: bool = True,
    target_sites: list[str] | None = None,
) -> dict[str, Any]:
    """
    Launches visible Google Chrome (not headless), glides the real mouse to the search bar,
    types the query live, presses Enter, scans results, and clicks into the top matching site
    from the visible results list (switching to Bing/DuckDuckGo if blocked).
    """
    ws_url = await _ensure_chrome_cdp_ws("https://www.google.com", data_dir=data_dir, port=port)
    if not ws_url:
        return {"ok": False, "error": "Chrome or CDP unavailable", "results": [], "summary_text": ""}

    try:
        import websockets

        mid_box = [1]
        async with asyncio.timeout(30.0):
            async with websockets.connect(
                ws_url, open_timeout=5.0, close_timeout=2.0, max_size=10 * 1024 * 1024
            ) as ws:
                mid_box[0] += 1
                await _cdp_call(ws, mid_box[0], "Page.enable")
                mid_box[0] += 1
                await _cdp_call(ws, mid_box[0], "Page.bringToFront")
                try:
                    from vision.ui_auto import focus_window

                    await focus_window("Chrome", maximize=True)
                except Exception:
                    pass

                items: list[dict[str, Any]] = []
                opened_article = ""
                for eng_id in ("google", "bing", "duckduckgo"):
                    spec = _engine_spec(eng_id)
                    mid_box[0] += 1
                    await _cdp_call(ws, mid_box[0], "Page.navigate", {"url": spec["home"]})
                    await asyncio.sleep(1.3)

                    box_coords = await _cdp_eval(
                        ws,
                        mid_box,
                        f"""(() => {{
                            const box = document.querySelector({json.dumps(spec['input_sel'])});
                            if (!box) return null;
                            box.focus();
                            box.value = '';
                            const r = box.getBoundingClientRect();
                            return {{ cx: r.left + r.width / 2, cy: r.top + r.height / 2 }};
                        }})()""",
                    )
                    if isinstance(box_coords, dict):
                        pt = await _viewport_point_to_screen(ws, mid_box, box_coords["cx"], box_coords["cy"])
                        if pt:
                            await asyncio.to_thread(_glide_os_mouse_sync, pt[0], pt[1], click=True, duration=0.35)
                        await _human_type_cdp(ws, mid_box, query)
                        await asyncio.sleep(2.1)
                    else:
                        if eng_id == "bing":
                            u = "https://www.bing.com/search?q=" + urllib.parse.quote_plus(query)
                        elif eng_id == "duckduckgo":
                            u = "https://duckduckgo.com/?q=" + urllib.parse.quote_plus(query)
                        else:
                            u = "https://www.google.com/search?q=" + urllib.parse.quote_plus(query)
                        mid_box[0] += 1
                        await _cdp_call(ws, mid_box[0], "Page.navigate", {"url": u})
                        await asyncio.sleep(2.0)

                    await _human_scroll_page(ws, mid_box, scrolls=1, step_px=240, move_os_mouse=True)
                    extracted = await _cdp_eval(ws, mid_box, spec["extract_js"])
                    if isinstance(extracted, dict) and not extracted.get("blocked") and extracted.get("items"):
                        items = list(extracted["items"])[:6]
                        break

                if click_top_result and items:
                    chosen = max(
                        items,
                        key=lambda it: _score_visible_candidate(it, query, target_sites or [], set(), set()),
                    )
                    top_url = str(chosen.get("url") or "")
                    if top_url:
                        coords_now = await _cdp_eval(
                            ws,
                            mid_box,
                            f"""(() => {{
                                const m = Array.from(document.querySelectorAll('a[href]')).find(a => a.href === {json.dumps(top_url)});
                                if (!m) return null;
                                m.scrollIntoView({{block: 'center', behavior: 'smooth'}});
                                const r = m.getBoundingClientRect();
                                return {{ cx: r.left + r.width / 2, cy: r.top + r.height / 2 }};
                            }})()""",
                        )
                        await asyncio.sleep(0.3)
                        if isinstance(coords_now, dict):
                            pt_link = await _viewport_point_to_screen(ws, mid_box, coords_now["cx"], coords_now["cy"])
                            if pt_link:
                                await asyncio.to_thread(_glide_os_mouse_sync, pt_link[0], pt_link[1], click=False, duration=0.35)
                        mid_box[0] += 1
                        await _cdp_call(ws, mid_box[0], "Page.navigate", {"url": top_url})
                        await asyncio.sleep(1.5)
                        await _human_scroll_page(ws, mid_box, scrolls=2, step_px=450, move_os_mouse=True)
                        _pt, opened_article = await _extract_open_page_article(ws, mid_box, max_chars=2600)

                lines = [f"- {it.get('title','')}: {it.get('snippet','')}" for it in items[:5] if isinstance(it, dict)]
                if opened_article:
                    lines.insert(0, f"محتوى الصفحة المفتوحة:\n{opened_article[:1600]}")
                return {
                    "ok": len(items) > 0,
                    "results": items,
                    "summary_text": "\n".join(lines),
                }
    except Exception as exc:
        return {"ok": False, "error": str(exc), "results": [], "summary_text": ""}
