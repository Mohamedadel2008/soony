from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

_ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
_INLINE_MD_TOKEN_RE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\))")


def _has_arabic(text: str) -> bool:
    return bool(_ARABIC_CHAR_RE.search(text or ""))


def _is_predominantly_arabic(text: str) -> bool:
    sample = (text or "")[:8000]
    ar = len(_ARABIC_CHAR_RE.findall(sample))
    lat = len(re.findall(r"[A-Za-z]", sample))
    return ar > 0 and ar >= lat * 0.35


def _safe_filename_stem(title: str, default: str = "soony_output") -> str:
    clean = re.sub(r'[\\/:*?"<>|\r\n]+', "_", title or "").strip() or default
    clean = re.sub(r"\s+", "_", clean)
    clean = clean[:55].strip(" ._") or default
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{clean}_{stamp}"


def _safe_filename(title: str, ext: str) -> str:
    return f"{_safe_filename_stem(title)}.{ext}"


def _strip_inline_md(text: str) -> str:
    s = text or ""
    s = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    return s


def _sanitize_pdf_text(text: str) -> str:
    """Replaces unsupported symbols/emojis with safe printable glyphs so TTF fonts never fail."""
    repl = {
        "•": "-",
        "·": "-",
        "—": "-",
        "–": "-",
        "“": '"',
        "”": '"',
        "’": "'",
        "‘": "'",
        "←": "<-",
        "→": "->",
        "✓": "[OK]",
        "✔": "[OK]",
        "✗": "[X]",
        "⚠️": "[!]",
        "⚠": "[!]",
        "📄": "",
        "📚": "",
        "🔎": "",
    }
    out = text or ""
    for k, v in repl.items():
        out = out.replace(k, v)
    # Strip remaining astral-plane emojis/symbols outside BMP that Windows Tahoma/Arial lack
    out = "".join(ch for ch in out if ord(ch) <= 0xFFFF)
    return out


def _parse_markdown_table(lines: list[str]) -> list[list[str]]:
    rows: list[list[str]] = []
    for ln in lines:
        s = ln.strip()
        if not s.startswith("|"):
            continue
        cells = [_strip_inline_md(c.strip()) for c in s.strip("|").split("|")]
        if cells and all(set(c) <= set("-: ") for c in cells):
            continue
        rows.append(cells)
    return rows


def parse_markdown_blocks(content: str) -> list[dict[str, Any]]:
    """Parses arbitrary-length Markdown into ordered structural blocks preserving inline tables."""
    blocks: list[dict[str, Any]] = []
    lines = (content or "").splitlines()
    table_buf: list[str] = []
    code_buf: list[str] = []
    code_lang = ""
    in_code = False

    def _flush_table() -> None:
        nonlocal table_buf
        if table_buf:
            rows = _parse_markdown_table(table_buf)
            if rows:
                blocks.append({"type": "table", "rows": rows})
            table_buf = []

    for raw in lines:
        s = raw.strip()
        if in_code:
            if s.startswith("```"):
                blocks.append({"type": "code", "lang": code_lang, "text": "\n".join(code_buf)})
                code_buf = []
                code_lang = ""
                in_code = False
            else:
                code_buf.append(raw.rstrip())
            continue

        if s.startswith("```"):
            _flush_table()
            in_code = True
            code_lang = s[3:].strip()
            code_buf = []
            continue

        if s in {"<!-- PAGE_BREAK -->", "\\pagebreak", "\f"}:
            _flush_table()
            blocks.append({"type": "page_break"})
            continue

        if s.startswith("|") and "|" in s[1:]:
            table_buf.append(s)
            continue

        _flush_table()
        if not s:
            continue

        if s in {"---", "***", "___"}:
            blocks.append({"type": "hr"})
            continue

        img_m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)\s*$", s)
        if img_m:
            blocks.append({"type": "image", "alt": img_m.group(1).strip(), "path": img_m.group(2).strip()})
            continue

        h_m = re.match(r"^(#{1,4})\s+(.*)$", s)
        if h_m:
            lvl = len(h_m.group(1))
            htxt = _strip_inline_md(h_m.group(2).strip())
            if htxt:
                blocks.append({"type": "heading", "level": lvl, "text": htxt})
            continue

        if s.startswith(">"):
            qtxt = s.lstrip("> ").strip()
            if qtxt:
                blocks.append({"type": "blockquote", "text": qtxt})
            continue

        if re.match(r"^[-*•]\s+", s):
            btxt = re.sub(r"^[-*•]\s+", "", s).strip()
            if btxt:
                blocks.append({"type": "bullet", "ordered": False, "text": btxt})
            continue

        num_m = re.match(r"^(\d+[.)])\s+(.*)$", s)
        if num_m:
            blocks.append({"type": "bullet", "ordered": True, "prefix": num_m.group(1), "text": num_m.group(2).strip()})
            continue

        blocks.append({"type": "paragraph", "text": s})

    _flush_table()
    if in_code and code_buf:
        blocks.append({"type": "code", "lang": code_lang, "text": "\n".join(code_buf)})
    return blocks


def _words_per_page_for_font(font_size: float = 12.0) -> int:
    """Calibrates realistic A4 words-per-page against active font size."""
    fs = max(9.0, min(24.0, float(font_size or 12.0)))
    return max(140, min(380, round(285.0 * ((12.0 / fs) ** 1.15))))


def estimate_document_pages(
    content: str,
    *,
    words_per_page: int | None = None,
    font_size: float = 12.0,
) -> dict[str, int]:
    """Estimates page count from word count, headings, tables, and embedded images."""
    wpp = words_per_page if words_per_page is not None else _words_per_page_for_font(font_size)
    images = len(re.findall(r"(?m)^!\[[^\]]*\]\([^)]+\)\s*$", content or ""))
    no_imgs = re.sub(r"(?m)^!\[[^\]]*\]\([^)]+\)\s*$", " ", content or "")
    clean = _strip_inline_md(no_imgs)
    words = len(re.findall(r"\S+", clean))
    headings = len(re.findall(r"(?m)^#{1,3}\s+", content or ""))
    tables = len(re.findall(r"(?m)^\|.+\|\s*\n\|[\s:\-|]+\|", content or ""))
    effective_words = words + headings * 25 + tables * 65 + images * 110
    pages = max(1, round(effective_words / max(140, wpp))) if (words > 0 or images > 0) else 1
    return {
        "word_count": words,
        "char_count": len(clean),
        "headings_count": headings,
        "tables_count": tables,
        "images_count": images,
        "estimated_pages": pages,
    }


