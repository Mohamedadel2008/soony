"""30 Mega GitHub-Inspired Skills: Jina Reader, MarkItDown, Firecrawl, GitHub MCP, Mem0, Local RAG, Gitleaks, OpenInterpreter & Cloud Account Actions."""

from __future__ import annotations

import asyncio
import csv
import html
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from agent.safety import is_path_allowed
from config import SoonySettings, get_data_dir
from storage.db import SoonyDB
from workspace.accounts_hub import execute_account_action, get_provider_creds


def _run_async_sync(coro: Any) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as ex:
        return ex.submit(_run_async_in_thread, coro).result()


def _run_async_in_thread(coro: Any) -> Any:
    return asyncio.run(coro)


def _open_db(settings: SoonySettings) -> tuple[SoonyDB, bool]:
    """Opens the active SoonyDB under SOONY_DATA_DIR/data_dir."""
    data_dir = Path(os.environ.get("SOONY_DATA_DIR") or "") if os.environ.get("SOONY_DATA_DIR") else get_data_dir()
    db_path = data_dir / "soony.db"
    return SoonyDB(db_path), True


def _strip_html_to_markdown(raw_html: str) -> str:
    txt = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", raw_html, flags=re.I)
    txt = re.sub(r"<h([1-6])[^>]*>([\s\S]*?)</h\1>", lambda m: f"\n{'#' * int(m.group(1))} {re.sub(r'<[^>]+>', '', m.group(2)).strip()}\n", txt, flags=re.I)
    txt = re.sub(r"<li[^>]*>([\s\S]*?)</li>", lambda m: f"\n- {re.sub(r'<[^>]+>', '', m.group(1)).strip()}", txt, flags=re.I)
    txt = re.sub(r"</?(p|div|br|tr|section|article)[^>]*>", "\n", txt, flags=re.I)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = html.unescape(txt)
    lines = [" ".join(line.split()) for line in txt.splitlines()]
    return "\n".join(line for line in lines if line)[:12000]


