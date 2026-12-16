from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

_ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
_ARABIC_PRES_RE = re.compile(r"[\uFB50-\uFDFF\uFE70-\uFEFF]")
_INLINE_MD_TOKEN_RE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\))")
_IMG_LINE_RE = re.compile(r"(?m)^!\[[^\]]*\]\([^)]+\)\s*$")
_HEADING_LINE_RE = re.compile(r"(?m)^#{1,3}\s+")
_TABLE_HEADER_RE = re.compile(r"(?m)^\|.+\|\s*\n\|[\s:\-|]+\|")
_PAGE_BREAK_RE = re.compile(r"(?m)^(?:<!--\s*PAGE_BREAK\s*-->|\\pagebreak|\f)\s*$")
_AR_INDIC_TRANS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_CONCLUSION_MARKER_RE = re.compile(
    r"(?im)^(?:<!--\s*PAGE_BREAK\s*-->\s*\n+)?#{1,3}\s*"
    r"(?:الخاتمة(?:\s+والتوصيات)?|المصادر(?:\s+والمراجع)?|المراجع|قائمة المصادر|"
    r"Conclusion(?:\s+and\s+Recommendations)?|References(?:\s+and\s+Bibliography)?|Bibliography)\b"
)
_CONCLUSION_TEXT_RE = re.compile(
    r"^(?:الخاتمة(?:\s+والتوصيات)?|المصادر(?:\s+والمراجع)?|المراجع|قائمة المصادر|"
    r"Conclusion(?:\s+and\s+Recommendations)?|References(?:\s+and\s+Bibliography)?|Bibliography)\b",
    re.I,
)
_CHAPTER_HEADING_NUM_RE = re.compile(
    r"(?:الفصل|الباب|chapter|part)\s*(?:رقم\s*)?(\d{1,4})\b",
    re.I,
)
_PDF_RTL_CHAPTER_NUM_RE = re.compile(
    r"(?<!\d)(\d{1,4})\s*(?:الفصل|الباب)(?:\b|$)",
    re.I,
)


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
    """Estimates page count from word count, headings, tables, page breaks, and embedded images."""
    wpp = words_per_page if words_per_page is not None else _words_per_page_for_font(font_size)
    raw = content or ""
    images = len(_IMG_LINE_RE.findall(raw))
    no_imgs = _IMG_LINE_RE.sub(" ", raw)
    page_breaks = len(_PAGE_BREAK_RE.findall(no_imgs))
    no_markers = _PAGE_BREAK_RE.sub(" ", no_imgs)
    clean = _strip_inline_md(no_markers)
    words = len(clean.split())
    headings = len(_HEADING_LINE_RE.findall(raw))
    tables = len(_TABLE_HEADER_RE.findall(raw))
    effective_words = words + headings * 25 + tables * 65 + images * 110 + page_breaks * 65
    pages = max(1 + page_breaks, round(effective_words / max(140, wpp))) if (words > 0 or images > 0) else 1
    return {
        "word_count": words,
        "char_count": len(clean),
        "headings_count": headings,
        "tables_count": tables,
        "images_count": images,
        "page_breaks": page_breaks,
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
        from docx.oxml.ns import qn

        wpp = words_per_page if words_per_page is not None else _words_per_page_for_font(font_size)
        doc = docx.Document(str(docx_path))
        qn_br = qn("w:br")
        qn_type = qn("w:type")
        words = 0
        breaks = 0
        for p in doc.paragraphs:
            txt = p.text
            if txt:
                words += len(txt.split())
            for br in p._p.iter(qn_br):
                if br.get(qn_type) == "page":
                    breaks += 1
        tbl_words = sum(len(c.text.split()) for t in doc.tables for r in t.rows for c in r.cells if c.text)
        imgs = len(getattr(doc, "inline_shapes", []) or [])
        total_w = words + tbl_words + len(doc.tables) * 45 + imgs * 110 + breaks * 55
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
    apply_run_fonts: bool = True,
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

    if apply_run_fonts:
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


def _render_blocks_to_docx(
    doc: Any,
    blocks: list[dict[str, Any]],
    *,
    title: str = "",
    rtl_doc: bool = False,
    font_name: str = "Arial",
    font_size: float = 12.0,
    is_full_report: bool = False,
    skip_first_h1: bool = True,
) -> list[Any]:
    """Appends structured Markdown blocks into a python-docx Document and returns added body XML elements."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    navy = RGBColor(15, 42, 110)
    royal = RGBColor(30, 58, 138)
    teal = RGBColor(14, 116, 144)
    slate = RGBColor(51, 65, 85)
    muted = RGBColor(100, 116, 139)
    white = RGBColor(255, 255, 255)
    code_ink = RGBColor(30, 41, 59)

    qn_pBdr = qn("w:pBdr")
    qn_bottom = qn("w:bottom")
    qn_val = qn("w:val")
    qn_sz = qn("w:sz")
    qn_space = qn("w:space")
    qn_color = qn("w:color")
    qn_bidi = qn("w:bidi")
    qn_shd = qn("w:shd")
    qn_fill = qn("w:fill")
    qn_bidi_vis = qn("w:bidiVisual")
    qn_tbl_hdr = qn("w:tblHeader")

    added_elements: list[Any] = []
    seen_top_title = False

    for blk in blocks:
        btype = blk["type"]
        if btype == "page_break":
            pb = doc.add_page_break()
            added_elements.append(pb._p)
            continue

        if btype == "hr":
            hr_p = doc.add_paragraph()
            pBdr = OxmlElement("w:pBdr")
            btm = OxmlElement("w:bottom")
            btm.set(qn_val, "single")
            btm.set(qn_sz, "6")
            btm.set(qn_space, "1")
            btm.set(qn_color, "CBD5E1")
            pBdr.append(btm)
            hr_p._p.get_or_add_pPr().append(pBdr)
            added_elements.append(hr_p._p)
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
                    added_elements.append(ip._p)
                    if alt_txt:
                        cap = doc.add_paragraph()
                        cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        cap_r = cap.add_run(alt_txt)
                        _set_docx_run_fonts(cap_r, font_name, max(9.5, font_size - 1.5))
                        cap_r.font.color.rgb = muted
                        cap.paragraph_format.space_after = Pt(8)
                        if rtl_doc or _has_arabic(alt_txt):
                            pPr_c = cap._p.get_or_add_pPr()
                            if pPr_c.find(qn_bidi) is None:
                                bd = OxmlElement("w:bidi")
                                bd.set(qn_val, "1")
                                pPr_c.append(bd)
                        added_elements.append(cap._p)
                except Exception:
                    pass
            continue

        if btype == "heading":
            lvl = int(blk["level"])
            htxt = str(blk["text"]).strip()
            if skip_first_h1 and lvl == 1 and not seen_top_title and (htxt == title or len(blocks) > 3):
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
                apply_run_fonts=False,
            )
            added_elements.append(hp._p)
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
            _apply_docx_paragraph_rtl(bp, is_rtl=b_rtl, font_name=font_name, space_after=3.5, apply_run_fonts=False)
            added_elements.append(bp._p)
            continue

        if btype == "blockquote":
            qtxt = str(blk["text"]).strip()
            q_rtl = rtl_doc or _has_arabic(qtxt)
            qp = doc.add_paragraph()
            _add_formatted_runs(qp, qtxt, font_name=font_name, font_size=max(10.0, font_size - 0.5), color_rgb=teal, is_rtl=q_rtl)
            _apply_docx_paragraph_rtl(qp, is_rtl=q_rtl, font_name=font_name, space_before=4.0, space_after=6.0, apply_run_fonts=False)
            pPr = qp._p.get_or_add_pPr()
            shd = OxmlElement("w:shd")
            shd.set(qn_fill, "F0F9FF")
            pPr.append(shd)
            added_elements.append(qp._p)
            continue

        if btype == "code":
            cp = doc.add_paragraph()
            run = cp.add_run(str(blk["text"]))
            _set_docx_run_fonts(run, "Consolas", 9.5)
            run.font.color.rgb = code_ink
            pPr = cp._p.get_or_add_pPr()
            shd = OxmlElement("w:shd")
            shd.set(qn_fill, "F1F5F9")
            pPr.append(shd)
            added_elements.append(cp._p)
            continue

        if btype == "table":
            rows = blk["rows"]
            if not rows:
                continue
            cols = max(len(r) for r in rows)
            tbl = doc.add_table(rows=len(rows), cols=cols)
            try:
                tbl.style = "Table Grid"
            except Exception:
                pass
            if rtl_doc:
                tblPr = tbl._tbl.tblPr
                if tblPr.find(qn_bidi_vis) is None:
                    tblPr.append(OxmlElement("w:bidiVisual"))
            for r_i, row in enumerate(rows):
                tbl_row = tbl.rows[r_i]
                if r_i == 0:
                    trPr = tbl_row._tr.get_or_add_trPr()
                    trPr.append(OxmlElement("w:tblHeader"))
                row_cells = tbl_row.cells
                for c_i in range(cols):
                    val = str(row[c_i]) if c_i < len(row) else ""
                    cell = row_cells[c_i]
                    cell.text = ""
                    cp = cell.paragraphs[0]
                    c_rtl = rtl_doc or _has_arabic(val)
                    _add_formatted_runs(
                        cp,
                        val,
                        font_name=font_name,
                        font_size=max(9.5, font_size - 1.0),
                        color_rgb=white if r_i == 0 else slate,
                        base_bold=(r_i == 0),
                        is_rtl=c_rtl,
                    )
                    _apply_docx_paragraph_rtl(
                        cp, is_rtl=c_rtl, font_name=font_name, space_after=2.0, line_spacing=1.15, apply_run_fonts=False
                    )
                    tcPr = cell._tc.get_or_add_tcPr()
                    if r_i == 0:
                        shd = OxmlElement("w:shd")
                        shd.set(qn_fill, "1E3A8A")
                        tcPr.append(shd)
                    elif r_i % 2 == 0:
                        shd = OxmlElement("w:shd")
                        shd.set(qn_fill, "F8FAFC")
                        tcPr.append(shd)
            added_elements.append(tbl._tbl)
            sp = doc.add_paragraph()
            sp.paragraph_format.space_after = Pt(4)
            added_elements.append(sp._p)
            continue

        txt = str(blk["text"]).strip()
        if txt:
            p_rtl = rtl_doc or _has_arabic(txt)
            p = doc.add_paragraph()
            _add_formatted_runs(p, txt, font_name=font_name, font_size=font_size, color_rgb=slate, is_rtl=p_rtl)
            _apply_docx_paragraph_rtl(p, is_rtl=p_rtl, font_name=font_name, space_after=5.5, apply_run_fonts=False)
            added_elements.append(p._p)

    return added_elements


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

    normal_style = doc.styles["Normal"]
    normal_style.font.name = font_name
    normal_style.font.size = Pt(font_size)

    navy = RGBColor(15, 42, 110)
    teal = RGBColor(14, 116, 144)
    slate = RGBColor(51, 65, 85)

    word_stats = estimate_document_pages(content, font_size=font_size)
    heading_blocks = [b for b in blocks if b["type"] == "heading"]
    is_full_report = (
        bool(meta["include_cover"])
        if "include_cover" in meta
        else (word_stats["word_count"] >= 350 or len(heading_blocks) >= 3)
    )

    if is_full_report:
        spacer = doc.add_paragraph()
        spacer.paragraph_format.space_before = Pt(48)
        badge_p = doc.add_paragraph()
        badge_r = badge_p.add_run(
            "دراسة بحثية موثقة · Soony Research Engine" if rtl_doc else "Verified Research Monograph · Soony Research Engine"
        )
        _set_docx_run_fonts(badge_r, font_name, 11.5, bold=True)
        badge_r.font.color.rgb = teal
        _apply_docx_paragraph_rtl(badge_p, is_rtl=rtl_doc, font_name=font_name, space_after=10, apply_run_fonts=False)

        h0 = doc.add_heading("", level=0)
        hr0 = h0.add_run(title)
        _set_docx_run_fonts(hr0, font_name, 24.0, bold=True)
        hr0.font.color.rgb = navy
        _apply_docx_paragraph_rtl(h0, is_rtl=rtl_doc, font_name=font_name, space_after=14, apply_run_fonts=False)

        subtitle = str(meta.get("subtitle") or "").strip()
        if subtitle:
            sub_p = doc.add_paragraph()
            sr = sub_p.add_run(subtitle)
            _set_docx_run_fonts(sr, font_name, 13.0)
            sr.font.color.rgb = slate
            _apply_docx_paragraph_rtl(sub_p, is_rtl=rtl_doc, font_name=font_name, space_after=18, apply_run_fonts=False)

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
            row_cells = mtbl.rows[r_i].cells
            for c_i, val in enumerate((k_lbl, v_lbl)):
                cell = row_cells[c_i]
                cell.text = ""
                cp = cell.paragraphs[0]
                run = cp.add_run(val)
                _set_docx_run_fonts(run, font_name, 10.5, bold=(c_i == 0))
                run.font.color.rgb = navy if c_i == 0 else slate
                _apply_docx_paragraph_rtl(cp, is_rtl=rtl_doc, font_name=font_name, space_after=3, apply_run_fonts=False)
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
        _apply_docx_paragraph_rtl(h0, is_rtl=rtl_doc, font_name=font_name, space_after=8, apply_run_fonts=False)

    _render_blocks_to_docx(
        doc,
        blocks,
        title=title,
        rtl_doc=rtl_doc,
        font_name=font_name,
        font_size=font_size,
        is_full_report=is_full_report,
        skip_first_h1=True,
    )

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
    width_cache: dict[tuple[str, str, float, str], float] | None = None,
) -> list[str]:
    """Wraps logical text to max_width BEFORE BiDi reversal so multi-line Arabic reads top-to-bottom."""
    clean = _sanitize_pdf_text(text).strip()
    if not clean:
        return []
    words = clean.split()
    lines: list[str] = []
    cur: list[str] = []
    cur_w = 0.0
    cache = width_cache if width_cache is not None else {}
    font_key = (
        str(getattr(pdf, "font_family", "")),
        str(getattr(pdf, "font_style", "")),
        round(float(getattr(pdf, "font_size_pt", 12.0)), 2),
    )

    def _measure(s: str) -> float:
        ck = (font_key[0], font_key[1], font_key[2], s)
        cached = cache.get(ck)
        if cached is not None:
            return cached
        probe = s
        if _has_arabic(s):
            try:
                probe = arabic_reshaper_mod.reshape(s)
            except Exception:
                probe = s
        w_val = float(pdf.get_string_width(probe))
        if len(cache) < 25000:
            cache[ck] = w_val
        return w_val

    space_w = _measure(" ")

    for w in words:
        w_w = _measure(w)
        if not cur:
            if w_w <= max_width:
                cur.append(w)
                cur_w = w_w
                continue
        elif cur_w + space_w + w_w <= max_width:
            cur.append(w)
            cur_w += space_w + w_w
            continue

        if cur:
            lines.append(" ".join(cur))
            cur = []
            cur_w = 0.0

        # Handle single ultra-long token (like a URL) gracefully
        if w_w > max_width:
            chunk = ""
            for ch in w:
                if chunk and _measure(chunk + ch) > max_width:
                    lines.append(chunk)
                    chunk = ch
                else:
                    chunk += ch
            if chunk:
                cur = [chunk]
                cur_w = _measure(chunk)
        else:
            cur = [w]
            cur_w = w_w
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
    is_full_report = (
        bool(meta["include_cover"])
        if "include_cover" in meta
        else (word_stats["word_count"] >= 350 or len(heading_blocks) >= 3)
    )

    suppress_hf = bool(meta.get("suppress_header_footer", False))
    reg_font, bold_font = _find_pdf_font_pair()
    font_family = "SoonyArabic" if reg_font else "Helvetica"
    pre_hdr_vis = _shape_visual_line((title or "")[:70], is_rtl=rtl_doc, arabic_reshaper_mod=arabic_reshaper, get_display_fn=get_display)
    width_cache: dict[tuple[str, str, float, str], float] = {}

    class _SoonyPDF(FPDF):
        def header(self) -> None:
            if suppress_hf or self.page_no() <= (1 if is_full_report else 0) or not pre_hdr_vis:
                return
            self.set_font(font_family, "", 8.5)
            self.set_text_color(130, 145, 165)
            self.set_xy(self.l_margin, 8)
            self.cell(self.epw, 5, pre_hdr_vis, align="R" if rtl_doc else "L")
            self.set_draw_color(220, 228, 238)
            self.line(self.l_margin, 14.5, self.w - self.r_margin, 14.5)
            self.set_y(18)

        def footer(self) -> None:
            if suppress_hf or (is_full_report and self.page_no() == 1):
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
            pdf,
            logical_text,
            avail_w,
            is_rtl=rtl_flag,
            arabic_reshaper_mod=arabic_reshaper,
            width_cache=width_cache,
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
        if (title or "").strip():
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
                        width_cache=width_cache,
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
                timeout=120,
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
        decoded = raw_bytes.decode("utf-8", errors="replace")
        return decoded[:max_chars] if max_chars > 0 else decoded

    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw_bytes))
        pages: list[str] = []
        total = 0
        for p in reader.pages:
            txt = p.extract_text() or ""
            if _ARABIC_PRES_RE.search(txt):
                txt = unicodedata.normalize("NFKC", txt)
            pages.append(txt)
            total += len(txt)
            if max_chars > 0 and total >= max_chars:
                break
        joined = "\n\n".join(pages)
        return joined[:max_chars] if max_chars > 0 else joined

    if ext == ".docx":
        import docx

        doc = docx.Document(io.BytesIO(raw_bytes))
        parts = [p.text for p in doc.paragraphs if p.text.strip()]
        for tbl in doc.tables:
            for row in tbl.rows:
                row_txt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
                if row_txt:
                    parts.append(row_txt)
        joined = "\n".join(parts)
        return joined[:max_chars] if max_chars > 0 else joined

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
        joined = "\n".join(lines)
        return joined[:max_chars] if max_chars > 0 else joined

    return ""


def _extract_chapter_numbers_from_text(text: str, *, is_pdf: bool = False) -> list[int]:
    norm = (text or "").translate(_AR_INDIC_TRANS)
    nums: list[int] = []
    seen: set[int] = set()
    for m in _CHAPTER_HEADING_NUM_RE.finditer(norm):
        val = int(m.group(1))
        if 0 < val <= 1000 and val not in seen:
            seen.add(val)
            nums.append(val)
    if is_pdf:
        for m in _PDF_RTL_CHAPTER_NUM_RE.finditer(norm):
            val = int(m.group(1))
            if 0 < val <= 1000 and val not in seen:
                seen.add(val)
                nums.append(val)
    return sorted(nums)


def _extract_headings_from_markdown_lines(text: str) -> tuple[str, list[str], list[dict[str, Any]]]:
    title = ""
    headings: list[str] = []
    heading_items: list[dict[str, Any]] = []
    for raw in (text or "").splitlines():
        s = raw.strip()
        if not s:
            continue
        hm = re.match(r"^(#{1,4})\s+(.+)$", s)
        if hm:
            lvl = len(hm.group(1))
            htxt = _strip_inline_md(hm.group(2).strip())
            if not htxt:
                continue
            if lvl == 1 and not title:
                title = htxt
            headings.append(htxt)
            ch_nums = _extract_chapter_numbers_from_text(htxt)
            heading_items.append(
                {"level": lvl, "text": htxt, "chapter_num": ch_nums[0] if ch_nums else None}
            )
    return title, headings, heading_items


def read_document_full_text(path: str | Path, max_chars: int = 250000) -> dict[str, Any]:
    """
    Reads full text, headings, title, chapter numbers, and page estimate from .md, .docx, .pdf, or .txt
    without arbitrary 120-page or 18k-character truncation. Pass max_chars <= 0 for completely unlimited text.
    """
    p = Path(path)
    ext = p.suffix.lower()
    if not p.exists() or not p.is_file():
        return {
            "ok": False,
            "path": str(p),
            "name": p.name,
            "stem": p.stem,
            "ext": ext,
            "error": f"Document not found: {p}",
            "title": "",
            "text": "",
            "markdown": "",
            "headings": [],
            "heading_items": [],
            "chapter_numbers": [],
            "last_chapter_num": 0,
            "word_count": 0,
            "total_chars": 0,
            "truncated": False,
            "estimated_pages": 0,
            "actual_pages": 0,
        }

    raw_full = ""
    markdown_full = ""
    doc_title = ""
    headings: list[str] = []
    heading_items: list[dict[str, Any]] = []
    actual_pages = 0

    try:
        if ext in {".md", ".markdown", ".txt", ".csv", ".json", ".log"}:
            raw_full = p.read_text(encoding="utf-8", errors="replace")
            markdown_full = raw_full
            doc_title, headings, heading_items = _extract_headings_from_markdown_lines(raw_full)
            if not headings and ext == ".txt":
                for ln in raw_full.splitlines():
                    ls = ln.strip()
                    if re.match(r"^(?:الفصل|الباب|المبحث|Chapter|Section|Part)\s+\d+", ls, re.I):
                        headings.append(ls)
                        ch_n = _extract_chapter_numbers_from_text(ls)
                        heading_items.append({"level": 2, "text": ls, "chapter_num": ch_n[0] if ch_n else None})
            if not doc_title:
                for ln in raw_full.splitlines():
                    ls = ln.strip().lstrip("# ").strip()
                    if ls and not ls.startswith(("<!--", "---", "|")):
                        doc_title = ls[:140]
                        break

        elif ext == ".docx":
            import docx
            from docx.table import Table
            from docx.text.paragraph import Paragraph

            doc = docx.Document(str(p))
            doc_title = str(getattr(doc.core_properties, "title", "") or "").strip()
            text_parts: list[str] = []
            md_parts: list[str] = []

            for child in doc.element.body.iterchildren():
                tag = child.tag.rsplit("}", 1)[-1]
                if tag == "p":
                    para = Paragraph(child, doc)
                    ptxt = (para.text or "").strip()
                    if not ptxt:
                        continue
                    style_name = str(getattr(para.style, "name", "") or "").strip().lower()
                    text_parts.append(ptxt)
                    lvl = 0
                    if style_name == "title":
                        lvl = 1
                        if not doc_title:
                            doc_title = ptxt
                    elif style_name.startswith("heading"):
                        hm = re.search(r"(\d+)", style_name)
                        lvl = min(4, max(1, int(hm.group(1)) if hm else 2))
                    elif re.match(r"^(?:الفصل|الباب|Chapter)\s+\d+\b", ptxt, re.I) or _CONCLUSION_TEXT_RE.match(ptxt):
                        lvl = 2
                    elif re.match(r"^\d+\.\d+\s+", ptxt):
                        lvl = 3

                    if lvl > 0:
                        if lvl > 1 or ptxt != doc_title:
                            headings.append(ptxt)
                            ch_n = _extract_chapter_numbers_from_text(ptxt)
                            heading_items.append(
                                {"level": lvl, "text": ptxt, "chapter_num": ch_n[0] if ch_n else None}
                            )
                        md_parts.append(f"{'#' * lvl} {ptxt}")
                    else:
                        md_parts.append(ptxt)
                elif tag == "tbl":
                    tbl = Table(child, doc)
                    rows_md: list[str] = []
                    for r_i, row in enumerate(tbl.rows):
                        cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                        if any(cells):
                            text_parts.append(" | ".join(cells))
                            rows_md.append("| " + " | ".join(cells) + " |")
                            if r_i == 0:
                                rows_md.append("| " + " | ".join("---" for _ in cells) + " |")
                    if rows_md:
                        md_parts.append("\n".join(rows_md))

            raw_full = "\n\n".join(text_parts)
            markdown_full = "\n\n".join(md_parts)
            actual_pages = count_docx_estimated_pages(p)

        elif ext == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(str(p))
            actual_pages = len(reader.pages)
            page_texts: list[str] = []
            for pg in reader.pages:
                pt = pg.extract_text() or ""
                if _ARABIC_PRES_RE.search(pt):
                    pt = unicodedata.normalize("NFKC", pt)
                page_texts.append(pt)
            raw_full = "\n\n".join(page_texts)
            markdown_full = raw_full
            for ln in raw_full.splitlines():
                ls = ln.strip()
                if not ls:
                    continue
                if (
                    re.match(r"^(?:#{1,4}\s+|(?:الفصل|الباب|المبحث|Chapter|Section|Part)\s+\d+|\d+\.\d+\s+)", ls, re.I)
                    or _PDF_RTL_CHAPTER_NUM_RE.search(ls.translate(_AR_INDIC_TRANS))
                    or _CONCLUSION_TEXT_RE.match(ls)
                ):
                    if ls not in headings:
                        headings.append(ls)
                        ch_n = _extract_chapter_numbers_from_text(ls, is_pdf=True)
                        heading_items.append({"level": 2, "text": ls, "chapter_num": ch_n[0] if ch_n else None})
            if not doc_title:
                for ln in raw_full.splitlines():
                    ls = ln.strip()
                    if ls and len(ls) >= 3:
                        doc_title = ls[:140]
                        break

        else:
            raw_full = p.read_text(encoding="utf-8", errors="replace")
            markdown_full = raw_full
    except Exception as exc:
        return {
            "ok": False,
            "path": str(p),
            "name": p.name,
            "stem": p.stem,
            "ext": ext,
            "error": str(exc),
            "title": doc_title,
            "text": "",
            "markdown": "",
            "headings": [],
            "heading_items": [],
            "chapter_numbers": [],
            "last_chapter_num": 0,
            "word_count": 0,
            "total_chars": 0,
            "truncated": False,
            "estimated_pages": 0,
            "actual_pages": actual_pages,
        }

    if not doc_title:
        doc_title = p.stem

    chapter_numbers = _extract_chapter_numbers_from_text(
        "\n".join(headings) if headings else raw_full,
        is_pdf=(ext == ".pdf"),
    )
    stats = estimate_document_pages(markdown_full or raw_full)
    est_pages = actual_pages if actual_pages > 0 else stats["estimated_pages"]
    truncated = bool(max_chars > 0 and len(raw_full) > max_chars)

    return {
        "ok": True,
        "path": str(p),
        "name": p.name,
        "stem": p.stem,
        "ext": ext,
        "title": doc_title,
        "text": raw_full[:max_chars] if max_chars > 0 else raw_full,
        "markdown": markdown_full[:max_chars] if max_chars > 0 else markdown_full,
        "headings": headings,
        "heading_items": heading_items,
        "chapter_numbers": chapter_numbers,
        "last_chapter_num": max(chapter_numbers) if chapter_numbers else 0,
        "word_count": stats["word_count"],
        "total_chars": len(raw_full),
        "truncated": truncated,
        "estimated_pages": est_pages,
        "actual_pages": actual_pages or est_pages,
    }


def _format_extension_markdown(new_title: str, new_markdown: str) -> str:
    body = (new_markdown or "").strip()
    nt = (new_title or "").strip()
    if nt:
        first_line = body.splitlines()[0].strip() if body else ""
        if not body:
            return f"## {nt}"
        if not first_line.startswith("#") and nt.lower() not in first_line.lower():
            return f"## {nt}\n\n{body}"
    return body


def _insert_markdown_before_conclusion(
    existing_md: str,
    addition_md: str,
    *,
    insert_before_conclusion: bool = True,
    update_toc: bool = True,
) -> tuple[str, bool]:
    """Inserts addition_md before Conclusion/References (if found) and updates TOC entries cleanly."""
    base = (existing_md or "").rstrip()
    add_clean = (addition_md or "").strip()
    if not add_clean:
        return base + ("\n" if base else ""), False

    if update_toc:
        toc_entries: list[str] = []
        for ln in add_clean.splitlines():
            ls = ln.strip()
            m2 = re.match(r"^##\s+(.+)$", ls)
            if m2:
                toc_entries.append(f"- **{m2.group(1).strip()}**")
                continue
            m3 = re.match(r"^###\s+(.+)$", ls)
            if m3:
                toc_entries.append(f"  - {m3.group(1).strip()}")
        if toc_entries:
            toc_block = "\n".join(toc_entries)
            for toc_end in ("- الخاتمة والتوصيات", "- Conclusion and Recommendations"):
                if toc_end in base:
                    base = base.replace(toc_end, f"{toc_block}\n{toc_end}", 1)
                    break

    if insert_before_conclusion:
        m = _CONCLUSION_MARKER_RE.search(base)
        if m:
            before = base[: m.start()].rstrip()
            after = base[m.start() :].lstrip("\n")
            merged = f"{before}\n\n{add_clean}\n\n{after}\n"
            return merged, True

    merged = f"{base}\n\n{add_clean}\n" if base else f"{add_clean}\n"
    return merged, False


def append_or_extend_document(
    target_path: str | Path,
    new_title: str,
    new_markdown: str,
    *,
    insert_before_conclusion: bool = True,
    font_size: float = 12.0,
) -> dict[str, Any]:
    """
    Seamlessly appends or inserts new chapters/sections into an existing .md, .docx, .pdf, or .txt document,
    inserting before Conclusion/References when present and preserving existing content.
    """
    p = Path(target_path)
    ext = p.suffix.lower()
    if not p.exists() or not p.is_file():
        return {"ok": False, "path": str(p), "ext": ext, "error": f"Target file not found: {p}"}

    addition_md = _format_extension_markdown(new_title, new_markdown)
    if not addition_md:
        return {"ok": False, "path": str(p), "ext": ext, "error": "Empty extension content"}

    if ext in {".md", ".markdown", ".txt"}:
        existing = p.read_text(encoding="utf-8", errors="replace")
        merged, inserted_before = _insert_markdown_before_conclusion(
            existing,
            addition_md,
            insert_before_conclusion=insert_before_conclusion,
            update_toc=(ext != ".txt"),
        )
        p.write_text(merged, encoding="utf-8")
        stats = estimate_document_pages(merged, font_size=font_size)
        return {
            "ok": True,
            "path": str(p),
            "ext": ext,
            "inserted_before_conclusion": inserted_before,
            "word_count": stats["word_count"],
            "estimated_pages": stats["estimated_pages"],
        }

    if ext == ".docx":
        import docx
        from docx.oxml.ns import qn

        doc = docx.Document(str(p))
        rtl_doc = _is_predominantly_arabic(f"{new_title}\n{addition_md}") or any(
            _has_arabic(para.text) for para in doc.paragraphs[:25]
        )
        blocks = parse_markdown_blocks(addition_md)

        anchor_p = None
        if insert_before_conclusion:
            for idx, para in enumerate(doc.paragraphs):
                pt = (para.text or "").strip()
                if not pt or pt.startswith(("-", "*", "•")):
                    continue
                style_name = str(getattr(para.style, "name", "") or "").lower()
                is_heading_like = style_name.startswith("heading") or len(pt.split()) <= 8
                if is_heading_like and _CONCLUSION_TEXT_RE.match(pt):
                    anchor_p = para
                    if idx > 0:
                        prev_p = doc.paragraphs[idx - 1]
                        if not (prev_p.text or "").strip() and any(
                            br.get(qn("w:type")) == "page" for br in prev_p._p.iter(qn("w:br"))
                        ):
                            anchor_p = prev_p
                    break

        if anchor_p is not None and blocks and blocks[0]["type"] != "page_break" and len(doc.paragraphs) >= 12:
            blocks = [{"type": "page_break"}] + blocks

        added_elements = _render_blocks_to_docx(
            doc,
            blocks,
            title=new_title,
            rtl_doc=rtl_doc,
            font_name="Arial",
            font_size=font_size,
            is_full_report=False,
            skip_first_h1=False,
        )
        inserted_before = False
        if anchor_p is not None and added_elements:
            anchor_el = anchor_p._p
            for el in added_elements:
                anchor_el.addprevious(el)
            inserted_before = True

        doc.save(str(p))
        est_pages = count_docx_estimated_pages(p, font_size=font_size)
        info = read_document_full_text(p, max_chars=0)
        return {
            "ok": True,
            "path": str(p),
            "ext": ext,
            "inserted_before_conclusion": inserted_before,
            "word_count": info.get("word_count", 0),
            "estimated_pages": est_pages,
        }

    if ext == ".pdf":
        from pypdf import PdfReader, PdfWriter

        reader = PdfReader(str(p))
        total_orig = len(reader.pages)
        insert_idx: int | None = None
        if insert_before_conclusion and total_orig > 0:
            start_scan = 2 if total_orig > 4 else (1 if total_orig > 1 else 0)
            for idx in range(start_scan, total_orig):
                txt = reader.pages[idx].extract_text() or ""
                if _ARABIC_PRES_RE.search(txt):
                    txt = unicodedata.normalize("NFKC", txt)
                for ln in txt.splitlines():
                    if _CONCLUSION_TEXT_RE.match(ln.strip()):
                        insert_idx = idx
                        break
                if insert_idx is not None:
                    break

        with tempfile.TemporaryDirectory() as td:
            ext_pdf_path = Path(td) / "extension.pdf"
            _write_styled_pdf_fpdf(
                "",
                addition_md,
                ext_pdf_path,
                metadata={"include_cover": False, "suppress_header_footer": True},
                font_size=font_size,
            )
            ext_reader = PdfReader(str(ext_pdf_path))
            writer = PdfWriter()
            if insert_idx is not None:
                for i in range(insert_idx):
                    writer.add_page(reader.pages[i])
                for pg in ext_reader.pages:
                    writer.add_page(pg)
                for i in range(insert_idx, total_orig):
                    writer.add_page(reader.pages[i])
            else:
                for pg in reader.pages:
                    writer.add_page(pg)
                for pg in ext_reader.pages:
                    writer.add_page(pg)

            tmp_out = Path(td) / "merged.pdf"
            with tmp_out.open("wb") as fh:
                writer.write(fh)
            shutil.move(str(tmp_out), str(p))

        final_pages = count_pdf_pages(p)
        return {
            "ok": True,
            "path": str(p),
            "ext": ext,
            "inserted_before_conclusion": insert_idx is not None,
            "pdf_pages": final_pages,
            "estimated_pages": final_pages,
        }

    return {"ok": False, "path": str(p), "ext": ext, "error": f"Unsupported format for append: {ext}"}