def count_pdf_pages(pdf_path: Path) -> int:
    """Returns exact rendered PDF page count using pypdf."""
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(pdf_path))
        return len(reader.pages)
    except Exception:
        return 0


def count_docx_estimated_pages(
    docx_path: Path,
    words_per_page: int | None = None,
    *,
    font_size: float = 12.0,
) -> int:
    """Estimates rendered DOCX page count including paragraphs, tables, embedded images, and breaks."""
    try:
        import docx

        wpp = words_per_page if words_per_page is not None else _words_per_page_for_font(font_size)
        doc = docx.Document(str(docx_path))
        words = sum(len(p.text.split()) for p in doc.paragraphs)
        tbl_words = sum(len(c.text.split()) for t in doc.tables for r in t.rows for c in r.cells)
        breaks = sum(1 for p in doc.paragraphs if "w:type=\"page\"" in p._p.xml or "w:type='page'" in p._p.xml)
        imgs = len(getattr(doc, "inline_shapes", []) or [])
        total_w = words + tbl_words + len(doc.tables) * 45 + imgs * 110
        return max(1 + breaks, round(total_w / max(140, wpp)))
    except Exception:
        return 1


def _set_docx_run_fonts(run: Any, font_name: str, font_size: float | None = None, *, bold: bool | None = None) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    run.font.name = font_name
    if font_size:
        run.font.size = Pt(font_size)
    if bold is not None:
        run.bold = bold
    rPr = run._r.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.append(rFonts)
    rFonts.set(qn("w:ascii"), font_name)
    rFonts.set(qn("w:hAnsi"), font_name)
    rFonts.set(qn("w:cs"), font_name)
    rFonts.set(qn("w:eastAsia"), font_name)


def _apply_docx_paragraph_rtl(
    paragraph: Any,
    *,
    is_rtl: bool,
    font_name: str = "Arial",
    font_size: float | None = None,
    space_after: float | None = None,
    space_before: float | None = None,
    line_spacing: float = 1.25,
) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    pPr = paragraph._p.get_or_add_pPr()
    if is_rtl:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        bidi = pPr.find(qn("w:bidi"))
        if bidi is None:
            bidi = OxmlElement("w:bidi")
            pPr.append(bidi)
        bidi.set(qn("w:val"), "1")
    else:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT

    pf = paragraph.paragraph_format
    pf.line_spacing = line_spacing
    if space_after is not None:
        pf.space_after = Pt(space_after)
    if space_before is not None:
        pf.space_before = Pt(space_before)

    for run in paragraph.runs:
        _set_docx_run_fonts(run, font_name, font_size)


def _add_formatted_runs(
    paragraph: Any,
    text: str,
    *,
    font_name: str,
    font_size: float,
    color_rgb: Any | None = None,
    base_bold: bool = False,
    is_rtl: bool = False,
) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    parts = _INLINE_MD_TOKEN_RE.split(text or "")
    for part in parts:
        if not part:
            continue
        bold = base_bold
        italic = False
        display = part
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            bold = True
            display = part[2:-2]
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            display = part[1:-1]
        elif part.startswith("[") and "](" in part and part.endswith(")"):
            m = re.match(r"^\[([^\]]+)\]\(([^)]+)\)$", part)
            if m:
                display = f"{m.group(1)} ({m.group(2)})"
        run = paragraph.add_run(display)
        _set_docx_run_fonts(run, font_name, font_size, bold=bold)
        run.italic = italic
        if color_rgb is not None:
            run.font.color.rgb = color_rgb
        if is_rtl and _has_arabic(display):
            rPr = run._r.get_or_add_rPr()
            if rPr.find(qn("w:rtl")) is None:
                rtl_el = OxmlElement("w:rtl")
                rPr.append(rtl_el)


def _add_docx_page_number_footer(section: Any, *, is_rtl: bool, font_name: str) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import RGBColor

    footer = section.footer
    p = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    def _add_field(field_name: str) -> None:
        r_begin = p.add_run()
        _set_docx_run_fonts(r_begin, font_name, 9.5)
        fld1 = OxmlElement("w:fldChar")
        fld1.set(qn("w:fldCharType"), "begin")
        r_begin._r.append(fld1)

        r_instr = p.add_run()
        _set_docx_run_fonts(r_instr, font_name, 9.5)
        instr = OxmlElement("w:instrText")
        instr.set(qn("xml:space"), "preserve")
        instr.text = f" {field_name} "
        r_instr._r.append(instr)

        r_sep = p.add_run()
        _set_docx_run_fonts(r_sep, font_name, 9.5)
        fld2 = OxmlElement("w:fldChar")
        fld2.set(qn("w:fldCharType"), "separate")
        r_sep._r.append(fld2)

        r_val = p.add_run("1")
        _set_docx_run_fonts(r_val, font_name, 9.5)
        r_val.font.color.rgb = RGBColor(100, 116, 139)

        r_end = p.add_run()
        _set_docx_run_fonts(r_end, font_name, 9.5)
        fld3 = OxmlElement("w:fldChar")
        fld3.set(qn("w:fldCharType"), "end")
        r_end._r.append(fld3)

    muted = RGBColor(100, 116, 139)
    lbl1 = p.add_run("صفحة " if is_rtl else "Page ")
    _set_docx_run_fonts(lbl1, font_name, 9.5)
    lbl1.font.color.rgb = muted
    _add_field("PAGE")
    lbl2 = p.add_run(" من " if is_rtl else " of ")
    _set_docx_run_fonts(lbl2, font_name, 9.5)
    lbl2.font.color.rgb = muted
    _add_field("NUMPAGES")