def _get_outputs_dir(settings: SoonySettings) -> Path:
    d = Path(settings.outputs_dir or str(get_data_dir() / "outputs"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _split_pipe(raw: str, max_parts: int = 3) -> list[str]:
    return [part.strip() for part in raw.split("|", max_parts - 1)]


_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Google/Gemini Key", re.compile(r"AIza[0-9A-Za-z\-_]{20,}")),
    ("OpenAI / Anthropic Key", re.compile(r"sk-(?:proj-|ant-)?[0-9A-Za-z\-_]{20,}")),
    ("GitHub PAT", re.compile(r"(?:ghp_|github_pat_)[0-9A-Za-z_]{20,}")),
    ("Groq API Key", re.compile(r"gsk_[0-9A-Za-z]{20,}")),
    ("Slack Token", re.compile(r"xox[baprs]-[0-9A-Za-z\-]{12,}")),
    ("Private Key Block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)


def execute_github_mega_skill(
    skill_id: str,
    p: dict[str, Any],
    raw_input: str,
    settings: SoonySettings,
) -> dict[str, Any] | None:
    """Executes any of the 30 GitHub-inspired & Connected-Account skills. Returns None if not owned."""

    # ── 1. Jina Reader URL -> Clean LLM Markdown ──────────────────────────────
    if skill_id == "github_pack.jina_read_url":
        url = str(p.get("url") or raw_input or "").strip()
        if not url:
            return {"ok": False, "skill_id": skill_id, "text": "أدخل رابط الصفحة المطلوب قراءتها (https://...)."}
        if not url.startswith(("http://", "https://")):
            url = f"https://{url}"
        try:
            r = httpx.get(f"https://r.jina.ai/{url}", timeout=18.0, headers={"User-Agent": "SoonyAI/1.0"})
            if r.status_code == 200 and len(r.text.strip()) > 60:
                return {"ok": True, "skill_id": skill_id, "url": url, "text": r.text.strip()[:9000]}
        except Exception:
            pass
        try:
            r2 = httpx.get(url, timeout=15.0, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"})
            r2.raise_for_status()
            md = _strip_html_to_markdown(r2.text)
            return {"ok": True, "skill_id": skill_id, "url": url, "text": md[:9000] or "الصفحة فارغة."}
        except Exception as exc:
            return {"ok": False, "skill_id": skill_id, "text": f"تعذر استخراج الصفحة: {exc}"}

    # ── 2. MarkItDown Document -> Clean Markdown ──────────────────────────────
    if skill_id == "github_pack.markitdown_convert":
        target = str(p.get("path") or raw_input or "").strip().strip('"')
        if not target:
            return {"ok": False, "skill_id": skill_id, "text": "حدد مسار الملف المطلوب تحويله لـ Markdown."}
        if not is_path_allowed(target, settings):
            return {"ok": False, "skill_id": skill_id, "text": "المسار خارج المجلدات المسموحة."}
        fp = Path(target)
        if not fp.exists() or not fp.is_file():
            return {"ok": False, "skill_id": skill_id, "text": "الملف غير موجود."}
        ext = fp.suffix.lower()
        md_lines: list[str] = [f"# {fp.name}\n"]
        try:
            if ext in {".txt", ".md", ".py", ".js", ".ts", ".tsx", ".css", ".log"}:
                md_lines.append(fp.read_text(encoding="utf-8", errors="replace"))
            elif ext in {".html", ".htm"}:
                md_lines.append(_strip_html_to_markdown(fp.read_text(encoding="utf-8", errors="replace")))
            elif ext == ".json":
                obj = json.loads(fp.read_text(encoding="utf-8", errors="replace"))
                md_lines.append("```json\n" + json.dumps(obj, ensure_ascii=False, indent=2) + "\n```")
            elif ext == ".csv":
                with fp.open("r", encoding="utf-8", errors="replace", newline="") as fh:
                    rows = list(csv.reader(fh))[:60]
                if rows:
                    md_lines.append("| " + " | ".join(rows[0]) + " |")
                    md_lines.append("| " + " | ".join("---" for _ in rows[0]) + " |")
                    for row in rows[1:]:
                        md_lines.append("| " + " | ".join(row) + " |")
            elif ext == ".docx":
                import docx

                doc = docx.Document(str(fp))
                for para in doc.paragraphs:
                    if para.text.strip():
                        prefix = "## " if "heading" in (para.style.name or "").lower() else ""
                        md_lines.append(f"{prefix}{para.text.strip()}")
                for tbl in doc.tables[:50]:
                    t_rows = [[c.text.strip().replace("\n", " ") for c in r.cells] for r in tbl.rows[:120]]
                    if t_rows:
                        md_lines.append("")
                        md_lines.append("| " + " | ".join(t_rows[0]) + " |")
                        md_lines.append("| " + " | ".join("---" for _ in t_rows[0]) + " |")
                        for tr in t_rows[1:]:
                            md_lines.append("| " + " | ".join(tr) + " |")
            elif ext == ".xlsx":
                import openpyxl

                wb = openpyxl.load_workbook(str(fp), read_only=True, data_only=True)
                for sheet in wb.sheetnames[:10]:
                    ws = wb[sheet]
                    md_lines.append(f"\n## Sheet: {sheet}")
                    s_rows = [[str(c or "").strip() for c in r] for r in ws.iter_rows(max_row=200, values_only=True)]
                    if s_rows:
                        md_lines.append("| " + " | ".join(s_rows[0]) + " |")
                        md_lines.append("| " + " | ".join("---" for _ in s_rows[0]) + " |")
                        for sr in s_rows[1:]:
                            md_lines.append("| " + " | ".join(sr) + " |")
            elif ext == ".pptx":
                from pptx import Presentation

                prs = Presentation(str(fp))
                for idx, slide in enumerate(prs.slides, start=1):
                    md_lines.append(f"\n## الشريحة {idx}")
                    for shape in slide.shapes:
                        if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
                            md_lines.append(shape.text_frame.text.strip())
            elif ext == ".pdf":
                from pypdf import PdfReader

                reader = PdfReader(str(fp))
                for idx, page in enumerate(reader.pages[:300], start=1):
                    md_lines.append(f"\n## صفحة {idx}\n{(page.extract_text() or '').strip()}")
            else:
                md_lines.append(fp.read_text(encoding="utf-8", errors="replace")[:250000])

            md_text = "\n".join(md_lines).strip()
            out_path = _get_outputs_dir(settings) / f"{fp.stem}_markitdown.md"
            out_path.write_text(md_text, encoding="utf-8")
            return {"ok": True, "skill_id": skill_id, "path": str(out_path), "text": md_text[:8000]}
        except Exception as exc:
            return {"ok": False, "skill_id": skill_id, "text": f"تعذر تحويل الملف لـ Markdown: {exc}"}

    # ── 3. Firecrawl-style Website Link Mapper ────────────────────────────────
    if skill_id == "github_pack.web_sitemap_links":
        url = str(p.get("url") or raw_input or "").strip()
        if not url:
            return {"ok": False, "skill_id": skill_id, "text": "أدخل رابط الموقع المطلوب استخراج روابطه."}
        if not url.startswith(("http://", "https://")):
            url = f"https://{url}"
        try:
            resp = httpx.get(url, timeout=14.0, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"})
            resp.raise_for_status()
            matches = re.findall(r'<a[^>]+href=["\']([^"\'#]+)["\'][^>]*>([\s\S]*?)</a>', resp.text, flags=re.I)
            links: list[str] = []
            seen: set[str] = set()
            for href, label in matches:
                abs_u = urllib.parse.urljoin(str(resp.url), href.strip())
                if not abs_u.startswith(("http://", "https://")) or abs_u in seen:
                    continue
                seen.add(abs_u)
                clean_lbl = " ".join(re.sub(r"<[^>]+>", "", html.unescape(label)).split())[:60]
                links.append(f"- {clean_lbl or abs_u}: {abs_u}")
                if len(links) >= 35:
                    break
            return {"ok": True, "skill_id": skill_id, "count": len(links), "text": "\n".join(links) or "لم يتم العثور على روابط."}
        except Exception as exc:
            return {"ok": False, "skill_id": skill_id, "text": f"تعذر قراءة روابط الموقع: {exc}"}

    # ── 4. RSS / Atom Feed Digest ─────────────────────────────────────────────
    if skill_id == "github_pack.rss_feed_digest":
        url = str(p.get("url") or raw_input or "").strip() or "https://hnrss.org/frontpage"
        try:
            r = httpx.get(url, timeout=14.0, follow_redirects=True)
            r.raise_for_status()
            root = ET.fromstring(r.content)
            items = root.findall(".//item")[:10]
            if not items:
                items = root.findall(".//{http://www.w3.org/2005/Atom}entry")[:10]
            lines: list[str] = []
            for it in items:
                title = (it.findtext("title") or it.findtext("{http://www.w3.org/2005/Atom}title") or "").strip()
                link_el = it.find("link")
                if link_el is None:
                    link_el = it.find("{http://www.w3.org/2005/Atom}link")
                link = (link_el.text or link_el.attrib.get("href", "") if link_el is not None else "").strip()
                if title:
                    lines.append(f"- {title} ({link})")
            return {"ok": True, "skill_id": skill_id, "count": len(lines), "text": "\n".join(lines) or "الخلاصة فارغة."}
        except Exception as exc:
            return {"ok": False, "skill_id": skill_id, "text": f"تعذر قراءة خلاصة RSS: {exc}"}

    # ── 5. arXiv Scientific Papers Search ─────────────────────────────────────
    if skill_id == "github_pack.arxiv_search":
        q = str(p.get("query") or raw_input or "").strip()
        if not q:
            return {"ok": False, "skill_id": skill_id, "text": "اكتب موضوع البحث العلمي المطلوب على arXiv."}
        try:
            r = httpx.get(
                "https://export.arxiv.org/api/query",
                params={"search_query": f"all:{q}", "start": 0, "max_results": 6},
                timeout=15.0,
            )
            r.raise_for_status()
            ns = {"a": "http://www.w3.org/2005/Atom"}
            root = ET.fromstring(r.content)
            out_lines: list[str] = []
            for ent in root.findall("a:entry", ns):
                t = " ".join((ent.findtext("a:title", "", ns) or "").split())
                summ = " ".join((ent.findtext("a:summary", "", ns) or "").split())[:220]
                authors = ", ".join((a.findtext("a:name", "", ns) or "") for a in ent.findall("a:author", ns)[:3])
                link = (ent.findtext("a:id", "", ns) or "").strip()
                out_lines.append(f"- **{t}** ({authors})\n  {link}\n  {summ}...")
            return {"ok": True, "skill_id": skill_id, "count": len(out_lines), "text": "\n\n".join(out_lines) or "مفيش أوراق مطابقة على arXiv."}
        except Exception as exc:
            return {"ok": False, "skill_id": skill_id, "text": f"تعذر البحث في arXiv: {exc}"}

    # ── 6. Wikipedia Instant Summary API ──────────────────────────────────────
    if skill_id == "github_pack.wiki_summary":
        topic = str(p.get("topic") or raw_input or "").strip()
        if not topic:
            return {"ok": False, "skill_id": skill_id, "text": "اكتب الموضوع المطلوب تلخيصه من ويكيبيديا."}
        has_ar = any("\u0600" <= c <= "\u06ff" for c in topic)
        langs = ("ar", "en") if has_ar else ("en", "ar")
        for lang in langs:
            try:
                slug = urllib.parse.quote(topic.replace(" ", "_"))
                r = httpx.get(
                    f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{slug}",
                    timeout=10.0,
                    headers={"User-Agent": "SoonyAI/1.0"},
                )
                if r.status_code == 200:
                    data = r.json()
                    extract = str(data.get("extract") or "").strip()
                    page_url = str((data.get("content_urls") or {}).get("desktop", {}).get("page", ""))
                    if extract:
                        return {"ok": True, "skill_id": skill_id, "url": page_url, "text": f"{data.get('title', topic)}:\n{extract}\n\nالمصدر: {page_url}"}
            except Exception:
                continue
        return {"ok": False, "skill_id": skill_id, "text": f"لم أجد مقالة ويكيبيديا مطابقة لـ «{topic}»."}

    # ── 7..13 Connected Accounts Cloud Skills ─────────────────────────────────
    if skill_id.startswith("accounts."):
        db, should_close = _open_db(settings)
        try:
            if skill_id == "accounts.gmail_send":
                parts = _split_pipe(raw_input, 3)
                to = str(p.get("to") or (parts[0] if len(parts) >= 1 else "")).strip()
                subj = str(p.get("subject") or (parts[1] if len(parts) >= 2 else "رسالة من سوني")).strip()
                body = str(p.get("body") or (parts[2] if len(parts) >= 3 else "")).strip()
                res = _run_async_sync(execute_account_action("gmail", "send_email", {"to": to, "subject": subj, "body": body}, db, settings))
                return {"ok": bool(res.get("ok")), "skill_id": skill_id, "text": str(res.get("text") or "")}

            if skill_id == "accounts.gmail_search":
                q = str(p.get("query") or raw_input or "").strip()
                res = _run_async_sync(execute_account_action("gmail", "search_emails", {"query": q, "limit": int(p.get("limit") or 6)}, db, settings))
                return {"ok": bool(res.get("ok")), "skill_id": skill_id, "text": str(res.get("text") or "")}

            if skill_id == "accounts.github_repos":
                uname = str(p.get("username") or raw_input or "").strip()
                res = _run_async_sync(execute_account_action("github", "list_repos", {"username": uname}, db, settings))
                return {"ok": bool(res.get("ok")), "skill_id": skill_id, "text": str(res.get("text") or "")}

            if skill_id == "accounts.github_create_issue":
                parts = _split_pipe(raw_input, 3)
                repo = str(p.get("repo") or (parts[0] if len(parts) >= 1 else "")).strip()
                title = str(p.get("title") or (parts[1] if len(parts) >= 2 else "")).strip()
                body = str(p.get("body") or (parts[2] if len(parts) >= 3 else "")).strip()
                if not repo or not title:
                    return {"ok": False, "skill_id": skill_id, "text": "أدخل البيانات بالصيغة: owner/repo|عنوان الـ Issue|التفاصيل"}
                res = _run_async_sync(execute_account_action("github", "create_issue", {"repo": repo, "title": title, "body": body}, db, settings))
                return {"ok": bool(res.get("ok")), "skill_id": skill_id, "text": str(res.get("text") or "")}

            if skill_id == "accounts.telegram_send":
                parts = _split_pipe(raw_input, 2)
                msg_txt = str(p.get("text") or (parts[1] if len(parts) == 2 and parts[0].lstrip("-").isdigit() else raw_input)).strip()
                cid = str(p.get("chat_id") or (parts[0] if len(parts) == 2 and (parts[0].lstrip("-").isdigit() or parts[0].startswith("@")) else "")).strip()
                res = _run_async_sync(execute_account_action("telegram", "send_message", {"text": msg_txt, "chat_id": cid}, db, settings))
                return {"ok": bool(res.get("ok")), "skill_id": skill_id, "text": str(res.get("text") or "")}

            if skill_id == "accounts.webhook_post":
                parts = _split_pipe(raw_input, 2)
                plat = str(p.get("platform") or (parts[0].lower() if len(parts) == 2 and parts[0].strip().lower() in {"discord", "slack"} else "discord")).strip()
                txt = str(p.get("text") or (parts[1] if len(parts) == 2 and parts[0].strip().lower() in {"discord", "slack"} else raw_input)).strip()
                res = _run_async_sync(execute_account_action(plat, "send_message", {"text": txt}, db, settings))
                return {"ok": bool(res.get("ok")), "skill_id": skill_id, "text": str(res.get("text") or "")}

            if skill_id == "accounts.notion_append":
                parts = _split_pipe(raw_input, 2)
                if raw_input.lower().startswith("search:"):
                    res = _run_async_sync(execute_account_action("notion", "search", {"query": raw_input[7:].strip()}, db, settings))
                else:
                    title = str(p.get("title") or (parts[0] if len(parts) >= 1 and parts[0] else "ملاحظة من سوني")).strip()
                    content = str(p.get("content") or (parts[1] if len(parts) >= 2 else raw_input)).strip()
                    res = _run_async_sync(execute_account_action("notion", "create_page", {"title": title, "content": content}, db, settings))
                return {"ok": bool(res.get("ok")), "skill_id": skill_id, "text": str(res.get("text") or "")}

            if skill_id == "accounts.instabox_boxes":
                res = _run_async_sync(execute_account_action("instabox", "list_boxes", {}, db, settings))
                return {"ok": bool(res.get("ok")), "skill_id": skill_id, "machines": res.get("machines", []), "text": str(res.get("text") or "")}

            if skill_id == "accounts.instabox_exec":
                parts = _split_pipe(raw_input, 2)
                if p.get("cmd"):
                    box_name = str(p.get("box") or "").strip()
                    cmd = str(p.get("cmd") or "").strip()
                elif len(parts) == 2 and parts[0].strip() and " " not in parts[0].strip():
                    box_name, cmd = parts[0].strip(), parts[1].strip()
                else:
                    box_name, cmd = str(p.get("box") or "").strip(), raw_input.strip()
                res = _run_async_sync(execute_account_action("instabox", "exec", {"box": box_name, "cmd": cmd, "cwd": p.get("cwd", "")}, db, settings))
                return {"ok": bool(res.get("ok")), "skill_id": skill_id, "text": str(res.get("text") or "")}

            if skill_id == "accounts.instabox_create":
                parts = _split_pipe(raw_input, 2)
                name = str(p.get("name") or (parts[0] if parts and parts[0] else "")).strip()
                tmpl = str(p.get("template") or (parts[1] if len(parts) >= 2 and parts[1] else "agent-browser")).strip()
                res = _run_async_sync(execute_account_action("instabox", "create_box", {"name": name, "template": tmpl}, db, settings))
                return {"ok": bool(res.get("ok")), "skill_id": skill_id, "text": str(res.get("text") or "")}
        finally:
            if should_close:
                db.close()

    # ── 14. GitHub Repository Search ──────────────────────────────────────────
    if skill_id == "github_pack.github_search":
        q = str(p.get("query") or raw_input or "").strip()
        if not q:
            return {"ok": False, "skill_id": skill_id, "text": "اكتب الكلمة البحثية لاستكشاف مستودعات GitHub."}
        headers = {"Accept": "application/vnd.github+json"}
        db, _ = _open_db(settings)
        try:
            tok = get_provider_creds("github", db, settings).get("token", "")
            if tok:
                headers["Authorization"] = f"Bearer {tok}"
        finally:
            db.close()
        try:
            r = httpx.get("https://api.github.com/search/repositories", params={"q": q, "sort": "stars", "per_page": 8}, headers=headers, timeout=14.0)
            r.raise_for_status()
            items = r.json().get("items", [])
            lines = [
                f"- **{it['full_name']}** (★ {it.get('stargazers_count', 0):,} · {it.get('language') or 'code'}) — {(it.get('description') or '')[:90]}\n  {it.get('html_url')}"
                for it in items
            ]
            return {"ok": True, "skill_id": skill_id, "count": len(lines), "text": "\n".join(lines) or "لا توجد مستودعات مطابقة."}
        except Exception as exc:
            return {"ok": False, "skill_id": skill_id, "text": f"تعذر البحث في GitHub: {exc}"}

    # ── 15. GitHub Repo README Analyzer ───────────────────────────────────────
    if skill_id == "github_pack.github_readme":
        repo = str(p.get("repo") or raw_input or "").strip()
        repo = repo.replace("https://github.com/", "").strip("/")
        parts = [x for x in repo.split("/") if x]
        if len(parts) < 2:
            return {"ok": False, "skill_id": skill_id, "text": "أدخل اسم المستودع بالصيغة: owner/repo (مثل microsoft/markitdown)."}
        slug = f"{parts[0]}/{parts[1]}"
        for branch in ("main", "master", "HEAD"):
            try:
                r = httpx.get(f"https://raw.githubusercontent.com/{slug}/{branch}/README.md", timeout=12.0, follow_redirects=True)
                if r.status_code == 200 and r.text.strip():
                    return {"ok": True, "skill_id": skill_id, "repo": slug, "text": f"# {slug}/README.md ({branch})\n\n{r.text[:6000]}"}
            except Exception:
                continue
        return {"ok": False, "skill_id": skill_id, "text": f"تعذر جلب README لمشروع {slug}."}

    # ── 16. Git Clone Repo to Local Outputs/Projects ──────────────────────────
    if skill_id == "github_pack.git_clone":
        if not shutil.which("git"):
            return {"ok": False, "skill_id": skill_id, "text": "أداة git غير مثبتة على الجهاز حالياً."}
        repo = str(p.get("repo") or raw_input or "").strip()
        if not repo:
            return {"ok": False, "skill_id": skill_id, "text": "أدخل رابط GitHub أو owner/repo للاستنساخ."}
        if not repo.startswith(("http://", "https://")) and "/" in repo:
            repo = f"https://github.com/{repo.strip('/')}.git"
        repo_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", repo.rstrip("/").split("/")[-1].replace(".git", "")) or "repo"
        dest_root = _get_outputs_dir(settings) / "repos"
        dest_root.mkdir(parents=True, exist_ok=True)
        dest = dest_root / repo_name
        if dest.exists():
            dest = dest_root / f"{repo_name}_{int(datetime.now().timestamp())}"
        res = subprocess.run(["git", "clone", "--depth", "1", repo, str(dest)], capture_output=True, text=True, timeout=90)
        if res.returncode == 0:
            return {"ok": True, "skill_id": skill_id, "path": str(dest), "text": f"تم استنساخ المستودع بنجاح داخل: {dest}"}
        return {"ok": False, "skill_id": skill_id, "text": f"تعذر الاستنساخ: {(res.stderr or res.stdout)[:300]}"}

    # ── 17. PyPI & NPM Package Inspector (Context7 style) ─────────────────────
    if skill_id == "github_pack.pypi_npm_lookup":
        pkg = str(p.get("package") or raw_input or "").strip()
        if not pkg:
            return {"ok": False, "skill_id": skill_id, "text": "أدخل اسم المكتبة المطلوب فحصها (مثل fastapi أو npm:react)."}
        eco = "npm" if pkg.lower().startswith("npm:") else "pypi"
        clean_pkg = pkg.split(":", 1)[1].strip() if ":" in pkg else pkg
        try:
            if eco == "npm":
                r = httpx.get(f"https://registry.npmjs.org/{urllib.parse.quote(clean_pkg)}/latest", timeout=10.0)
                if r.status_code == 200:
                    d = r.json()
                    return {"ok": True, "skill_id": skill_id, "text": f"[NPM] {d.get('name')} v{d.get('version')}\nالوصف: {d.get('description', '')}\nالرخصة: {d.get('license', '')}"}
            else:
                r = httpx.get(f"https://pypi.org/pypi/{urllib.parse.quote(clean_pkg)}/json", timeout=10.0)
                if r.status_code == 200:
                    info = r.json().get("info", {})
                    return {"ok": True, "skill_id": skill_id, "text": f"[PyPI] {info.get('name')} v{info.get('version')}\nالوصف: {info.get('summary', '')}\nيتطلب Python: {info.get('requires_python', 'any')}\nالرابط: {info.get('home_page') or info.get('project_url')}"}
                # Fallback check NPM if not on PyPI
                r_npm = httpx.get(f"https://registry.npmjs.org/{urllib.parse.quote(clean_pkg)}/latest", timeout=10.0)
                if r_npm.status_code == 200:
                    d = r_npm.json()
                    return {"ok": True, "skill_id": skill_id, "text": f"[NPM] {d.get('name')} v{d.get('version')}\nالوصف: {d.get('description', '')}"}
            return {"ok": False, "skill_id": skill_id, "text": f"لم أجد الحزمة «{clean_pkg}» على PyPI أو NPM."}
        except Exception as exc:
            return {"ok": False, "skill_id": skill_id, "text": f"تعذر فحص الحزمة: {exc}"}

    # ── 18. Python Sandbox Executor (OpenInterpreter style) ───────────────────
    if skill_id == "github_pack.python_sandbox":
        code = str(p.get("code") or raw_input or "").strip()
        if not code:
            return {"ok": False, "skill_id": skill_id, "text": "أدخل كود Python المطلوب تشغيله."}
        if len(code) > 8000:
            return {"ok": False, "skill_id": skill_id, "text": "الكود أطول من الحد المسموح (8000 حرف)."}
        with tempfile.NamedTemporaryFile("w", suffix=".py", encoding="utf-8", delete=False) as tf:
            tf.write(code)
            script_path = tf.name
        try:
            proc = subprocess.run([sys.executable, script_path], capture_output=True, text=True, timeout=15)
            out = (proc.stdout or "").strip()
            err = (proc.stderr or "").strip()
            txt = f"exit={proc.returncode}\n{out}" + (f"\n[stderr]\n{err}" if err else "")
            return {"ok": proc.returncode == 0, "skill_id": skill_id, "text": txt.strip()[:4000] or "تم التنفيذ بدون مخرجات نصية."}
        except Exception as exc:
            return {"ok": False, "skill_id": skill_id, "text": f"تعذر تشغيل السكربت: {exc}"}
        finally:
            try:
                Path(script_path).unlink(missing_ok=True)
            except Exception:
                pass

    # ── 19. Project Code Metrics & Stack Analyzer ─────────────────────────────
    if skill_id == "github_pack.code_metrics":
        folder = str(p.get("path") or raw_input or "").strip().strip('"')
        if not folder or not is_path_allowed(folder, settings):
            return {"ok": False, "skill_id": skill_id, "text": "حدد مسار مجلد مشروع داخل المجلدات المسموحة."}
        root = Path(folder)
        if not root.exists() or not root.is_dir():
            return {"ok": False, "skill_id": skill_id, "text": "المجلد غير موجود."}
        skip_dirs = {".git", "node_modules", ".venv", "venv", "dist", "build", "__pycache__", ".pytest_cache"}
        ext_counts: dict[str, int] = {}
        ext_lines: dict[str, int] = {}
        total_files = 0
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in skip_dirs]
            for fn in filenames:
                total_files += 1
                fp = Path(dirpath) / fn
                ext = fp.suffix.lower() or "(no-ext)"
                ext_counts[ext] = ext_counts.get(ext, 0) + 1
                if ext in {".py", ".ts", ".tsx", ".js", ".jsx", ".css", ".html", ".json", ".md", ".rs", ".go", ".java"}:
                    try:
                        if fp.stat().st_size <= 512_000:
                            ext_lines[ext] = ext_lines.get(ext, 0) + len(fp.read_text(encoding="utf-8", errors="replace").splitlines())
                    except Exception:
                        pass
                if total_files >= 4000:
                    break
        top_langs = sorted(ext_lines.items(), key=lambda x: x[1], reverse=True)[:8]
        total_loc = sum(ext_lines.values())
        summary = f"المشروع: {root.name} | إجمالي الملفات: {total_files} | أسطر الكود المقروءة: {total_loc:,}\n" + "\n".join(
            f"- {ext}: {ext_counts.get(ext, 0)} ملف · {loc:,} سطر" for ext, loc in top_langs
        )
        return {"ok": True, "skill_id": skill_id, "files": total_files, "loc": total_loc, "text": summary}

    # ── 20. Mem0 Persistent Long-Term Memory Save ─────────────────────────────
    if skill_id == "github_pack.mem0_save":
        parts = _split_pipe(raw_input, 2)
        cat = parts[0] if len(parts) == 2 and len(parts[0]) <= 30 else str(p.get("category") or "mem0")
        fact = parts[1] if len(parts) == 2 and len(parts[0]) <= 30 else str(p.get("content") or raw_input).strip()
        if not fact:
            return {"ok": False, "skill_id": skill_id, "text": "اكتب المعلومة المطلوب حفظها في الذاكرة طويلة المدى."}
        db, _ = _open_db(settings)
        try:
            mem = db.add_memory(content=fact, tier="core", category=cat)
            return {"ok": True, "skill_id": skill_id, "memory": mem, "text": f"تم حفظ المعلومة في الذاكرة الدائمة [{cat}]: {fact}"}
        finally:
            db.close()

    # ── 21. Mem0 Semantic / Cross-Store Recall ────────────────────────────────
    if skill_id == "github_pack.mem0_recall":
        q = str(p.get("query") or raw_input or "").strip()
        db, _ = _open_db(settings)
        try:
            res = db.search_all(q)
            mems = res.get("memories", [])
            sess = res.get("sessions", [])
            outs = res.get("outputs", [])
            lines = (
                [f"[ذاكرة:{m.get('category', '')}] {m.get('content', '')}" for m in mems]
                + [f"[جلسة] {s.get('title', '')}" for s in sess]
                + [f"[مخرج] {o.get('title', '')} ({o.get('file_path', '')})" for o in outs]
            )
            return {"ok": True, "skill_id": skill_id, "count": len(lines), "text": "\n".join(lines) or "لا توجد ذكريات أو نتائج مطابقة."}
        finally:
            db.close()

    # ── 22. Local RAG Multi-File Folder Q&A ───────────────────────────────────
    if skill_id == "github_pack.local_rag_qa":
        parts = _split_pipe(raw_input, 2)
        folder = str(p.get("path") or (parts[0] if len(parts) == 2 else settings.outputs_dir or "")).strip().strip('"')
        question = str(p.get("query") or (parts[1] if len(parts) == 2 else raw_input)).strip()
        if not folder or not is_path_allowed(folder, settings):
            return {"ok": False, "skill_id": skill_id, "text": "أدخل مسار_المجلد|السؤال داخل المجلدات المسموحة."}
        if not question:
            return {"ok": False, "skill_id": skill_id, "text": "أدخل السؤال أو الكلمات المطلوبة للبحث في المجلد."}
        terms = [w.lower() for w in re.findall(r"[A-Za-z0-9_\u0621-\u064a]{2,}", question)]
        scored: list[tuple[int, str, str]] = []
        root = Path(folder)
        for fp in list(root.rglob("*"))[:500]:
            if not fp.is_file() or fp.suffix.lower() not in {".txt", ".md", ".py", ".ts", ".tsx", ".json", ".csv"}:
                continue
            try:
                content = fp.read_text(encoding="utf-8", errors="replace")[:30000]
                low = content.lower()
                score = sum(low.count(t) for t in terms)
                if score > 0:
                    first_pos = min((low.find(t) for t in terms if low.find(t) >= 0), default=0)
                    excerpt = " ".join(content[max(0, first_pos - 80) : first_pos + 280].split())
                    scored.append((score, fp.name, excerpt))
            except Exception:
                continue
        scored.sort(key=lambda x: x[0], reverse=True)
        top = [f"- **{fn}** (تطابق {sc}): {ex}" for sc, fn, ex in scored[:6]]
        return {"ok": True, "skill_id": skill_id, "count": len(top), "text": "\n\n".join(top) or "لا توجد مقاطع مطابقة في هذا المجلد."}

    # ── 23. Prompt Architect (Fabric Style System Prompt Generator) ───────────
    if skill_id == "github_pack.prompt_architect":
        goal_desc = str(p.get("goal") or raw_input or "").strip()
        if not goal_desc:
            return {"ok": False, "skill_id": skill_id, "text": "اكتب الفكرة أو المهمة المطلوب تصميم Prompt هندسي احترافي لها."}
        prompt_out = (
            "# SYSTEM & TASK ARCHITECT PROMPT\n"
            f"## 1. الدور (Role)\nأنت خبير متخصص رفيع المستوى في تنفيذ: {goal_desc}.\n\n"
            "## 2. السياق والهدف (Context & Objective)\n"
            f"المطلوب إنتاج مخرج عملي ودقيق 100% يغطي: «{goal_desc}» بدون حشو أو افتراضات غير موثقة.\n\n"
            "## 3. القيود والقواعد (Constraints)\n"
            "- التزم بالدقة التقنية والوضوح والترتيب المنطقي.\n"
            "- لو ظهرت بيانات ناقصة، وضّح الفرضيات بدقة أو اسأل سؤالاً واحداً مركزاً.\n"
            "- أعط أمثلة تطبيقية حقيقية قابلة للتنفيذ فوراً.\n\n"
            "## 4. شكل الإخراج (Output Format)\n"
            "- ملخص تنفيذي في 3 نقط\n- الخطوات / الكود / الخطة المفصلة\n- قائمة تحقق نهائية (Checklist)\n"
        )
        return {"ok": True, "skill_id": skill_id, "text": prompt_out}

    # ── 24. SQLite Read-Only Inspector & Query Runner ─────────────────────────
    if skill_id == "github_pack.sqlite_query":
        parts = _split_pipe(raw_input, 2)
        db_file = str(p.get("path") or (parts[0] if parts else "")).strip().strip('"')
        sql = str(p.get("sql") or (parts[1] if len(parts) >= 2 else "")).strip()
        if not db_file or not is_path_allowed(db_file, settings):
            return {"ok": False, "skill_id": skill_id, "text": "أدخل مسار_القاعدة.db|SELECT ... داخل المجلدات المسموحة."}
        if not Path(db_file).exists():
            return {"ok": False, "skill_id": skill_id, "text": "ملف قاعدة البيانات غير موجود."}
        q_sql = sql or "SELECT name, type FROM sqlite_master WHERE type IN ('table','view') ORDER BY name;"
        if not q_sql.lstrip().lower().startswith(("select ", "pragma ", "with ", "explain ")):
            return {"ok": False, "skill_id": skill_id, "text": "مسموح فقط باستعلامات القراءة (SELECT / PRAGMA / WITH)."}
        try:
            uri = Path(db_file).resolve().as_uri() + "?mode=ro"
            conn = sqlite3.connect(uri, uri=True)
            conn.row_factory = sqlite3.Row
            rows = [dict(r) for r in conn.execute(q_sql).fetchmany(30)]
            conn.close()
            return {"ok": True, "skill_id": skill_id, "rows": len(rows), "text": json.dumps(rows, ensure_ascii=False, indent=2)[:5000]}
        except Exception as exc:
            return {"ok": False, "skill_id": skill_id, "text": f"خطأ في استعلام SQL: {exc}"}

    # ── 25. Secret Scanner (Gitleaks style) ───────────────────────────────────
    if skill_id == "github_pack.secret_scanner":
        folder = str(p.get("path") or raw_input or "").strip().strip('"')
        if not folder or not is_path_allowed(folder, settings):
            return {"ok": False, "skill_id": skill_id, "text": "حدد مسار المجلد المطلوب فحصه أمنياً."}
        root = Path(folder)
        if not root.exists():
            return {"ok": False, "skill_id": skill_id, "text": "المسار غير موجود."}
        findings: list[str] = []
        skip_dirs = {".git", "node_modules", ".venv", "dist", "build", "__pycache__"}
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in skip_dirs]
            for fn in filenames:
                fp = Path(dirpath) / fn
                if fp.suffix.lower() not in {".py", ".ts", ".tsx", ".js", ".env", ".json", ".yml", ".yaml", ".txt", ".md"}:
                    continue
                try:
                    if fp.stat().st_size > 512_000:
                        continue
                    txt = fp.read_text(encoding="utf-8", errors="replace")
                    for label, pat in _SECRET_PATTERNS:
                        for m in pat.finditer(txt):
                            raw_tok = m.group(0)
                            masked = f"{raw_tok[:5]}****"
                            findings.append(f"- [{label}] في {fp.name}: `{masked}`")
                except Exception:
                    continue
        if findings:
            return {"ok": True, "skill_id": skill_id, "count": len(findings), "text": f"لقيت {len(findings)} مفاتيح أو أسرار محتملة:\n" + "\n".join(findings[:25])}
        return {"ok": True, "skill_id": skill_id, "count": 0, "text": f"الفحص الأمني سليم 100% — لا توجد مفاتيح API مكشوفة في {root.name}."}

    # ── 26. Fetch MCP HTTP Client (GET/POST REST APIs) ────────────────────────
    if skill_id == "github_pack.http_fetch":
        parts = _split_pipe(raw_input, 3)
        if len(parts) >= 2 and parts[0].upper() in {"GET", "POST", "PUT", "DELETE", "PATCH"}:
            method, url = parts[0].upper(), parts[1]
            body_raw = parts[2] if len(parts) >= 3 else ""
        else:
            method = str(p.get("method") or "GET").upper()
            url = str(p.get("url") or raw_input or "").strip()
            body_raw = str(p.get("body") or "").strip()
        if not url.startswith(("http://", "https://")):
            return {"ok": False, "skill_id": skill_id, "text": "أدخل رابط يبدأ بـ https:// أو الصيغة: METHOD|URL|JSON_BODY"}
        parsed_u = urllib.parse.urlparse(url)
        if parsed_u.hostname in {"169.254.169.254", "metadata.google.internal"}:
            return {"ok": False, "skill_id": skill_id, "text": "محظور الوصول لعنوان Metadata الداخلي."}
        try:
            req_kw: dict[str, Any] = {"timeout": 15.0, "follow_redirects": True}
            if body_raw:
                try:
                    req_kw["json"] = json.loads(body_raw)
                except Exception:
                    req_kw["content"] = body_raw
            r = httpx.request(method, url, **req_kw)
            return {"ok": r.status_code < 400, "skill_id": skill_id, "status": r.status_code, "text": f"HTTP {r.status_code} ({len(r.content)} bytes)\n\n{r.text[:4500]}"}
        except Exception as exc:
            return {"ok": False, "skill_id": skill_id, "text": f"تعذر تنفيذ طلب HTTP: {exc}"}

    # ── 27. JSON -> Clean Excel / CSV Exporter ────────────────────────────────
    if skill_id == "github_pack.json_to_csv_excel":
        src = str(p.get("input") or p.get("data") or raw_input or "").strip()
        if not src:
            return {"ok": False, "skill_id": skill_id, "text": "أدخل مصفوفة JSON أو مسار ملف .json مسموح."}
        try:
            if not src.lstrip().startswith("[") and Path(src.strip('"')).exists():
                fp = Path(src.strip('"'))
                if not is_path_allowed(str(fp), settings):
                    return {"ok": False, "skill_id": skill_id, "text": "المسار خارج المجلدات المسموحة."}
                rows = json.loads(fp.read_text(encoding="utf-8", errors="replace"))
            else:
                rows = json.loads(src)
            if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
                return {"ok": False, "skill_id": skill_id, "text": "البيانات لازم تكون مصفوفة JSON من كائنات [{...}, ...]."}
            headers_list = list(dict.fromkeys(k for r in rows for k in r.keys()))
            import openpyxl

            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Data"
            ws.append(headers_list)
            for row in rows[:2000]:
                ws.append([row.get(h, "") for h in headers_list])
            out_p = _get_outputs_dir(settings) / f"json_export_{int(datetime.now().timestamp())}.xlsx"
            wb.save(str(out_p))
            return {"ok": True, "skill_id": skill_id, "path": str(out_p), "rows": len(rows), "text": f"تم تصدير {len(rows)} صف من JSON إلى ملف Excel جاهز: {out_p}"}
        except Exception as exc:
            return {"ok": False, "skill_id": skill_id, "text": f"تعذر تحويل JSON لجدول: {exc}"}

    # ── 28. Interactive HTML Report / Dashboard Generator ─────────────────────
    if skill_id == "github_pack.interactive_html_report":
        parts = _split_pipe(raw_input, 2)
        title = str(p.get("title") or (parts[0] if len(parts) == 2 else "تقرير سوني التفاعلي")).strip()
        body_md = str(p.get("content") or (parts[1] if len(parts) == 2 else raw_input)).strip() or "محتوى جاهز للعرض."
        safe_title = html.escape(title)
        safe_body = html.escape(body_md).replace("\n", "<br/>")
        html_doc = (
            "<!doctype html><html lang='ar' dir='rtl'><head><meta charset='utf-8'/>"
            f"<title>{safe_title}</title>"
            "<style>body{font-family:system-ui,-apple-system,sans-serif;background:#0a0b0e;color:#f3f4f6;margin:0;padding:40px}"
            ".card{max-width:860px;margin:auto;background:linear-gradient(145deg,#14171f,#0f1117);border:1px solid rgba(255,115,0,.3);"
            "border-radius:24px;padding:32px;box-shadow:0 24px 60px rgba(0,0,0,.6)}h1{color:#ff841f;margin-top:0}p{line-height:1.9;font-size:16px}</style>"
            f"</head><body><div class='card'><h1>{safe_title}</h1><p>{safe_body}</p></div></body></html>"
        )
        slug = re.sub(r"[^A-Za-z0-9_\u0621-\u064a-]+", "_", title)[:40] or "report"
        out_p = _get_outputs_dir(settings) / f"{slug}_{int(datetime.now().timestamp())}.html"
        out_p.write_text(html_doc, encoding="utf-8")
        return {"ok": True, "skill_id": skill_id, "path": str(out_p), "text": f"تم إنشاء التقرير التفاعلي HTML وحفظه في: {out_p}"}

    # ── 29. Dev Environment Doctor ────────────────────────────────────────────
    if skill_id == "github_pack.env_doctor":
        tools = (
            ("python", [sys.executable, "--version"]),
            ("node", ["node", "--version"]),
            ("npm", ["npm", "--version"]),
            ("git", ["git", "--version"]),
            ("docker", ["docker", "--version"]),
            ("ollama", ["ollama", "--version"]),
            ("ffmpeg", ["ffmpeg", "-version"]),
            ("winget", ["winget", "--version"]),
        )
        lines: list[str] = []
        found = 0
        for name, cmd in tools:
            exe = cmd[0] if os.path.isabs(cmd[0]) else shutil.which(cmd[0])
            if not exe:
                lines.append(f"- {name}: غير مثبت")
                continue
            found += 1
            try:
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=4, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                ver = ((res.stdout or res.stderr or "").splitlines()[0] if (res.stdout or res.stderr) else "متاح").strip()[:70]
            except Exception:
                ver = "متاح"
            lines.append(f"- {name}: ✓ {ver}")
        return {"ok": True, "skill_id": skill_id, "found": found, "text": "\n".join(lines)}

    # ── 30. YouTube Video Info & Transcript Extractor ─────────────────────────
    if skill_id == "github_pack.youtube_transcript":
        yt_url = str(p.get("url") or raw_input or "").strip()
        if not yt_url or ("youtube.com" not in yt_url and "youtu.be" not in yt_url):
            return {"ok": False, "skill_id": skill_id, "text": "أدخل رابط فيديو YouTube صحيح."}
        try:
            meta_r = httpx.get("https://www.youtube.com/oembed", params={"url": yt_url, "format": "json"}, timeout=10.0)
            title, author = "", ""
            if meta_r.status_code == 200:
                md = meta_r.json()
                title = str(md.get("title") or "")
                author = str(md.get("author_name") or "")
            page_r = httpx.get(yt_url, timeout=12.0, follow_redirects=True, headers={"Accept-Language": "ar,en;q=0.9", "User-Agent": "Mozilla/5.0"})
            cap_m = re.search(r'"captionTracks":(\[[\s\S]*?\])', page_r.text)
            transcript_txt = ""
            if cap_m:
                tracks = json.loads(cap_m.group(1))
                base_u = tracks[0].get("baseUrl", "") if tracks else ""
                if base_u:
                    tr_r = httpx.get(base_u, timeout=12.0)
                    if tr_r.status_code == 200:
                        root = ET.fromstring(tr_r.content)
                        transcript_txt = " ".join(html.unescape((el.text or "").strip()) for el in root.findall(".//text") if el.text)[:6000]
            out = f"العنوان: {title or 'فيديو يوتيوب'}\nالقناة: {author or 'غير معروف'}\nالرابط: {yt_url}"
            if transcript_txt:
                out += f"\n\nالنص المستخرج:\n{transcript_txt}"
            else:
                out += "\n\n(لم يتم العثور على ترجمة نصية CC متاحة لهذا الفيديو)."
            return {"ok": True, "skill_id": skill_id, "title": title, "text": out}
        except Exception as exc:
            return {"ok": False, "skill_id": skill_id, "text": f"تعذر استخراج بيانات الفيديو: {exc}"}

    # ── 31. AI Image Generation Studio ────────────────────────────────────────
    if skill_id == "creative.generate_image":
        from agent.creative import generate_image_file

        prompt_txt = str(p.get("prompt") or p.get("goal") or raw_input or "").strip()
        res = _run_async_sync(
            generate_image_file(prompt_txt, settings=settings, open_visible=bool(p.get("visible", False)))
        )
        out_p = str(res.get("path") or "")
        if res.get("ok") and out_p:
            try:
                db_m, _ = _open_db(settings)
                try:
                    db_m.upsert_media_artifact("image", out_p, title=prompt_txt[:80], prompt=prompt_txt)
                finally:
                    db_m.close()
            except Exception:
                pass
        return {
            "ok": bool(res.get("ok")),
            "skill_id": skill_id,
            "path": out_p,
            "base64_png": res.get("base64_png", ""),
            "text": str(res.get("text") or ""),
        }

    # ── 31B. AI Video Generation Studio ───────────────────────────────────────
    if skill_id == "creative.generate_video":
        from agent.creative import generate_video_file
        from logging_hub import EventHub
        from router.llm_router import LLMRouter

        prompt_txt = str(p.get("prompt") or p.get("goal") or raw_input or "").strip()
        dur = int(p.get("duration_sec") or p.get("duration") or 8)
        editor_app = str(p.get("editor_app") or "").strip()
        tmp_hub = EventHub()
        tmp_router = LLMRouter(tmp_hub)
        res = _run_async_sync(
            generate_video_file(
                prompt_txt,
                settings=settings,
                hub=tmp_hub,
                router=tmp_router,
                duration_sec=max(4, min(30, dur)),
                open_visible=bool(p.get("visible", False)),
                editor_app=editor_app,
            )
        )
        out_p = str(res.get("path") or "")
        if res.get("ok") and out_p:
            try:
                db_m, _ = _open_db(settings)
                try:
                    db_m.upsert_media_artifact(
                        "video",
                        out_p,
                        title=prompt_txt[:80],
                        prompt=prompt_txt,
                        metadata={"provider": res.get("provider", ""), "duration_sec": res.get("duration_sec", dur)},
                    )
                finally:
                    db_m.close()
            except Exception:
                pass
        return {
            "ok": bool(res.get("ok")),
            "skill_id": skill_id,
            "path": out_p,
            "media_type": "video",
            "provider": res.get("provider", ""),
            "duration_sec": res.get("duration_sec", dur),
            "text": str(res.get("text") or ""),
        }

    # ── 32. Code Reader & Symbol Map Inspector ────────────────────────────────
    if skill_id == "code.inspect_file":
        import ast as _ast

        parts = _split_pipe(raw_input, 3)
        target = str(p.get("path") or (parts[0] if parts else "")).strip().strip('"')
        if not target or not is_path_allowed(target, settings):
            return {"ok": False, "skill_id": skill_id, "text": "حدد مسار ملف الكود داخل المجلدات المسموحة."}
        fp = Path(target)
        if not fp.exists() or not fp.is_file():
            return {"ok": False, "skill_id": skill_id, "text": f"الملف غير موجود: {target}"}
        raw_code = fp.read_text(encoding="utf-8", errors="replace")
        lines = raw_code.splitlines()

        start_l = int(p.get("start_line") or (parts[1] if len(parts) >= 2 and parts[1].isdigit() else 1))
        end_l = int(p.get("end_line") or (parts[2] if len(parts) >= 3 and parts[2].isdigit() else min(len(lines), start_l + 159)))
        start_l = max(1, start_l)
        end_l = max(start_l, min(len(lines), end_l))

        symbols: list[str] = []
        if fp.suffix.lower() == ".py":
            try:
                tree = _ast.parse(raw_code)
                for node in _ast.walk(tree):
                    if isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.ClassDef)):
                        end_no = getattr(node, "end_lineno", node.lineno)
                        kind_s = "class" if isinstance(node, _ast.ClassDef) else ("async def" if isinstance(node, _ast.AsyncFunctionDef) else "def")
                        symbols.append(f"L{node.lineno}-L{end_no}: {kind_s} {node.name}")
                symbols.sort(key=lambda s: int(s.split("-", 1)[0][1:]))
            except SyntaxError:
                pass
        if not symbols:
            symbols = [
                f"L{idx}: {ln.strip()}"
                for idx, ln in enumerate(lines, start=1)
                if re.match(r"^(?:async\s+def|def|class|export\s+(?:async\s+)?function|function|interface|const\s+\w+\s*=)", ln.strip())
            ]

        slice_lines = lines[start_l - 1 : end_l]
        numbered = "\n".join(f"{idx:>4}: {ln}" for idx, ln in enumerate(slice_lines, start=start_l))
        header = f"الملف: {fp.name} ({len(lines)} سطر | عرض L{start_l}-L{end_l})\n"
        if symbols:
            header += "الدوال والرموز المكتشفة:\n" + "\n".join(symbols[:35]) + "\n\n"
        return {"ok": True, "skill_id": skill_id, "lines": len(lines), "symbols": len(symbols), "text": (header + numbered)[:8500]}

    # ── 33. Code Patcher & File Editor ────────────────────────────────────────
    if skill_id == "code.patch_file":
        import ast as _ast

        parts = _split_pipe(raw_input, 3)
        mode_write = len(parts) == 3 and parts[0].lower() == "write"
        target = str(p.get("path") or (parts[1] if mode_write else (parts[0] if parts else ""))).strip().strip('"')
        if not target or not is_path_allowed(target, settings):
            return {"ok": False, "skill_id": skill_id, "text": "الصيغة: مسار_الكود|النص_القديم|النص_الجديد أو write|مسار_جديد|الكود"}
        fp = Path(target)
        try:
            if mode_write or ("code" in p and not fp.exists()):
                code_body = str(p.get("code") or parts[2])
                if fp.suffix.lower() == ".py":
                    try:
                        _ast.parse(code_body)
                    except SyntaxError as sexc:
                        return {"ok": False, "skill_id": skill_id, "text": f"تم إيقاف الكتابة لوجود خطأ Syntax في Python بسطر {sexc.lineno}: {sexc.msg}"}
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_text(code_body, encoding="utf-8")
                return {"ok": True, "skill_id": skill_id, "path": str(fp), "text": f"تم حفظ ملف الكود بنجاح: {fp}"}
            if not fp.exists():
                return {"ok": False, "skill_id": skill_id, "text": f"الملف غير موجود: {fp}"}
            old_s = str(p.get("old") or (parts[1] if len(parts) >= 2 else ""))
            new_s = str(p.get("new") or (parts[2] if len(parts) >= 3 else ""))
            if not old_s:
                return {"ok": False, "skill_id": skill_id, "text": "حدد النص القديم والمطلوب استبداله: path|old|new"}
            cur = fp.read_text(encoding="utf-8", errors="replace")
            if old_s not in cur:
                return {"ok": False, "skill_id": skill_id, "text": "النص القديم غير موجود بالملف."}
            updated_txt = cur.replace(old_s, new_s) if bool(p.get("replace_all", False)) else cur.replace(old_s, new_s, 1)
            if fp.suffix.lower() == ".py":
                try:
                    _ast.parse(updated_txt)
                except SyntaxError as sexc:
                    return {"ok": False, "skill_id": skill_id, "text": f"تم إيقاف التعديل لأن الكود الناتج به خطأ Syntax بسطر {sexc.lineno}: {sexc.msg}"}
            fp.write_text(updated_txt, encoding="utf-8")
            return {"ok": True, "skill_id": skill_id, "path": str(fp), "text": f"تم تعديل الكود داخل {fp.name} بنجاح."}
        except Exception as exc:
            return {"ok": False, "skill_id": skill_id, "text": f"تعذر تعديل الكود: {exc}"}

    # ── 33B. Multi-File Atomic Code Search (Antigravity Grep) ─────────────────
    if skill_id == "code.search_repo":
        parts = _split_pipe(raw_input, 2)
        folder = str(p.get("path") or p.get("root") or (parts[0] if len(parts) == 2 else str(Path.cwd()))).strip().strip('"')
        query_s = str(p.get("query") or (parts[1] if len(parts) == 2 else raw_input)).strip()
        if not folder or not query_s:
            return {"ok": False, "skill_id": skill_id, "text": "أدخل مسار_المشروع|كلمة_البحث (أو query)."}
        if not is_path_allowed(folder, settings):
            return {"ok": False, "skill_id": skill_id, "text": f"المسار «{folder}» خارج المجلدات المسموحة."}
        root = Path(folder)
        if not root.is_dir():
            return {"ok": False, "skill_id": skill_id, "text": f"المجلد غير موجود: {folder}"}

        use_regex = bool(p.get("regex", False))
        glob_pat = str(p.get("glob") or "").strip()
        try:
            rx = re.compile(query_s if use_regex else re.escape(query_s), re.I)
        except re.error as exc:
            return {"ok": False, "skill_id": skill_id, "text": f"تعبير Regex غير صالح: {exc}"}

        skip_dirs = {".git", "node_modules", ".venv", "venv", "dist", "build", "__pycache__", ".pytest_cache", "release-app"}
        code_exts = {".py", ".ts", ".tsx", ".js", ".jsx", ".cjs", ".mjs", ".json", ".md", ".yaml", ".yml", ".toml", ".css", ".html", ".sql", ".ps1"}
        hits: list[str] = []
        matched_files: list[str] = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in skip_dirs]
            for fn in filenames:
                fp = Path(dirpath) / fn
                if glob_pat and not fp.match(glob_pat):
                    continue
                if not glob_pat and fp.suffix.lower() not in code_exts:
                    continue
                try:
                    if fp.stat().st_size > 1_000_000:
                        continue
                    rel = str(fp.relative_to(root))
                    for ln_no, line in enumerate(fp.read_text(encoding="utf-8", errors="ignore").splitlines(), start=1):
                        if rx.search(line):
                            hits.append(f"{rel}:{ln_no}: {line.strip()[:120]}")
                            if rel not in matched_files:
                                matched_files.append(rel)
                            if len(hits) >= 40:
                                break
                except Exception:
                    continue
                if len(hits) >= 40:
                    break
            if len(hits) >= 40:
                break
        return {
            "ok": True,
            "skill_id": skill_id,
            "count": len(hits),
            "matches": hits,
            "files": matched_files,
            "text": "\n".join(hits) if hits else f"لا توجد مطابقات لـ «{query_s}» داخل {root.name}.",
        }

    # ── 33C. Atomic Multi-File Code Editor ────────────────────────────────────
    if skill_id == "code.multi_edit":
        import ast as _ast

        raw_edits = p.get("edits")
        if raw_edits is None and raw_input:
            try:
                raw_edits = json.loads(raw_input)
            except Exception:
                raw_edits = None
        if not isinstance(raw_edits, list) or not raw_edits:
            return {"ok": False, "skill_id": skill_id, "text": "أدخل قائمة تعديلات edits: [{\"path\":\"...\",\"old\":\"...\",\"new\":\"...\"}]."}

        staged: list[tuple[Path, str, str]] = []
        file_buffers: dict[Path, str] = {}
        originals: dict[Path, str] = {}
        for idx, item in enumerate(raw_edits, start=1):
            if not isinstance(item, dict):
                return {"ok": False, "skill_id": skill_id, "text": f"العنصر #{idx} ليس كائن تعديل صالح."}
            fpath_s = str(item.get("path") or "").strip().strip('"')
            if not fpath_s or not is_path_allowed(fpath_s, settings):
                return {"ok": False, "skill_id": skill_id, "text": f"المسار في التعديل #{idx} خارج المجلدات المسموحة: {fpath_s}"}
            fp = Path(fpath_s)
            if not fp.exists() or not fp.is_file():
                return {"ok": False, "skill_id": skill_id, "text": f"الملف في التعديل #{idx} غير موجود: {fpath_s}"}
            old_s = str(item.get("old") or "")
            new_s = str(item.get("new") or "")
            if not old_s:
                return {"ok": False, "skill_id": skill_id, "text": f"التعديل #{idx} يفتقد النص القديم (old)."}
            if fp not in file_buffers:
                cur_txt = fp.read_text(encoding="utf-8", errors="replace")
                file_buffers[fp] = cur_txt
                originals[fp] = cur_txt
            if old_s not in file_buffers[fp]:
                return {"ok": False, "skill_id": skill_id, "text": f"النص القديم غير موجود في {fp.name} (تعديل #{idx}) — تم إلغاء العملية بالكامل دون تعديل أي ملف."}
            file_buffers[fp] = (
                file_buffers[fp].replace(old_s, new_s)
                if bool(item.get("replace_all", False))
                else file_buffers[fp].replace(old_s, new_s, 1)
            )
            staged.append((fp, old_s, new_s))

        # Validate Python syntax before writing any file
        for fp, content in file_buffers.items():
            if fp.suffix.lower() == ".py":
                try:
                    _ast.parse(content)
                except SyntaxError as sexc:
                    return {"ok": False, "skill_id": skill_id, "text": f"خطأ Syntax في {fp.name} بسطر {sexc.lineno}: {sexc.msg} — تم التراجع عن كل التعديلات."}

        try:
            for fp, content in file_buffers.items():
                fp.write_text(content, encoding="utf-8")
        except Exception as exc:
            # Rollback any written files
            for fp, orig in originals.items():
                try:
                    fp.write_text(orig, encoding="utf-8")
                except Exception:
                    pass
            return {"ok": False, "skill_id": skill_id, "text": f"فشل كتابة التعديلات وتم التراجع: {exc}"}

        return {
            "ok": True,
            "skill_id": skill_id,
            "files_edited": [str(fp) for fp in file_buffers],
            "count": len(staged),
            "text": f"تم تطبيق {len(staged)} تعديلات عبر {len(file_buffers)} ملفات بنجاح والتحقق من صحة الصياغة.",
        }

    # ── 33D. Safe Coding Test & Compile Runner ────────────────────────────────
    if skill_id == "code.run_tests":
        import shlex as _shlex

        parts = _split_pipe(raw_input, 2)
        folder = str(p.get("path") or (parts[0] if len(parts) == 2 else str(Path.cwd()))).strip().strip('"')
        runner = str(p.get("runner") or p.get("command") or (parts[1] if len(parts) == 2 else raw_input) or "pytest").strip()
        if not is_path_allowed(folder, settings):
            return {"ok": False, "skill_id": skill_id, "text": f"المسار «{folder}» خارج المجلدات المسموحة."}
        root = Path(folder)
        if not root.exists():
            return {"ok": False, "skill_id": skill_id, "text": f"المسار غير موجود: {folder}"}

        cwd_dir = root if root.is_dir() else root.parent
        target_arg = str(p.get("target") or (str(root) if root.is_file() else "")).strip()
        r_low = runner.lower()

        if r_low.startswith(("py_compile", "compile")):
            extra = _shlex.split(runner)[1:] if len(runner.split()) > 1 else []
            targets = extra or ([target_arg] if target_arg else [str(fp) for fp in list(cwd_dir.rglob("*.py"))[:30] if ".venv" not in str(fp)])
            if not targets:
                return {"ok": False, "skill_id": skill_id, "text": "لا توجد ملفات Python للفحص."}
            cmd = [sys.executable, "-m", "py_compile", *targets[:30]]
        elif r_low.startswith(("tsc", "npx tsc")):
            npx_bin = shutil.which("npx") or "npx"
            cmd = [npx_bin, "tsc", "--noEmit"]
        elif r_low.startswith(("vitest", "npx vitest", "npm test")):
            npx_bin = shutil.which("npx") or "npx"
            cmd = [npx_bin, "vitest", "run"]
        else:
            # Default: pytest (allow passing test file/nodeid or -k filter cleanly)
            extra = []
            if "pytest" in r_low:
                tokens = _shlex.split(runner)
                extra = [t for t in tokens if t.lower() not in {"pytest", "python", "-m"}]
            elif target_arg:
                extra = [target_arg]
            elif runner and runner != "pytest":
                extra = _shlex.split(runner)
            cmd = [sys.executable, "-m", "pytest", *extra, "-q", "--tb=short", "--disable-warnings"]

        try:
            proc = subprocess.run(cmd, cwd=str(cwd_dir), capture_output=True, text=True, timeout=60)
            out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            return {
                "ok": proc.returncode == 0,
                "skill_id": skill_id,
                "returncode": proc.returncode,
                "text": f"exit={proc.returncode}\n{out[-3500:]}".strip(),
            }
        except Exception as exc:
            return {"ok": False, "skill_id": skill_id, "text": f"تعذر تشغيل الاختبارات: {exc}"}

    # ── 35. Self-Expansion: Learn & Register Skill / Playbook ─────────────────
    if skill_id == "agent.learn_skill":
        from workspace.memory_engine import learn_and_register_skill

        parts = _split_pipe(raw_input, 4)
        parsed_json: dict[str, Any] = {}
        if raw_input.lstrip().startswith("{"):
            try:
                parsed_json = json.loads(raw_input)
            except Exception:
                parsed_json = {}
        name = str(p.get("name") or parsed_json.get("name") or (parts[0] if parts else "")).strip()
        kind = str(p.get("kind") or parsed_json.get("kind") or (parts[1] if len(parts) >= 2 else "workflow")).strip()
        raw_trigs = p.get("triggers") or parsed_json.get("triggers") or (parts[2] if len(parts) >= 3 else "")
        if isinstance(raw_trigs, str):
            triggers = [t.strip() for t in re.split(r"[,،;]+", raw_trigs) if t.strip()]
        elif isinstance(raw_trigs, list):
            triggers = [str(t).strip() for t in raw_trigs if str(t).strip()]
        else:
            triggers = []
        defn = p.get("definition") or parsed_json.get("definition") or (parts[3] if len(parts) >= 4 else "")
        desc = str(p.get("description") or parsed_json.get("description") or name).strip()
        sid_opt = str(p.get("skill_id") or parsed_json.get("skill_id") or "").strip()
        safety_lvl = str(p.get("safety_level") or parsed_json.get("safety_level") or "").strip()

        db, _ = _open_db(settings)
        try:
            res = learn_and_register_skill(
                db,
                name=name,
                description=desc,
                kind=kind,
                trigger_patterns=triggers,
                definition=defn,
                skill_id=sid_opt,
                safety_level=safety_lvl,
            )
            return {"skill_id": skill_id, **res}
        finally:
            db.close()

    # ── 36. List Self-Learned Skills ──────────────────────────────────────────
    if skill_id == "agent.list_learned_skills":
        from workspace.memory_engine import list_learned_skills

        q = str(p.get("query") or raw_input or "").strip()
        db, _ = _open_db(settings)
        try:
            items = list_learned_skills(db, query=q)
            if not items:
                return {"ok": True, "skill_id": skill_id, "count": 0, "skills": [], "text": "لا توجد مهارات مكتسبة ذاتياً بعد."}
            lines = [
                f"- **{it['name']}** (`{it['skill_id']}` · {it['kind']} · تشغيل {it['run_count']}x · نجاح {it['success_count']}x)"
                for it in items[:25]
            ]
            return {"ok": True, "skill_id": skill_id, "count": len(items), "skills": items, "text": "\n".join(lines)}
        finally:
            db.close()

    # ── 37. Run Self-Learned Skill / Playbook ─────────────────────────────────
    if skill_id == "agent.run_learned_skill":
        from workspace.memory_engine import run_learned_skill

        parts = _split_pipe(raw_input, 2)
        target_sk = str(
            p.get("skill")
            or p.get("skill_id")
            or p.get("id")
            or p.get("target")
            or p.get("name")
            or (parts[0] if parts else "")
        ).strip()
        run_args = p.get("args") if isinstance(p.get("args"), dict) else {}
        if not run_args and len(parts) >= 2:
            try:
                loaded = json.loads(parts[1])
                if isinstance(loaded, dict):
                    run_args = loaded
            except Exception:
                run_args = {"input": parts[1]}
        if not target_sk:
            return {"ok": False, "skill_id": skill_id, "text": "حدد اسم أو معرف المهارة المكتسبة لتشغيلها."}
        db, _ = _open_db(settings)
        try:
            res = run_learned_skill(db, target_sk, args=run_args, settings=settings)
            return {**res, "invoked_skill_id": skill_id}
        finally:
            db.close()

    # ── 38. Self-Reflection & Episodic Memory Review/Record ───────────────────
    if skill_id == "agent.self_reflect":
        from workspace.memory_engine import learn_from_execution

        db, _ = _open_db(settings)
        try:
            goal = str(p.get("goal") or "").strip()
            if goal:
                refl = learn_from_execution(
                    db,
                    goal=goal,
                    succeeded=bool(p.get("succeeded", True)),
                    outcome_summary=str(p.get("outcome") or raw_input or ""),
                    app_context=str(p.get("app_context") or ""),
                    action_kind=str(p.get("action_kind") or "reflection"),
                    error=str(p.get("error") or ""),
                    workaround=str(p.get("lesson") or p.get("workaround") or ""),
                )
                return {
                    "ok": True,
                    "skill_id": skill_id,
                    "reflection": refl,
                    "text": f"تم تسجيل الدرس المستفاد في الذاكرة الذاتية: {refl.get('lesson', '')}",
                }
            q = str(p.get("query") or raw_input or "").strip()
            refls = db.search_relevant_reflections(q, limit=8) if q else db.list_execution_reflections(limit=8)
            prefs = db.list_user_preferences(limit=6)
            lines: list[str] = []
            if prefs:
                lines.append("تفضيلات المستخدم المكتشفة:\n" + "\n".join(f"- {pr['pref_key']}: {pr['pref_value']}" for pr in prefs))
            if refls:
                lines.append("أهم الدروس والخبرات الذاتية:\n" + "\n".join(f"- [{'✓' if r['succeeded'] else '⚠'}] {r['goal'][:45]} ← {r['lesson']}" for r in refls))
            return {
                "ok": True,
                "skill_id": skill_id,
                "reflections": refls,
                "preferences": prefs,
                "text": "\n\n".join(lines) or "لا توجد خبرات تنفيذ مسجلة بعد — سوني تتعلم تلقائياً مع كل مهمة.",
            }
        finally:
            db.close()

    # ── 34. DirectInput Game & Fullscreen App Controller ──────────────────────
    if skill_id == "system.game_control":
        from agent.cua import sendinput_key_hold_sync, sendinput_mouse_rel_sync

        parts = _split_pipe(raw_input, 3)
        cmd_op = str(p.get("op") or (parts[0] if parts else "")).strip().lower()
        arg1 = str(p.get("key") or p.get("target") or (parts[1] if len(parts) >= 2 else "")).strip()
        arg2 = str(p.get("value") or (parts[2] if len(parts) >= 3 else "")).strip()
        if cmd_op in {"hold", "press", "tap"} and arg1:
            dur = float(arg2 or (0.12 if cmd_op in {"press", "tap"} else 0.45))
            ok = sendinput_key_hold_sync(arg1, dur)
            return {"ok": ok, "skill_id": skill_id, "text": f"تم تنفيذ زر {arg1} ({dur}ث) على اللعبة/التطبيق." if ok else f"تعذر إرسال زر {arg1}"}
        if cmd_op == "move" and arg1:
            dx = int(arg1)
            dy = int(arg2 or 0)
            ok = sendinput_mouse_rel_sync(dx, dy)
            return {"ok": ok, "skill_id": skill_id, "text": f"تم تحريك الماوس النسبي ({dx}, {dy})."}
        if cmd_op == "focus" and arg1:
            from vision.ui_auto import focus_window

            win_title = _run_async_sync(focus_window(arg1, maximize=False))
            return {"ok": bool(win_title), "skill_id": skill_id, "text": f"تم إظهار النافذة: {win_title}" if win_title else f"ملقيتش نافذة لـ {arg1}"}
        return {"ok": False, "skill_id": skill_id, "text": "أدخل الأمر بالصيغة: hold|w|0.5 أو tap|space أو move|120|0 أو focus|اسم_اللعبة"}

    # ── 39. SQLite FTS5 Search, Integrity Health Check & Safe Backup ──────────
    if skill_id == "db.search":
        q = str(p.get("query") or raw_input or "").strip()
        if not q:
            return {"ok": False, "skill_id": skill_id, "text": "اكتب كلمة أو جملة البحث في قاعدة البيانات."}
        lim = int(p.get("limit") or 10)
        db, _ = _open_db(settings)
        try:
            res = db.search_all_fts(q, limit=lim)
            lines: list[str] = []
            if res.get("messages"):
                lines.append("المحادثات:\n" + "\n".join(f"- [{m.get('session_title') or m.get('role')}] {str(m.get('content',''))[:110]}" for m in res["messages"][:4]))
            if res.get("memories"):
                lines.append("الذاكرة:\n" + "\n".join(f"- {str(m.get('content',''))[:110]}" for m in res["memories"][:4]))
            if res.get("apps"):
                lines.append("التطبيقات:\n" + "\n".join(f"- {a.get('name')} ({a.get('category')}): {a.get('exe_path') or a.get('launch_kind')}" for a in res["apps"][:4]))
            if res.get("skills"):
                lines.append("المهارات المكتسبة:\n" + "\n".join(f"- {s.get('name')}: {s.get('description','')[:90]}" for s in res["skills"][:4]))
            if res.get("knowledge"):
                lines.append("الرسم المعرفي:\n" + "\n".join(f"- {k.get('name')} ({k.get('entity_type')}): {k.get('summary','')[:90]}" for k in res["knowledge"][:4]))
            return {
                "ok": True,
                "skill_id": skill_id,
                **res,
                "text": "\n\n".join(lines) or f"مفيش نتائج مطابقة لـ «{q}» في قاعدة البيانات.",
            }
        finally:
            db.close()

    if skill_id == "db.health_check":
        db, _ = _open_db(settings)
        try:
            chk = db.integrity_check()
            st = chk.get("stats") or {}
            cnts = st.get("counts") or {}
            kb = round(float(st.get("db_size_bytes", 0)) / 1024.0, 1)
            text_out = (
                f"حالة قاعدة البيانات: {'سليمة ✓' if chk.get('ok') else 'تحتاج مراجعة ⚠'}\n"
                f"الحجم: {kb} KB | Journal: {st.get('journal_mode')} | FTS5: {'مفعل ✓' if st.get('fts5_enabled') else 'معطل'}\n"
                f"الجلسات: {cnts.get('sessions', 0)} · الرسائل: {cnts.get('messages', 0)} · الذكريات: {cnts.get('memories', 0)} · "
                f"التطبيقات: {cnts.get('installed_apps', 0)} · المعرفة: {cnts.get('knowledge_entities', 0)} · الميديا: {cnts.get('media_artifacts', 0)}"
            )
            return {"ok": bool(chk.get("ok")), "skill_id": skill_id, **chk, "text": text_out}
        finally:
            db.close()

    if skill_id == "db.backup":
        dest_raw = str(p.get("path") or p.get("dest_path") or raw_input or "").strip().strip('"')
        if dest_raw and not is_path_allowed(dest_raw, settings):
            return {"ok": False, "skill_id": skill_id, "text": f"مسار النسخ الاحتياطي خارج المجلدات المسموحة: {dest_raw}"}
        db, _ = _open_db(settings)
        try:
            bres = db.backup_db(dest_raw or None)
            kb = round(float(bres.get("size_bytes", 0)) / 1024.0, 1)
            return {
                "ok": bool(bres.get("ok")),
                "skill_id": skill_id,
                **bres,
                "text": f"تم عمل نسخة احتياطية كاملة لقاعدة البيانات ({kb} KB) في:\n{bres.get('path')}",
            }
        finally:
            db.close()

    # ── 40. PC Application Catalog Scan & Universal App Integration ───────────
    if skill_id == "apps.catalog_scan":
        from agent.app_catalog import sync_app_catalog_to_db

        db, _ = _open_db(settings)
        try:
            sres = sync_app_catalog_to_db(db, include_uwp=True, force=bool(p.get("force", False)))
            cats = ", ".join(f"{k}: {v}" for k, v in sorted((sres.get("categories") or {}).items()))
            return {
                "ok": True,
                "skill_id": skill_id,
                **sres,
                "text": f"تم فحص وتسجيل {sres.get('scanned_count', 0)} تطبيق وبرنامج على الجهاز ({cats}).",
            }
        finally:
            db.close()

    if skill_id == "apps.integrate":
        from agent.app_catalog import integrate_with_app

        parts = _split_pipe(raw_input, 3)
        app_name = str(p.get("app") or p.get("name") or (parts[0] if parts else "")).strip()
        act = str(p.get("action") or (parts[1] if len(parts) >= 2 else "launch_and_focus")).strip()
        payload = str(p.get("payload") or p.get("text") or (parts[2] if len(parts) >= 3 else "")).strip()
        tpath = str(p.get("path") or p.get("target_path") or "").strip()
        if not app_name:
            return {"ok": False, "skill_id": skill_id, "text": "حدد اسم التطبيق المطلوب التكامل معه."}
        db, _ = _open_db(settings)
        try:
            ires = _run_async_sync(
                integrate_with_app(
                    app_name,
                    action=act,
                    payload=payload,
                    target_path=tpath,
                    db=db,
                    settings=settings,
                )
            )
            return {**ires, "skill_id": skill_id}
        finally:
            db.close()

    # ── 41. Live RAM/CPU Processes + Open Windows Telemetry ──────────────────
    if skill_id == "system.ram_processes":
        import psutil

        vm = psutil.virtual_memory()
        procs: list[dict[str, Any]] = []
        for pr in psutil.process_iter(["pid", "name", "memory_info"]):
            try:
                info = pr.info
                pid = int(info.get("pid") or 0)
                pname = str(info.get("name") or "")
                if pid <= 0 or pname.lower() in {"system idle process", "system", ""}:
                    continue
                mem_b = int(getattr(info.get("memory_info"), "rss", 0) or 0)
                if mem_b < 2 * 1024 * 1024:
                    continue
                procs.append(
                    {
                        "pid": pid,
                        "name": pname,
                        "ram_mb": round(mem_b / (1024 * 1024), 1),
                    }
                )
            except Exception:
                continue
        procs.sort(key=lambda x: x["ram_mb"], reverse=True)
        top_procs = procs[:10]

        open_wins: list[dict[str, Any]] = []
        try:
            from vision import ui_auto

            open_wins = ui_auto.list_windows_detailed(limit=10, include_soony=False)
        except Exception:
            open_wins = []

        used_gb = round(vm.used / (1024**3), 2)
        total_gb = round(vm.total / (1024**3), 1)
        avail_gb = round(vm.available / (1024**3), 2)
        lines = [
            f"استهلاك الرامات الحالي: {used_gb} GB من أصل {total_gb} GB ({vm.percent}%) — المتاح: {avail_gb} GB.",
            "أكتر البرامج استهلاكاً للرام حالياً:",
            *[f"- {idx}. {pr['name']} (PID {pr['pid']}): {pr['ram_mb']} MB" for idx, pr in enumerate(top_procs[:8], start=1)],
        ]
        if open_wins:
            lines.append("النوافذ المفتوحة قدامك الآن:")
            lines.extend(f"- {w.get('title', '')[:75]} ({w.get('process_name', '')})" for w in open_wins[:6])
        return {
            "ok": True,
            "skill_id": skill_id,
            "ram_percent": vm.percent,
            "ram_used_gb": used_gb,
            "ram_total_gb": total_gb,
            "ram_available_gb": avail_gb,
            "top_processes": top_procs,
            "open_windows": open_wins,
            "text": "\n".join(lines),
        }

    # ── 42. Live Weather Lookup (Cairo, Alexandria, Egypt & Global Cities) ────
    if skill_id == "system.weather":
        raw_city = str(p.get("city") or p.get("location") or raw_input or "").strip()
        city_map = (
            ("اسكندريه", ("Alexandria, Egypt", 31.2001, 29.9187, "الإسكندرية، مصر")),
            ("الاسكندريه", ("Alexandria, Egypt", 31.2001, 29.9187, "الإسكندرية، مصر")),
            ("الإسكندرية", ("Alexandria, Egypt", 31.2001, 29.9187, "الإسكندرية، مصر")),
            ("alexandria", ("Alexandria, Egypt", 31.2001, 29.9187, "Alexandria, Egypt")),
            ("القاهره", ("Cairo, Egypt", 30.0444, 31.2357, "القاهرة، مصر")),
            ("cairo", ("Cairo, Egypt", 30.0444, 31.2357, "Cairo, Egypt")),
            ("الجيزه", ("Giza, Egypt", 30.0131, 31.2089, "الجيزة، مصر")),
            ("المنصوره", ("Mansoura, Egypt", 31.0409, 31.3785, "المنصورة، مصر")),
            ("مصر", ("Cairo, Egypt", 30.0444, 31.2357, "القاهرة، مصر")),
            ("egypt", ("Cairo, Egypt", 30.0444, 31.2357, "Cairo, Egypt")),
            ("الرياض", ("Riyadh, Saudi Arabia", 24.7136, 46.6753, "الرياض")),
            ("دبي", ("Dubai, UAE", 25.2048, 55.2708, "دبي")),
            ("لندن", ("London, UK", 51.5072, -0.1276, "London")),
        )
        low_city = raw_city.lower().replace("أ", "ا").replace("إ", "ا").replace("ة", "ه")
        q_city = raw_city or "Alexandria, Egypt"
        coords: tuple[float, float] | None = None
        display_city = raw_city or "الإسكندرية، مصر"
        for k_ar, (en_q, lat, lon, disp) in city_map:
            if k_ar in low_city:
                q_city, coords, display_city = en_q, (lat, lon), disp
                break
        if "اسكندريه" in low_city or "alex" in low_city:
            q_city, coords, display_city = "Alexandria, Egypt", (31.2001, 29.9187), "الإسكندرية، مصر"

        try:
            url = f"https://wttr.in/{urllib.parse.quote(q_city)}?format=j1"
            r = httpx.get(url, timeout=6.5, headers={"User-Agent": "SoonyWeather/1.0"})
            if r.status_code == 200:
                data = r.json()
                cur = (data.get("current_condition") or [{}])[0]
                temp_c = cur.get("temp_C")
                feels_c = cur.get("FeelsLikeC")
                humidity = cur.get("humidity")
                wind_kph = cur.get("windspeedKmph")
                desc = ""
                if isinstance(cur.get("weatherDesc"), list) and cur["weatherDesc"]:
                    desc = str(cur["weatherDesc"][0].get("value") or "")
                if temp_c is not None:
                    return {
                        "ok": True,
                        "skill_id": skill_id,
                        "city": display_city,
                        "temp_c": float(temp_c),
                        "feels_like_c": float(feels_c) if feels_c is not None else None,
                        "humidity": humidity,
                        "wind_kph": wind_kph,
                        "condition": desc,
                        "text": f"درجة الحرارة الآن في {display_city}: {temp_c}°C (الإحساس {feels_c}°C) · الحالة: {desc or 'مستقر'} · الرطوبة: {humidity}% · الرياح: {wind_kph} كم/س.",
                    }
        except Exception:
            pass

        if coords is None:
            try:
                geo = httpx.get(
                    "https://geocoding-api.open-meteo.com/v1/search",
                    params={"name": q_city, "count": 1, "language": "en", "format": "json"},
                    timeout=5.0,
                )
                if geo.status_code == 200:
                    gres = (geo.json().get("results") or [])
                    if gres:
                        coords = (float(gres[0]["latitude"]), float(gres[0]["longitude"]))
                        display_city = str(gres[0].get("name") or display_city)
            except Exception:
                coords = None

        if coords is not None:
            try:
                om = httpx.get(
                    "https://api.open-meteo.com/v1/forecast",
                    params={
                        "latitude": coords[0],
                        "longitude": coords[1],
                        "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,apparent_temperature",
                    },
                    timeout=6.0,
                )
                if om.status_code == 200:
                    cur = om.json().get("current") or {}
                    tc = cur.get("temperature_2m")
                    fc = cur.get("apparent_temperature")
                    hum = cur.get("relative_humidity_2m")
                    wk = cur.get("wind_speed_10m")
                    if tc is not None:
                        return {
                            "ok": True,
                            "skill_id": skill_id,
                            "city": display_city,
                            "temp_c": float(tc),
                            "feels_like_c": float(fc) if fc is not None else None,
                            "humidity": hum,
                            "wind_kph": wk,
                            "condition": "Live Open-Meteo",
                            "text": f"درجة الحرارة الآن في {display_city}: {tc}°C (الإحساس {fc}°C) · الرطوبة: {hum}% · الرياح: {wk} كم/س.",
                        }
            except Exception:
                pass

        return {
            "ok": False,
            "skill_id": skill_id,
            "city": display_city,
            "text": f"تعذر الاتصال بخدمة الطقس الحية حالياً لمعرفة درجة حرارة {display_city}. تأكد من الإنترنت وجرب تاني.",
        }

    # ── 43. Continue / Extend Prior Document or Deep Research ─────────────────
    if skill_id == "document.continue":
        import inspect as _inspect
        import agent.deep_research as _dr_mod
        from agent.creative import continue_existing_document
        from agent.reasoning import decompose_detailed_goal
        from logging_hub import EventHub
        from router.llm_router import LLMRouter

        raw_q = str(p.get("query") or p.get("instruction") or p.get("goal") or raw_input or "").strip()
        target_path = str(p.get("continue_from") or p.get("existing_path") or p.get("path") or "").strip().strip('"')
        extend_pages = p.get("extend_pages")
        target_pages = p.get("target_pages")
        hint = str(p.get("hint") or "").strip()

        if "|" in raw_input and not target_path:
            parts = _split_pipe(raw_input, 3)
            cand_p = parts[0].strip().strip('"')
            if Path(cand_p).suffix.lower() in {".docx", ".pdf", ".md", ".txt"} or Path(cand_p).exists():
                target_path = cand_p
                if len(parts) == 2:
                    if parts[1].isdigit():
                        extend_pages = int(parts[1])
                    else:
                        raw_q = parts[1]
                elif len(parts) >= 3:
                    if parts[1].isdigit():
                        extend_pages = int(parts[1])
                        raw_q = parts[2]
                    else:
                        raw_q = f"{parts[1]} {parts[2]}".strip()

        det = decompose_detailed_goal(raw_q)
        if extend_pages is None and det.get("extend_pages"):
            extend_pages = int(det["extend_pages"])
        if target_pages is None and det.get("target_pages") and not extend_pages:
            target_pages = int(det["target_pages"])
        if not hint:
            hint = str(det.get("target_file_hint") or "")
        if not target_path and det.get("paths"):
            target_path = det["paths"][0]

        out_dir = _get_outputs_dir(settings)
        db_conn: SoonyDB | None = None
        if os.environ.get("SOONY_DATA_DIR") or not os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                db_conn, _ = _open_db(settings)
            except Exception:
                db_conn = None

        try:
            if not target_path or not Path(target_path).exists():
                finder = getattr(_dr_mod, "find_latest_continuable_document", None)
                if callable(finder):
                    try:
                        fsig = _inspect.signature(finder).parameters
                        fkw: dict[str, Any] = {}
                        if "outputs_dir" in fsig:
                            fkw["outputs_dir"] = out_dir
                        if "db" in fsig and db_conn is not None:
                            fkw["db"] = db_conn
                        found = finder(hint, **fkw) if fsig else finder(hint)
                        if found and Path(found).exists():
                            target_path = str(found)
                    except Exception:
                        pass

            if (not target_path or not Path(target_path).exists()) and db_conn is not None:
                try:
                    for row in db_conn.list_media_artifacts(limit=40):
                        ap = Path(str(row.get("path") or ""))
                        if ap.exists() and ap.is_file() and ap.suffix.lower() in {".docx", ".pdf", ".md", ".txt"}:
                            if not hint or hint.lower() in ap.stem.lower() or hint.lower() in str(row.get("title") or "").lower():
                                target_path = str(ap)
                                break
                except Exception:
                    pass

            if not target_path or not Path(target_path).exists():
                cands = [
                    fp for fp in out_dir.rglob("*")
                    if fp.is_file() and fp.suffix.lower() in {".docx", ".pdf", ".md", ".txt"}
                ]
                if cands:
                    cands.sort(key=lambda x: x.stat().st_mtime, reverse=True)
                    target_path = str(cands[0])

            if not target_path or not Path(target_path).exists():
                return {
                    "ok": False,
                    "skill_id": skill_id,
                    "text": "ملقيتش ملف أو بحث سابق في المخرجات أكمّل عليه — حددي مسار الملف أو اعملي بحث الأول.",
                }

            if not is_path_allowed(target_path, settings):
                # Allow outputs_dir files even if allowed_directories list omits outputs_dir in tests
                try:
                    Path(target_path).resolve().relative_to(out_dir.resolve())
                except Exception:
                    return {"ok": False, "skill_id": skill_id, "text": "مسار الملف خارج المجلدات المسموحة."}

            tmp_hub = EventHub()
            tmp_router = LLMRouter(tmp_hub)
            norm_q = raw_q.lower().replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه")
            is_research_cont = (
                any(k in norm_q for k in ("بحث", "مصادر", "research", "sources", "دراسه"))
                or int(extend_pages or 0) >= 5
                or int(target_pages or 0) >= 5
                or Path(target_path).with_suffix(".research.json").exists()
            )
            dr_sig = _inspect.signature(_dr_mod.run_deep_research).parameters

            if is_research_cont and "continue_from" in dr_sig:
                dr_kw: dict[str, Any] = {
                    "settings": settings,
                    "router": tmp_router,
                    "hub": tmp_hub,
                    "continue_from": target_path,
                    "visible_chrome": bool(p.get("visible", False)),
                }
                if "outputs_dir" in dr_sig:
                    dr_kw["outputs_dir"] = out_dir
                if "extend_pages" in dr_sig and extend_pages is not None:
                    dr_kw["extend_pages"] = int(extend_pages)
                if "target_pages" in dr_sig and target_pages is not None and extend_pages is None:
                    dr_kw["target_pages"] = int(target_pages)
                if "font_size" in dr_sig and (p.get("font_size") is not None or det.get("font_size") is not None):
                    dr_kw["font_size"] = float(p.get("font_size") or det.get("font_size"))
                dres = _run_async_sync(_dr_mod.run_deep_research(raw_q or f"استكمال {Path(target_path).stem}", **dr_kw))
                out_p = str(dres.get("path") or dres.get("docx_path") or dres.get("pdf_path") or dres.get("md_path") or target_path)
                if db_conn is not None and dres.get("ok"):
                    for k_art, pk in (("docx", "docx_path"), ("pdf", "pdf_path"), ("md", "md_path")):
                        ap = str(dres.get(pk) or "")
                        if ap and Path(ap).exists():
                            db_conn.upsert_media_artifact(k_art, ap, title=Path(ap).stem[:80], prompt=raw_q)
                return {
                    "ok": bool(dres.get("ok")),
                    "skill_id": skill_id,
                    "path": out_p,
                    "docx_path": dres.get("docx_path", ""),
                    "pdf_path": dres.get("pdf_path", ""),
                    "md_path": dres.get("md_path", ""),
                    "estimated_pages": dres.get("estimated_pages", 0),
                    "text": str(dres.get("text") or f"تم استكمال البحث وحفظ النسخة المحدثة في:\n{out_p}"),
                }

            cres = _run_async_sync(
                continue_existing_document(
                    target_path,
                    raw_q or f"استكمال {Path(target_path).stem}",
                    extend_pages=int(extend_pages) if extend_pages is not None else None,
                    settings=settings,
                    router=tmp_router,
                    hub=tmp_hub,
                    open_visible=bool(p.get("visible", False)),
                    font_size=float(p.get("font_size") or det["font_size"]) if (p.get("font_size") or det.get("font_size")) else None,
                )
            )
            out_p = str(cres.get("path") or target_path)
            if db_conn is not None and cres.get("ok") and Path(out_p).exists():
                ext_k = Path(out_p).suffix.lstrip(".").lower() or "docx"
                db_conn.upsert_media_artifact(ext_k, out_p, title=str(cres.get("title") or Path(out_p).stem)[:80], prompt=raw_q)
            return {
                "ok": bool(cres.get("ok")),
                "skill_id": skill_id,
                "path": out_p,
                "text": str(cres.get("text") or ""),
            }
        finally:
            if db_conn is not None:
                try:
                    db_conn.close()
                except Exception:
                    pass

    return None


_GH_REPO_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def _gh_headers(token: str = "") -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "SoonyAI-Learner/1.4",
    }
    tok = (token or "").strip()
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    return headers


async def search_github_repositories(
    query: str, *, token: str = "", limit: int = 5
) -> list[dict[str, Any]]:
    """Queries GitHub Search API for popular relevant repositories."""
    q = (query or "").strip()
    if not q:
        return []
    lim = max(1, min(10, int(limit)))
    try:
        async with httpx.AsyncClient(timeout=12.0, trust_env=False) as hc:
            r = await hc.get(
                "https://api.github.com/search/repositories",
                params={"q": f"{q} stars:>20", "sort": "stars", "order": "desc", "per_page": lim},
                headers=_gh_headers(token),
            )
            if r.status_code != 200:
                return []
            items = (r.json() or {}).get("items") or []
            out: list[dict[str, Any]] = []
            for it in items:
                fn = str(it.get("full_name") or "").strip()
                if not _GH_REPO_NAME_RE.match(fn):
                    continue
                out.append(
                    {
                        "full_name": fn,
                        "url": str(it.get("html_url") or f"https://github.com/{fn}"),
                        "description": str(it.get("description") or "").strip(),
                        "stars": int(it.get("stargazers_count") or 0),
                        "language": str(it.get("language") or ""),
                        "default_branch": str(it.get("default_branch") or "main"),
                        "topics": list(it.get("topics") or []),
                        "size_kb": int(it.get("size") or 0),
                    }
                )
            return out
    except Exception:
        return []