def _write_styled_docx(
    title: str,
    content: str,
    dest_path: Path,
    *,
    metadata: dict[str, Any] | None = None,
    font_name: str = "Arial",
    font_size: float = 12.0,
) -> Path:
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    meta = metadata or {}
    doc = docx.Document()
    blocks = parse_markdown_blocks(content)
    rtl_doc = _is_predominantly_arabic(f"{title}\n{content}")
    if rtl_doc and font_name == "Arial":
        font_name = "Arial"

    # Page setup: A4, clean margins, running header & numbered footer
    for sec in doc.sections:
        sec.page_width = Inches(8.27)
        sec.page_height = Inches(11.69)
        sec.top_margin = Inches(0.85)
        sec.bottom_margin = Inches(0.85)
        sec.left_margin = Inches(0.85)
        sec.right_margin = Inches(0.85)
        sec.different_first_page_header_footer = True
        hdr = sec.header.paragraphs[0] if sec.header.paragraphs else sec.header.add_paragraph()
        hdr.alignment = WD_ALIGN_PARAGRAPH.RIGHT if rtl_doc else WD_ALIGN_PARAGRAPH.LEFT
        hr = hdr.add_run(title[:80])
        _set_docx_run_fonts(hr, font_name, 9.0)
        hr.font.color.rgb = RGBColor(148, 163, 184)
        _add_docx_page_number_footer(sec, is_rtl=rtl_doc, font_name=font_name)

    # Set Normal style baseline
    normal_style = doc.styles["Normal"]
    normal_style.font.name = font_name
    normal_style.font.size = Pt(font_size)

    navy = RGBColor(15, 42, 110)
    royal = RGBColor(30, 58, 138)
    teal = RGBColor(14, 116, 144)
    slate = RGBColor(51, 65, 85)
    muted = RGBColor(100, 116, 139)

    word_stats = estimate_document_pages(content, font_size=font_size)
    heading_blocks = [b for b in blocks if b["type"] == "heading"]
    is_full_report = bool(meta.get("include_cover")) or word_stats["word_count"] >= 350 or len(heading_blocks) >= 3

    if is_full_report:
        # Styled Cover Page
        spacer = doc.add_paragraph()
        spacer.paragraph_format.space_before = Pt(48)
        badge_p = doc.add_paragraph()
        badge_r = badge_p.add_run(
            "دراسة بحثية موثقة · Soony Research Engine" if rtl_doc else "Verified Research Monograph · Soony Research Engine"
        )
        _set_docx_run_fonts(badge_r, font_name, 11.5, bold=True)
        badge_r.font.color.rgb = teal
        _apply_docx_paragraph_rtl(badge_p, is_rtl=rtl_doc, font_name=font_name, space_after=10)

        h0 = doc.add_heading("", level=0)
        hr0 = h0.add_run(title)
        _set_docx_run_fonts(hr0, font_name, 24.0, bold=True)
        hr0.font.color.rgb = navy
        _apply_docx_paragraph_rtl(h0, is_rtl=rtl_doc, font_name=font_name, space_after=14)

        subtitle = str(meta.get("subtitle") or "").strip()
        if subtitle:
            sub_p = doc.add_paragraph()
            sr = sub_p.add_run(subtitle)
            _set_docx_run_fonts(sr, font_name, 13.0)
            sr.font.color.rgb = slate
            _apply_docx_paragraph_rtl(sub_p, is_rtl=rtl_doc, font_name=font_name, space_after=18)

        # Metadata box table on cover
        meta_rows = [
            ("تاريخ الإعداد" if rtl_doc else "Date", datetime.now().strftime("%Y-%m-%d")),
            ("عدد المصادر الموثقة" if rtl_doc else "Verified Sources", str(meta.get("sources_count", "-"))),
            ("نطاق البحث" if rtl_doc else "Target Scope", f"{meta.get('target_pages', word_stats['estimated_pages'])} {'صفحة' if rtl_doc else 'pages'}"),
            ("حجم المحتوى" if rtl_doc else "Word Count", f"~{word_stats['word_count']:,} {'كلمة' if rtl_doc else 'words'}"),
        ]
        mtbl = doc.add_table(rows=len(meta_rows), cols=2)
        mtbl.style = "Table Grid"
        if rtl_doc:
            tblPr = mtbl._tbl.tblPr
            if tblPr.find(qn("w:bidiVisual")) is None:
                tblPr.append(OxmlElement("w:bidiVisual"))
        for r_i, (k_lbl, v_lbl) in enumerate(meta_rows):
            for c_i, val in enumerate((k_lbl, v_lbl)):
                cell = mtbl.cell(r_i, c_i)
                cell.text = ""
                cp = cell.paragraphs[0]
                run = cp.add_run(val)
                _set_docx_run_fonts(run, font_name, 10.5, bold=(c_i == 0))
                run.font.color.rgb = navy if c_i == 0 else slate
                _apply_docx_paragraph_rtl(cp, is_rtl=rtl_doc, font_name=font_name, space_after=3)
                if c_i == 0:
                    tcPr = cell._tc.get_or_add_tcPr()
                    shd = OxmlElement("w:shd")
                    shd.set(qn("w:fill"), "EFF6FF")
                    tcPr.append(shd)

        doc.add_page_break()
    else:
        h0 = doc.add_heading("", level=0)
        hr0 = h0.add_run(title)
        _set_docx_run_fonts(hr0, font_name, 18.0, bold=True)
        hr0.font.color.rgb = navy
        _apply_docx_paragraph_rtl(h0, is_rtl=rtl_doc, font_name=font_name, space_after=8)

    seen_top_title = False
    for blk in blocks:
        btype = blk["type"]
        if btype == "page_break":
            doc.add_page_break()
            continue

        if btype == "hr":
            hr_p = doc.add_paragraph()
            pBdr = OxmlElement("w:pBdr")
            btm = OxmlElement("w:bottom")
            btm.set(qn("w:val"), "single")
            btm.set(qn("w:sz"), "6")
            btm.set(qn("w:space"), "1")
            btm.set(qn("w:color"), "CBD5E1")
            pBdr.append(btm)
            hr_p._p.get_or_add_pPr().append(pBdr)
            continue

        if btype == "image":
            raw_p = str(blk.get("path") or "").strip().removeprefix("file:///")
            img_path = Path(raw_p)
            alt_txt = str(blk.get("alt") or "").strip()
            if img_path.exists() and img_path.is_file():
                try:
                    ip = doc.add_paragraph()
                    ip.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    ip.paragraph_format.space_before = Pt(6)
                    ip.paragraph_format.space_after = Pt(2)
                    ip.paragraph_format.keep_with_next = True
                    ip.add_run().add_picture(str(img_path), width=Inches(5.3))
                    if alt_txt:
                        cap = doc.add_paragraph()
                        cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        cap_r = cap.add_run(alt_txt)
                        _set_docx_run_fonts(cap_r, font_name, max(9.5, font_size - 1.5))
                        cap_r.font.color.rgb = muted
                        cap.paragraph_format.space_after = Pt(8)
                        if rtl_doc or _has_arabic(alt_txt):
                            pPr_c = cap._p.get_or_add_pPr()
                            if pPr_c.find(qn("w:bidi")) is None:
                                bd = OxmlElement("w:bidi")
                                bd.set(qn("w:val"), "1")
                                pPr_c.append(bd)
                except Exception:
                    pass
            continue

        if btype == "heading":
            lvl = int(blk["level"])
            htxt = str(blk["text"]).strip()
            if lvl == 1 and not seen_top_title and (htxt == title or len(blocks) > 3):
                seen_top_title = True
                if is_full_report:
                    continue
            h_rtl = rtl_doc or _has_arabic(htxt)
            word_lvl = min(3, max(1, lvl))
            sz_map = {1: min(20.0, font_size + 6.0), 2: min(17.0, font_size + 3.5), 3: min(14.5, font_size + 1.5), 4: font_size + 0.5}
            hp = doc.add_heading("", level=word_lvl)
            _add_formatted_runs(
                hp,
                htxt,
                font_name=font_name,
                font_size=sz_map.get(lvl, font_size + 1.5),
                color_rgb=navy if lvl == 1 else (royal if lvl == 2 else teal),
                base_bold=True,
                is_rtl=h_rtl,
            )
            hp.paragraph_format.keep_with_next = True
            _apply_docx_paragraph_rtl(
                hp,
                is_rtl=h_rtl,
                font_name=font_name,
                space_before=10.0 if lvl <= 2 else 6.0,
                space_after=4.0,
            )
            continue

        if btype == "bullet":
            txt = str(blk["text"]).strip()
            b_rtl = rtl_doc or _has_arabic(txt)
            style_name = "List Number" if blk.get("ordered") else "List Bullet"
            try:
                bp = doc.add_paragraph(style=style_name)
            except Exception:
                bp = doc.add_paragraph()
            _add_formatted_runs(bp, txt, font_name=font_name, font_size=font_size, color_rgb=slate, is_rtl=b_rtl)
            _apply_docx_paragraph_rtl(bp, is_rtl=b_rtl, font_name=font_name, space_after=3.5)
            continue

        if btype == "blockquote":
            qtxt = str(blk["text"]).strip()
            q_rtl = rtl_doc or _has_arabic(qtxt)
            qp = doc.add_paragraph()
            _add_formatted_runs(qp, qtxt, font_name=font_name, font_size=max(10.0, font_size - 0.5), color_rgb=teal, is_rtl=q_rtl)
            _apply_docx_paragraph_rtl(qp, is_rtl=q_rtl, font_name=font_name, space_before=4.0, space_after=6.0)
            pPr = qp._p.get_or_add_pPr()
            shd = OxmlElement("w:shd")
            shd.set(qn("w:fill"), "F0F9FF")
            pPr.append(shd)
            continue

        if btype == "code":
            cp = doc.add_paragraph()
            run = cp.add_run(str(blk["text"]))
            _set_docx_run_fonts(run, "Consolas", 9.5)
            run.font.color.rgb = RGBColor(30, 41, 59)
            pPr = cp._p.get_or_add_pPr()
            shd = OxmlElement("w:shd")
            shd.set(qn("w:fill"), "F1F5F9")
            pPr.append(shd)
            continue

        if btype == "table":
            rows = blk["rows"]
            if not rows:
                continue
            cols = max(len(r) for r in rows)
            tbl = doc.add_table(rows=len(rows), cols=cols)
            tbl.style = "Table Grid"
            if rtl_doc:
                tblPr = tbl._tbl.tblPr
                if tblPr.find(qn("w:bidiVisual")) is None:
                    tblPr.append(OxmlElement("w:bidiVisual"))
            for r_i, row in enumerate(rows):
                # Repeat header row on page splits
                if r_i == 0:
                    trPr = tbl.rows[0]._tr.get_or_add_trPr()
                    trPr.append(OxmlElement("w:tblHeader"))
                for c_i in range(cols):
                    val = str(row[c_i]) if c_i < len(row) else ""
                    cell = tbl.cell(r_i, c_i)
                    cell.text = ""
                    cp = cell.paragraphs[0]
                    c_rtl = rtl_doc or _has_arabic(val)
                    _add_formatted_runs(
                        cp,
                        val,
                        font_name=font_name,
                        font_size=max(9.5, font_size - 1.0),
                        color_rgb=RGBColor(255, 255, 255) if r_i == 0 else slate,
                        base_bold=(r_i == 0),
                        is_rtl=c_rtl,
                    )
                    _apply_docx_paragraph_rtl(cp, is_rtl=c_rtl, font_name=font_name, space_after=2.0, line_spacing=1.15)
                    tcPr = cell._tc.get_or_add_tcPr()
                    if r_i == 0:
                        shd = OxmlElement("w:shd")
                        shd.set(qn("w:fill"), "1E3A8A")
                        tcPr.append(shd)
                    elif r_i % 2 == 0:
                        shd = OxmlElement("w:shd")
                        shd.set(qn("w:fill"), "F8FAFC")
                        tcPr.append(shd)
            sp = doc.add_paragraph()
            sp.paragraph_format.space_after = Pt(4)
            continue

        # Default paragraph
        txt = str(blk["text"]).strip()
        if txt:
            p_rtl = rtl_doc or _has_arabic(txt)
            p = doc.add_paragraph()
            _add_formatted_runs(p, txt, font_name=font_name, font_size=font_size, color_rgb=slate, is_rtl=p_rtl)
            _apply_docx_paragraph_rtl(p, is_rtl=p_rtl, font_name=font_name, space_after=5.5)

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(dest_path))
    return dest_path


def _find_pdf_font_pair() -> tuple[Path | None, Path | None]:
    candidates = [
        (Path(r"C:\Windows\Fonts\tahoma.ttf"), Path(r"C:\Windows\Fonts\tahomabd.ttf")),
        (Path(r"C:\Windows\Fonts\arial.ttf"), Path(r"C:\Windows\Fonts\arialbd.ttf")),
        (Path(r"C:\Windows\Fonts\calibri.ttf"), Path(r"C:\Windows\Fonts\calibrib.ttf")),
        (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")),
    ]
    for reg, bold in candidates:
        if reg.exists():
            return reg, (bold if bold.exists() else reg)
    return None, None


def _shape_visual_line(line: str, *, is_rtl: bool, arabic_reshaper_mod: Any, get_display_fn: Any) -> str:
    clean = _sanitize_pdf_text(line)
    if _has_arabic(clean):
        try:
            reshaped = arabic_reshaper_mod.reshape(clean)
            return get_display_fn(reshaped, base_dir="R" if is_rtl else "L")
        except Exception:
            return clean
    return clean


def _wrap_logical_lines(
    pdf: Any,
    text: str,
    max_width: float,
    *,
    is_rtl: bool,
    arabic_reshaper_mod: Any,
) -> list[str]:
    """Wraps logical text to max_width BEFORE BiDi reversal so multi-line Arabic reads top-to-bottom."""
    clean = _sanitize_pdf_text(text).strip()
    if not clean:
        return []
    words = clean.split()
    lines: list[str] = []
    cur: list[str] = []

    def _measure(s: str) -> float:
        probe = s
        if _has_arabic(s):
            try:
                probe = arabic_reshaper_mod.reshape(s)
            except Exception:
                probe = s
        return float(pdf.get_string_width(probe))

    for w in words:
        cand = (" ".join(cur + [w])).strip()
        if not cur or _measure(cand) <= max_width:
            cur.append(w)
            continue
        lines.append(" ".join(cur))
        # Handle single ultra-long token (like a URL) gracefully
        if _measure(w) > max_width:
            chunk = ""
            for ch in w:
                if chunk and _measure(chunk + ch) > max_width:
                    lines.append(chunk)
                    chunk = ch
                else:
                    chunk += ch
            cur = [chunk] if chunk else []
        else:
            cur = [w]
    if cur:
        lines.append(" ".join(cur))
    return lines


def _write_styled_pdf_fpdf(
    title: str,
    content: str,
    dest_path: Path,
    *,
    metadata: dict[str, Any] | None = None,
    font_size: float = 12.0,
) -> Path:
    import arabic_reshaper
    from bidi.algorithm import get_display
    from fpdf import FPDF

    meta = metadata or {}
    body_fs = max(9.0, min(20.0, float(font_size or 12.0)))
    body_lh = round(body_fs * 0.56, 2)
    rtl_doc = _is_predominantly_arabic(f"{title}\n{content}")
    blocks = parse_markdown_blocks(content)
    word_stats = estimate_document_pages(content, font_size=body_fs)
    heading_blocks = [b for b in blocks if b["type"] == "heading"]
    is_full_report = bool(meta.get("include_cover")) or word_stats["word_count"] >= 350 or len(heading_blocks) >= 3

    reg_font, bold_font = _find_pdf_font_pair()
    font_family = "SoonyArabic" if reg_font else "Helvetica"

    class _SoonyPDF(FPDF):
        def header(self) -> None:
            if self.page_no() <= (1 if is_full_report else 0):
                return
            self.set_font(font_family, "", 8.5)
            self.set_text_color(130, 145, 165)
            hdr_vis = _shape_visual_line(title[:70], is_rtl=rtl_doc, arabic_reshaper_mod=arabic_reshaper, get_display_fn=get_display)
            self.set_xy(self.l_margin, 8)
            self.cell(self.epw, 5, hdr_vis, align="R" if rtl_doc else "L")
            self.set_draw_color(220, 228, 238)
            self.line(self.l_margin, 14.5, self.w - self.r_margin, 14.5)
            self.set_y(18)

        def footer(self) -> None:
            if is_full_report and self.page_no() == 1:
                return
            self.set_y(-13)
            self.set_font(font_family, "", 9)
            self.set_text_color(110, 125, 145)
            if rtl_doc:
                lbl = f"صفحة {self.page_no()} من {{nb}}"
            else:
                lbl = f"Page {self.page_no()} of {{nb}}"
            vis = _shape_visual_line(lbl, is_rtl=rtl_doc, arabic_reshaper_mod=arabic_reshaper, get_display_fn=get_display)
            self.cell(self.epw, 8, vis, align="C")

    pdf = _SoonyPDF(format="A4")
    pdf.alias_nb_pages()
    pdf.set_margins(18, 18, 18)
    pdf.set_auto_page_break(auto=True, margin=18)

    if reg_font:
        pdf.add_font(font_family, "", str(reg_font))
        pdf.add_font(font_family, "B", str(bold_font or reg_font))

    def _draw_wrapped_lines(
        logical_text: str,
        *,
        size: float = 11.0,
        bold: bool = False,
        color: tuple[int, int, int] = (38, 48, 66),
        line_h: float = 6.5,
        is_rtl: bool | None = None,
        indent: float = 0.0,
    ) -> None:
        rtl_flag = (rtl_doc or _has_arabic(logical_text)) if is_rtl is None else is_rtl
        pdf.set_font(font_family, "B" if bold else "", size)
        pdf.set_text_color(*color)
        avail_w = max(30.0, pdf.epw - indent)
        wlines = _wrap_logical_lines(
            pdf, logical_text, avail_w, is_rtl=rtl_flag, arabic_reshaper_mod=arabic_reshaper
        )
        for wl in wlines:
            if pdf.get_y() > pdf.h - pdf.b_margin - line_h:
                pdf.add_page()
                pdf.set_font(font_family, "B" if bold else "", size)
                pdf.set_text_color(*color)
            vis = _shape_visual_line(wl, is_rtl=rtl_flag, arabic_reshaper_mod=arabic_reshaper, get_display_fn=get_display)
            x_pos = pdf.l_margin if rtl_flag else (pdf.l_margin + indent)
            pdf.set_x(x_pos)
            pdf.cell(avail_w, line_h, vis, align="R" if rtl_flag else "L", new_x="LMARGIN", new_y="NEXT")

    pdf.add_page()

    if is_full_report:
        # Styled Cover Page
        pdf.set_fill_color(15, 42, 110)
        pdf.rect(0, 0, pdf.w, 16, style="F")
        pdf.set_y(48)
        badge = "دراسة بحثية موثقة - Soony Research Engine" if rtl_doc else "Verified Research Monograph - Soony Research Engine"
        _draw_wrapped_lines(badge, size=11.5, bold=True, color=(14, 116, 144), line_h=7.0, is_rtl=rtl_doc)
        pdf.ln(4)
        _draw_wrapped_lines(title, size=21.0, bold=True, color=(15, 42, 110), line_h=11.5, is_rtl=rtl_doc)
        subtitle = str(meta.get("subtitle") or "").strip()
        if subtitle:
            pdf.ln(3)
            _draw_wrapped_lines(subtitle, size=12.0, bold=False, color=(71, 85, 105), line_h=7.0, is_rtl=rtl_doc)

        pdf.ln(14)
        pdf.set_draw_color(203, 213, 225)
        pdf.set_fill_color(248, 250, 252)
        box_y = pdf.get_y()
        pdf.rect(pdf.l_margin, box_y, pdf.epw, 38, style="FD")
        pdf.set_y(box_y + 6)
        meta_lines = [
            f"{'تاريخ الإعداد:' if rtl_doc else 'Date:'} {datetime.now().strftime('%Y-%m-%d')}",
            f"{'عدد المصادر:' if rtl_doc else 'Verified Sources:'} {meta.get('sources_count', '-')}",
            f"{'حجم التقرير:' if rtl_doc else 'Length:'} ~{word_stats['word_count']:,} {'كلمة' if rtl_doc else 'words'}",
        ]
        for ml in meta_lines:
            _draw_wrapped_lines(ml, size=10.5, bold=False, color=(30, 41, 59), line_h=8.0, is_rtl=rtl_doc, indent=6.0)
        pdf.add_page()
    else:
        _draw_wrapped_lines(title, size=15.5, bold=True, color=(15, 42, 110), line_h=9.0, is_rtl=rtl_doc)
        pdf.ln(3)

    seen_top_title = False
    for blk in blocks:
        btype = blk["type"]
        if btype == "page_break":
            pdf.add_page()
            continue
        if btype == "hr":
            pdf.ln(2)
            pdf.set_draw_color(203, 213, 225)
            pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
            pdf.ln(3)
            continue
        if btype == "image":
            raw_p = str(blk.get("path") or "").strip().removeprefix("file:///")
            img_path = Path(raw_p)
            alt_txt = str(blk.get("alt") or "").strip()
            if img_path.exists() and img_path.is_file():
                try:
                    from PIL import Image as _PILImage

                    with _PILImage.open(img_path) as im:
                        iw, ih = im.size
                    draw_w = min(pdf.epw * 0.82, 138.0)
                    draw_h = draw_w * (float(ih) / max(1.0, float(iw)))
                    if draw_h > 96.0:
                        scale = 96.0 / draw_h
                        draw_h = 96.0
                        draw_w *= scale
                    if pdf.get_y() + draw_h + 16 > pdf.h - pdf.b_margin:
                        pdf.add_page()
                    x_img = pdf.l_margin + (pdf.epw - draw_w) / 2.0
                    y_img = pdf.get_y() + 2.0
                    pdf.image(str(img_path), x=x_img, y=y_img, w=draw_w, h=draw_h)
                    pdf.set_y(y_img + draw_h + 2.5)
                    if alt_txt:
                        _draw_wrapped_lines(
                            alt_txt,
                            size=max(9.0, body_fs - 1.5),
                            bold=False,
                            color=(100, 116, 139),
                            line_h=max(5.0, body_lh - 1.0),
                        )
                    pdf.ln(2.5)
                except Exception:
                    pass
            continue
        if btype == "heading":
            lvl = int(blk["level"])
            htxt = str(blk["text"]).strip()
            if lvl == 1 and not seen_top_title and (htxt == title or len(blocks) > 3):
                seen_top_title = True
                if is_full_report:
                    continue
            if pdf.get_y() > pdf.h - pdf.b_margin - 26:
                pdf.add_page()
            pdf.ln(3.5 if lvl <= 2 else 2.0)
            sz = min(20.0, body_fs + 4.5) if lvl == 1 else (min(17.5, body_fs + 2.5) if lvl == 2 else body_fs + 1.0)
            col = (15, 42, 110) if lvl == 1 else ((30, 58, 138) if lvl == 2 else (14, 116, 144))
            _draw_wrapped_lines(htxt, size=sz, bold=True, color=col, line_h=round(sz * 0.56, 2))
            pdf.ln(1.5)
            continue
        if btype == "bullet":
            txt = _strip_inline_md(str(blk["text"]).strip())
            pref = f"{blk.get('prefix', '-')}" if blk.get("ordered") else "-"
            _draw_wrapped_lines(f"{pref} {txt}", size=max(9.0, body_fs - 0.2), bold=False, color=(38, 48, 66), line_h=body_lh, indent=4.0)
            pdf.ln(1.0)
            continue
        if btype == "blockquote":
            qtxt = _strip_inline_md(str(blk["text"]).strip())
            _draw_wrapped_lines(qtxt, size=max(9.0, body_fs - 0.5), bold=False, color=(14, 116, 144), line_h=body_lh, indent=6.0)
            pdf.ln(1.5)
            continue
        if btype == "code":
            _draw_wrapped_lines(str(blk["text"]), size=9.2, bold=False, color=(30, 41, 59), line_h=5.2, is_rtl=False, indent=4.0)
            pdf.ln(2.0)
            continue
        if btype == "table":
            rows = blk["rows"]
            if not rows:
                continue
            cols = max(len(r) for r in rows)
            col_w = pdf.epw / max(1, cols)
            tbl_fs = max(8.5, body_fs - 1.5)
            pdf.ln(2)
            for r_i, row in enumerate(rows):
                ordered_cells = [str(row[i]) if i < len(row) else "" for i in range(cols)]
                if rtl_doc:
                    ordered_cells = list(reversed(ordered_cells))
                pdf.set_font(font_family, "B" if r_i == 0 else "", tbl_fs)
                wrapped_cols = [
                    _wrap_logical_lines(
                        pdf,
                        c_txt,
                        max(14.0, col_w - 4.0),
                        is_rtl=rtl_doc or _has_arabic(c_txt),
                        arabic_reshaper_mod=arabic_reshaper,
                    )
                    or [""]
                    for c_txt in ordered_cells
                ]
                max_lines = max(len(wc) for wc in wrapped_cols)
                row_h = max(7.5, max_lines * 5.2 + 2.5)
                if pdf.get_y() + row_h > pdf.h - pdf.b_margin:
                    pdf.add_page()
                    pdf.set_font(font_family, "B" if r_i == 0 else "", tbl_fs)

                y0 = pdf.get_y()
                for c_idx, cell_lines in enumerate(wrapped_cols):
                    x0 = pdf.l_margin + c_idx * col_w
                    if r_i == 0:
                        pdf.set_fill_color(30, 58, 138)
                        pdf.set_text_color(255, 255, 255)
                        fill = True
                    elif r_i % 2 == 0:
                        pdf.set_fill_color(248, 250, 252)
                        pdf.set_text_color(38, 48, 66)
                        fill = True
                    else:
                        pdf.set_fill_color(255, 255, 255)
                        pdf.set_text_color(38, 48, 66)
                        fill = True
                    pdf.set_draw_color(203, 213, 225)
                    pdf.rect(x0, y0, col_w, row_h, style="FD" if fill else "D")
                    c_rtl = rtl_doc or _has_arabic(" ".join(cell_lines))
                    for ln_i, ln_txt in enumerate(cell_lines):
                        vis = _shape_visual_line(
                            ln_txt, is_rtl=c_rtl, arabic_reshaper_mod=arabic_reshaper, get_display_fn=get_display
                        )
                        pdf.set_xy(x0 + 2.0, y0 + 1.2 + ln_i * 5.2)
                        pdf.cell(max(10.0, col_w - 4.0), 5.0, vis, align="R" if c_rtl else "L")
                pdf.set_y(y0 + row_h)
            pdf.ln(3)
            continue

        # Default paragraph
        txt = _strip_inline_md(str(blk["text"]).strip())
        if txt:
            _draw_wrapped_lines(txt, size=body_fs, bold=False, color=(38, 48, 66), line_h=body_lh)
            pdf.ln(1.8)

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(dest_path))
    return dest_path