async def fetch_repo_readme_and_meta(
    full_name: str, *, default_branch: str = "main", token: str = ""
) -> str:
    """Fetches a GitHub repository's README safely (truncated to 8KB)."""
    fn = (full_name or "").strip()
    if not _GH_REPO_NAME_RE.match(fn):
        return ""
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True, trust_env=False) as hc:
            for br in (default_branch or "main", "main", "master"):
                for fname in ("README.md", "readme.md", "README.rst"):
                    r = await hc.get(
                        f"https://raw.githubusercontent.com/{fn}/{br}/{fname}",
                        headers={"User-Agent": "SoonyAI-Learner/1.4"},
                    )
                    if r.status_code == 200 and r.text.strip():
                        return r.text[:8000]
            api_r = await hc.get(
                f"https://api.github.com/repos/{fn}/readme",
                headers={**_gh_headers(token), "Accept": "application/vnd.github.raw+json"},
            )
            if api_r.status_code == 200:
                return api_r.text[:8000]
    except Exception:
        pass
    return ""


async def download_repo_safely(
    full_name: str,
    dest_root: Path,
    *,
    default_branch: str = "main",
    token: str = "",
    max_bytes: int = 25 * 1024 * 1024,
) -> dict[str, Any]:
    """Safely downloads & extracts a validated GitHub zipball into dest_root without executing downloaded code."""
    import io
    import zipfile

    fn = (full_name or "").strip()
    if not _GH_REPO_NAME_RE.match(fn):
        return {"ok": False, "error": "Invalid repository identifier"}

    slug = fn.replace("/", "__")
    target_dir = Path(dest_root).resolve(strict=False) / slug
    if target_dir.exists() and any(target_dir.iterdir()):
        return {"ok": True, "local_path": str(target_dir), "cached": True}

    url = f"https://api.github.com/repos/{fn}/zipball/{default_branch or 'main'}"
    try:
        async with httpx.AsyncClient(timeout=25.0, follow_redirects=True, trust_env=False) as hc:
            r = await hc.get(url, headers=_gh_headers(token))
            if r.status_code != 200 or not r.content:
                return {"ok": False, "error": f"HTTP {r.status_code}"}
            if len(r.content) > max_bytes:
                return {"ok": False, "error": "Repository archive exceeds safety size limit"}

        def _extract() -> str:
            target_dir.mkdir(parents=True, exist_ok=True)
            base_res = target_dir.resolve(strict=False)
            with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
                extracted = 0
                for member in zf.infolist():
                    if member.is_dir():
                        continue
                    parts = Path(member.filename).parts
                    rel = Path(*parts[1:]) if len(parts) > 1 else Path(parts[0])
                    out_file = (base_res / rel).resolve(strict=False)
                    try:
                        out_file.relative_to(base_res)
                    except ValueError:
                        continue
                    out_file.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(member) as src, open(out_file, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    extracted += 1
                    if extracted >= 350:
                        break
            return str(base_res)

        out_path = await asyncio.to_thread(_extract)
        return {"ok": True, "local_path": out_path, "cached": False}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}