def _convert_docx_to_pdf_office(
    docx_path: Path,
    pdf_path: Path,
    *,
    allow_word_com_in_pytest: bool = False,
) -> tuple[bool, str]:
    """Converts DOCX -> PDF using LibreOffice headless or hidden Word COM when available."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice:
        try:
            proc = subprocess.run(
                [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(pdf_path.parent), str(docx_path)],
                capture_output=True,
                timeout=45,
                check=False,
            )
            generated = pdf_path.parent / f"{docx_path.stem}.pdf"
            if proc.returncode == 0 and generated.exists() and generated.stat().st_size > 200:
                if generated != pdf_path:
                    shutil.move(str(generated), str(pdf_path))
                return True, "libreoffice"
        except Exception:
            pass

    if sys.platform == "win32" and (allow_word_com_in_pytest or not os.environ.get("PYTEST_CURRENT_TEST")):
        import gc

        try:
            import comtypes
            import comtypes.client

            comtypes.CoInitialize()
            created_new = False
            word = None
            doc = None
            try:
                try:
                    word = comtypes.client.GetActiveObject("Word.Application", dynamic=True)
                except Exception:
                    word = comtypes.client.CreateObject("Word.Application", dynamic=True)
                    created_new = True
                    word.Visible = False
                try:
                    word.DisplayAlerts = 0
                except Exception:
                    pass
                doc = word.Documents.Open(str(docx_path.resolve()), ReadOnly=True, Visible=False)
                # 17 == wdExportFormatPDF
                doc.ExportAsFixedFormat(str(pdf_path.resolve()), 17)
                if pdf_path.exists() and pdf_path.stat().st_size > 200:
                    return True, "word_com"
            finally:
                try:
                    if doc is not None:
                        doc.Close(0)
                except Exception:
                    pass
                doc = None
                try:
                    if created_new and word is not None:
                        word.Quit(0)
                except Exception:
                    pass
                word = None
                gc.collect()
                try:
                    comtypes.CoUninitialize()
                except Exception:
                    pass
        except Exception:
            pass

    return False, ""


def export_research_bundle(
    title: str,
    markdown_content: str,
    outputs_dir: Path,
    *,
    formats: tuple[str, ...] | list[str] = ("docx", "pdf", "md"),
    metadata: dict[str, Any] | None = None,
    prefer_office_pdf: bool = False,
    font_size: float = 12.0,
    font_name: str = "Arial",
    stem_override: str | None = None,
) -> dict[str, Any]:
    """
    Exports a research report simultaneously into styled .docx, .pdf, and .md inside outputs_dir.
    Returns exact file paths, PDF engine used, word count, and accurate page count metadata.
    """
    outputs_dir.mkdir(parents=True, exist_ok=True)
    stem = stem_override or _safe_filename_stem(title, default="soony_research")
    req_fmts = {str(f).lower().strip().lstrip(".") for f in formats}
    files: dict[str, str] = {}
    pdf_engine = ""

    md_text = markdown_content if markdown_content.lstrip().startswith("# ") else f"# {title}\n\n{markdown_content}\n"
    if "md" in req_fmts or "markdown" in req_fmts:
        md_path = outputs_dir / f"{stem}.md"
        md_path.write_text(md_text, encoding="utf-8")
        files["md"] = str(md_path)

    docx_path: Path | None = None
    if "docx" in req_fmts or (prefer_office_pdf and "pdf" in req_fmts):
        docx_path = outputs_dir / f"{stem}.docx"
        _write_styled_docx(title, md_text, docx_path, metadata=metadata, font_name=font_name, font_size=font_size)
        if "docx" in req_fmts:
            files["docx"] = str(docx_path)

    pdf_pages = 0
    if "pdf" in req_fmts:
        pdf_path = outputs_dir / f"{stem}.pdf"
        converted = False
        if prefer_office_pdf and docx_path is not None and docx_path.exists():
            converted, pdf_engine = _convert_docx_to_pdf_office(docx_path, pdf_path)
        if not converted:
            _write_styled_pdf_fpdf(title, md_text, pdf_path, metadata=metadata, font_size=font_size)
            pdf_engine = "fpdf2"
        files["pdf"] = str(pdf_path)
        pdf_pages = count_pdf_pages(pdf_path)
        if "docx" not in req_fmts and docx_path is not None and docx_path.exists():
            try:
                docx_path.unlink()
            except Exception:
                pass

    stats = estimate_document_pages(md_text, font_size=font_size)
    docx_est_pages = (
        count_docx_estimated_pages(Path(files["docx"]), font_size=font_size)
        if "docx" in files
        else stats["estimated_pages"]
    )
    accurate_pages = pdf_pages if pdf_pages > 0 else docx_est_pages

    return {
        "ok": bool(files),
        "stem": stem,
        "files": files,
        "docx_path": files.get("docx", ""),
        "pdf_path": files.get("pdf", ""),
        "md_path": files.get("md", ""),
        "folder_path": str(outputs_dir),
        "pdf_engine": pdf_engine,
        "pdf_pages": pdf_pages,
        "docx_estimated_pages": docx_est_pages,
        "estimated_pages": accurate_pages,
        "word_count": stats["word_count"],
        "font_size": float(font_size),
    }


def generate_artifact_file(
    title: str,
    kind: str,
    content: str,
    outputs_dir: Path,
) -> tuple[str, str]:
    """
    Creates an actual document on disk using lazy-loaded office/PDF libraries so idle RAM stays minimal.
    Returns (file_path, folder_path).
    """
    outputs_dir.mkdir(parents=True, exist_ok=True)
    fmt = kind.lower().strip()

    if fmt in {"note", "table", "study_plan", "comparison", "diagram", "md", "markdown"}:
        path = outputs_dir / _safe_filename(title, "md")
        md_body = content if content.lstrip().startswith("# ") else f"# {title}\n\n{content}\n"
        path.write_text(md_body, encoding="utf-8")
        return str(path), str(outputs_dir)

    if fmt == "docx":
        path = outputs_dir / _safe_filename(title, "docx")
        _write_styled_docx(title, content, path)
        return str(path), str(outputs_dir)

    if fmt == "xlsx":
        import openpyxl  # lazy import
        from openpyxl.styles import Font, PatternFill

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Soony Output"
        ws.views.sheetView[0].rightToLeft = True
        lines = content.splitlines()
        table_rows = _parse_markdown_table(lines)

        if table_rows:
            for r_idx, row in enumerate(table_rows, start=1):
                for c_idx, val in enumerate(row, start=1):
                    cell = ws.cell(row=r_idx, column=c_idx, value=val)
                    if r_idx == 1:
                        cell.font = Font(bold=True, color="FFFFFF")
                        cell.fill = PatternFill("solid", fgColor="0284C7")
        else:
            ws.cell(row=1, column=1, value=title).font = Font(bold=True, size=13)
            for idx, ln in enumerate([l.strip() for l in lines if l.strip()], start=2):
                ws.cell(row=idx, column=1, value=ln)

        for col in ws.columns:
            max_len = max((len(str(c.value or "")) for c in col), default=12)
            ws.column_dimensions[col[0].column_letter].width = min(50, max(14, max_len + 4))

        path = outputs_dir / _safe_filename(title, "xlsx")
        wb.save(str(path))
        return str(path), str(outputs_dir)

    if fmt == "pptx":
        from pptx import Presentation  # lazy import

        prs = Presentation()
        title_slide = prs.slides.add_slide(prs.slide_layouts[0])
        title_slide.shapes.title.text = title
        if len(title_slide.placeholders) > 1:
            title_slide.placeholders[1].text = "تم الإنشاء بواسطة Soony AI"

        sections: list[tuple[str, list[str]]] = []
        cur_heading = "الملخص"
        cur_bullets: list[str] = []
        for ln in content.splitlines():
            s = ln.strip()
            if not s:
                continue
            if s.startswith("#"):
                if cur_bullets:
                    sections.append((cur_heading, cur_bullets))
                cur_heading = s.lstrip("# ").strip()
                cur_bullets = []
            else:
                cur_bullets.append(s.lstrip("-* ").strip())
        if cur_bullets:
            sections.append((cur_heading, cur_bullets))

        for heading, bullets in sections[:12]:
            slide = prs.slides.add_slide(prs.slide_layouts[1])
            slide.shapes.title.text = heading
            tf = slide.placeholders[1].text_frame
            tf.clear()
            for i, b in enumerate(bullets[:8]):
                p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                p.text = b

        path = outputs_dir / _safe_filename(title, "pptx")
        prs.save(str(path))
        return str(path), str(outputs_dir)

    if fmt == "pdf":
        path = outputs_dir / _safe_filename(title, "pdf")
        _write_styled_pdf_fpdf(title, content, path)
        return str(path), str(outputs_dir)

    # Default fallback -> markdown
    path = outputs_dir / _safe_filename(title, "md")
    md_body = content if content.lstrip().startswith("# ") else f"# {title}\n\n{content}\n"
    path.write_text(md_body, encoding="utf-8")
    return str(path), str(outputs_dir)


def extract_attachment_text(filename: str, raw_bytes: bytes, max_chars: int = 18000) -> str:
    """Extracts readable text from uploaded PDF/DOCX/XLSX/TXT/CSV/code files."""
    ext = Path(filename).suffix.lower()
    if ext in {".txt", ".md", ".csv", ".json", ".py", ".ts", ".tsx", ".js", ".html", ".css", ".log"}:
        return raw_bytes.decode("utf-8", errors="replace")[:max_chars]

    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw_bytes))
        pages: list[str] = []
        total = 0
        for p in reader.pages[:120]:
            txt = p.extract_text() or ""
            pages.append(txt)
            total += len(txt)
            if total >= max_chars:
                break
        return "\n\n".join(pages)[:max_chars]

    if ext == ".docx":
        import docx

        doc = docx.Document(io.BytesIO(raw_bytes))
        parts = [p.text for p in doc.paragraphs if p.text.strip()]
        for tbl in doc.tables:
            for row in tbl.rows:
                row_txt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
                if row_txt:
                    parts.append(row_txt)
        return "\n".join(parts)[:max_chars]

    if ext == ".xlsx":
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True, read_only=True)
        lines: list[str] = []
        for sheet in wb.sheetnames[:4]:
            ws = wb[sheet]
            lines.append(f"[Sheet: {sheet}]")
            for idx, row in enumerate(ws.iter_rows(values_only=True)):
                if idx > 80:
                    break
                vals = [str(v) if v is not None else "" for v in row]
                if any(vals):
                    lines.append(" | ".join(vals))
        return "\n".join(lines)[:max_chars]

    return ""
