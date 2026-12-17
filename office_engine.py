"""Universal Office, Financial Spreadsheet, Unicode PDF, Slide Deck & Data Analysis Engine."""

from __future__ import annotations

import csv
from datetime import datetime
import html as html_mod
import json
import os
from pathlib import Path
import statistics
from typing import Any

import ide_engine

MAX_OFFICE_SECTIONS = 80
MAX_SLIDES = 40
MAX_XLSX_ROWS = 10000
MAX_ANALYZE_ROWS = 5000


def _ensure_ext(rel_path: str, ext: str) -> str:
    clean = str(rel_path or "").strip().replace("\\", "/") or f"document{ext}"
    if not clean.lower().endswith(ext.lower()):
        clean = f"{clean}{ext}"
    return clean


def _jail_office_target(ws_id: str, rel_path: str, ext: str) -> tuple[Path, Path, str]:
    root = ide_engine._ws_root(ws_id)
    target, norm_rel = ide_engine._jail_path(root, _ensure_ext(rel_path, ext))
    if target.is_dir():
        raise ValueError(f"'{norm_rel}' là một thư mục, không thể ghi tệp.")
    target.parent.mkdir(parents=True, exist_ok=True)
    return root, target, norm_rel


def _normalize_sections(sections: Any) -> list[dict]:
    if not isinstance(sections, list):
        return []
    out: list[dict] = []
    for item in sections[:MAX_OFFICE_SECTIONS]:
        if isinstance(item, str):
            txt = item.strip()
            if txt:
                out.append({"heading": "", "paragraphs": [txt], "bullets": [], "table": None, "callout": ""})
        elif isinstance(item, dict):
            paras = item.get("paragraphs")
            if isinstance(paras, str):
                paras = [p.strip() for p in paras.split("\n\n") if p.strip()]
            elif not isinstance(paras, list):
                body = str(item.get("body") or item.get("text") or item.get("content") or "").strip()
                paras = [p.strip() for p in body.split("\n\n") if p.strip()] if body else []
            else:
                paras = [str(p).strip() for p in paras if str(p).strip()]
            raw_bul = item.get("bullets") or item.get("items") or []
            bullets = [str(b).strip() for b in raw_bul if str(b).strip()] if isinstance(raw_bul, list) else []
            tbl = item.get("table") if isinstance(item.get("table"), dict) else None
            out.append({
                "heading": str(item.get("heading") or item.get("title") or "").strip(),
                "paragraphs": paras,
                "bullets": bullets,
                "table": tbl,
                "callout": str(item.get("callout") or item.get("note") or "").strip(),
            })
    return out


def _find_unicode_font_pair() -> tuple[str | None, str | None]:
    candidates = [
        (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ),
        (
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ),
        (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\arialbd.ttf"),
        (r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\segoeuib.ttf"),
    ]
    for reg, bold in candidates:
        if Path(reg).is_file():
            return reg, (bold if Path(bold).is_file() else reg)
    return None, None


def create_docx(
    ws_id: str,
    path: str,
    title: str,
    subtitle: str = "",
    author: str = "Lưu Vân AI",
    sections: list[dict] | None = None,
) -> dict:
    """Generate a professionally styled Vietnamese Word (.docx) document inside the workspace."""
    try:
        from docx import Document  # type: ignore[import-not-found]
        from docx.shared import Pt, RGBColor  # type: ignore[import-not-found]
    except ImportError as exc:
        return {"ok": False, "error": f"Thiếu thư viện python-docx: {exc}"}

    _, target, norm_rel = _jail_office_target(ws_id, path, ".docx")
    doc = Document()

    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)

    h0 = doc.add_heading(str(title or "Báo cáo"), level=0)
    if h0.runs:
        h0.runs[0].font.color.rgb = RGBColor(15, 23, 42)
    if str(subtitle or "").strip():
        p_sub = doc.add_paragraph(str(subtitle).strip())
        if p_sub.runs:
            p_sub.runs[0].italic = True
            p_sub.runs[0].font.color.rgb = RGBColor(71, 85, 105)
    meta_line = f"{str(author or 'Lưu Vân AI').strip()} · {datetime.now().strftime('%d/%m/%Y %H:%M')}"
    p_meta = doc.add_paragraph(meta_line)
    if p_meta.runs:
        p_meta.runs[0].font.size = Pt(9.5)
        p_meta.runs[0].font.color.rgb = RGBColor(100, 116, 139)

    for sec in _normalize_sections(sections):
        if sec["heading"]:
            doc.add_heading(sec["heading"], level=1)
        for p_txt in sec["paragraphs"]:
            doc.add_paragraph(p_txt)
        for b_txt in sec["bullets"]:
            doc.add_paragraph(b_txt, style="List Bullet")
        if sec["callout"]:
            p_call = doc.add_paragraph(f"Lưu ý: {sec['callout']}")
            if p_call.runs:
                p_call.runs[0].bold = True
        tbl = sec["table"]
        if tbl:
            headers = [str(h) for h in (tbl.get("headers") or [])]
            rows = tbl.get("rows") or []
            ncols = max(len(headers), max((len(r) for r in rows if isinstance(r, (list, tuple))), default=0))
            if ncols > 0:
                table = doc.add_table(rows=(1 if headers else 0) + len(rows), cols=ncols)
                table.style = "Table Grid"
                row_off = 0
                if headers:
                    for c_i in range(ncols):
                        cell = table.cell(0, c_i)
                        cell.text = headers[c_i] if c_i < len(headers) else ""
                        for p in cell.paragraphs:
                            for r in p.runs:
                                r.bold = True
                    row_off = 1
                for r_i, r_vals in enumerate(rows):
                    vals = list(r_vals) if isinstance(r_vals, (list, tuple)) else [r_vals]
                    for c_i in range(ncols):
                        table.cell(row_off + r_i, c_i).text = str(vals[c_i]) if c_i < len(vals) else ""

    tmp = target.with_name(f".__docx_{os.getpid()}_{target.name}")
    doc.save(str(tmp))
    os.replace(tmp, target)
    size = target.stat().st_size
    return {
        "ok": True,
        "path": norm_rel,
        "size": size,
        "sections_count": len(_normalize_sections(sections)),
    }


def _coerce_excel_cell(val: Any) -> Any:
    if val is None or isinstance(val, (bool, int, float)):
        return val
    s = str(val)
    if s.startswith("="):
        return s
    return s


def create_xlsx(ws_id: str, path: str, sheets: list[dict] | None = None) -> dict:
    """Create a multi-sheet styled Excel (.xlsx) workbook supporting live Excel formulas (=SUM, =AVERAGE...)."""
    try:
        from openpyxl import Workbook  # type: ignore[import-not-found]
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side  # type: ignore[import-not-found]
        from openpyxl.utils import get_column_letter  # type: ignore[import-not-found]
    except ImportError as exc:
        return {"ok": False, "error": f"Thiếu thư viện openpyxl: {exc}"}

    _, target, norm_rel = _jail_office_target(ws_id, path, ".xlsx")
    wb = Workbook()
    default_ws = wb.active
    sheet_specs = sheets if isinstance(sheets, list) and sheets else [{"name": "DuLieu", "headers": ["Mục", "Giá trị"], "rows": []}]

    head_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    head_font = Font(name="Calibri", size=11, bold=True, color="F8FAFC")
    body_font = Font(name="Calibri", size=11, color="0F172A")
    thin_side = Side(style="thin", color="CBD5E1")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    created_names: list[str] = []
    total_rows = 0
    for idx, spec in enumerate(sheet_specs[:20]):
        if not isinstance(spec, dict):
            continue
        raw_name = str(spec.get("name") or f"Sheet{idx + 1}").strip()
        safe_name = "".join(c for c in raw_name if c not in "[]:*?/\\")[:31].strip() or f"Sheet{idx + 1}"
        ws = default_ws if idx == 0 else wb.create_sheet(title=safe_name)
        if idx == 0:
            ws.title = safe_name
        created_names.append(ws.title)

        headers = [str(h) for h in (spec.get("headers") or [])]
        rows = spec.get("rows") if isinstance(spec.get("rows"), list) else []
        col_widths: dict[int, int] = {}

        start_row = 1
        if headers:
            for c_i, h in enumerate(headers, 1):
                cell = ws.cell(row=1, column=c_i, value=h)
                cell.fill = head_fill
                cell.font = head_font
                cell.border = border
                cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
                col_widths[c_i] = max(col_widths.get(c_i, 10), min(42, len(h) + 4))
            ws.freeze_panes = str(spec.get("freeze_panes") or "A2")
            start_row = 2

        for r_off, row_vals in enumerate(rows[:MAX_XLSX_ROWS]):
            vals = list(row_vals) if isinstance(row_vals, (list, tuple)) else [row_vals]
            r_num = start_row + r_off
            total_rows += 1
            for c_i, raw_v in enumerate(vals, 1):
                coerced = _coerce_excel_cell(raw_v)
                cell = ws.cell(row=r_num, column=c_i, value=coerced)
                cell.font = body_font
                cell.border = border
                if isinstance(coerced, (int, float)) and not isinstance(coerced, bool):
                    cell.number_format = "#,##0.##"
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                else:
                    cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
                col_widths[c_i] = max(col_widths.get(c_i, 10), min(46, len(str(coerced or "")) + 4))

        for c_i, w in col_widths.items():
            ws.column_dimensions[get_column_letter(c_i)].width = max(10, w)

    tmp = target.with_name(f".__xlsx_{os.getpid()}_{target.name}")
    wb.save(str(tmp))
    os.replace(tmp, target)
    return {
        "ok": True,
        "path": norm_rel,
        "size": target.stat().st_size,
        "sheets": created_names,
        "total_rows": total_rows,
    }


def _sections_to_html(title: str, subtitle: str, sections: list[dict]) -> str:
    parts = [
        "<!DOCTYPE html><html lang='vi'><head><meta charset='utf-8'>",
        "<style>"
        "@page { size: A4; margin: 18mm; }"
        "body { font-family: 'Segoe UI', Arial, 'DejaVu Sans', sans-serif; color: #0f172a; line-height: 1.55; font-size: 11pt; }"
        "h1 { font-size: 20pt; margin: 0 0 4px; color: #0f172a; }"
        ".sub { color: #475569; margin: 0 0 18px; border-bottom: 1px solid #cbd5e1; padding-bottom: 10px; }"
        "h2 { font-size: 14pt; margin: 18px 0 6px; color: #1e293b; }"
        "p { margin: 0 0 8px; } ul { margin: 0 0 10px; padding-left: 20px; }"
        "table { width: 100%; border-collapse: collapse; margin: 10px 0; font-size: 10pt; }"
        "th { background: #0f172a; color: #f8fafc; text-align: left; padding: 6px 8px; border: 1px solid #cbd5e1; }"
        "td { padding: 6px 8px; border: 1px solid #cbd5e1; }"
        ".callout { border-left: 3px solid #2563eb; background: #eff6ff; padding: 8px 12px; margin: 10px 0; }"
        "</style></head><body>",
        f"<h1>{html_mod.escape(title)}</h1>",
        f"<p class='sub'>{html_mod.escape(subtitle or datetime.now().strftime('%d/%m/%Y'))}</p>",
    ]
    for sec in sections:
        if sec["heading"]:
            parts.append(f"<h2>{html_mod.escape(sec['heading'])}</h2>")
        for p in sec["paragraphs"]:
            parts.append(f"<p>{html_mod.escape(p)}</p>")
        if sec["bullets"]:
            parts.append("<ul>" + "".join(f"<li>{html_mod.escape(b)}</li>" for b in sec["bullets"]) + "</ul>")
        if sec["callout"]:
            parts.append(f"<div class='callout'>{html_mod.escape(sec['callout'])}</div>")
        tbl = sec["table"]
        if tbl:
            headers = [str(h) for h in (tbl.get("headers") or [])]
            rows = tbl.get("rows") or []
            parts.append("<table>")
            if headers:
                parts.append("<thead><tr>" + "".join(f"<th>{html_mod.escape(h)}</th>" for h in headers) + "</tr></thead>")
            parts.append("<tbody>")
            for r in rows:
                vals = list(r) if isinstance(r, (list, tuple)) else [r]
                parts.append("<tr>" + "".join(f"<td>{html_mod.escape(str(v))}</td>" for v in vals) + "</tr>")
            parts.append("</tbody></table>")
    parts.append("</body></html>")
    return "\n".join(parts)


def _render_html_to_pdf_playwright(html_text: str, target: Path) -> str | None:
    """Render HTML to PDF via Playwright Chromium, falling back to system Chrome if needed."""
    try:
        from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]
    except ImportError:
        return None
    tmp = target.with_name(f".__pdf_{os.getpid()}_{target.name}")
    with sync_playwright() as pw:
        last_exc: Exception | None = None
        for launch_kwargs in ({"headless": True}, {"channel": "chrome", "headless": True}):
            browser = None
            try:
                browser = pw.chromium.launch(**launch_kwargs)
                page = browser.new_page()
                page.set_content(str(html_text), wait_until="load")
                page.pdf(path=str(tmp), format="A4", print_background=True)
                browser.close()
                browser = None
                os.replace(tmp, target)
                return "playwright"
            except Exception as exc:
                last_exc = exc
                if browser is not None:
                    try:
                        browser.close()
                    except Exception:
                        pass
        if last_exc is not None:
            return None
    return None


def create_pdf(
    ws_id: str,
    path: str,
    title: str,
    subtitle: str = "",
    sections: list[dict] | None = None,
    html_override: str = "",
) -> dict:
    """Create a Vietnamese-safe PDF document inside the workspace using ReportLab Unicode TTF or Playwright."""
    _, target, norm_rel = _jail_office_target(ws_id, path, ".pdf")
    norm_secs = _normalize_sections(sections)

    if str(html_override or "").strip():
        engine_used = _render_html_to_pdf_playwright(str(html_override), target)
        if engine_used:
            return {"ok": True, "path": norm_rel, "size": target.stat().st_size, "engine": engine_used}

    try:
        from reportlab.lib import colors  # type: ignore[import-not-found]
        from reportlab.lib.pagesizes import A4  # type: ignore[import-not-found]
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet  # type: ignore[import-not-found]
        from reportlab.pdfbase import pdfmetrics  # type: ignore[import-not-found]
        from reportlab.pdfbase.ttfonts import TTFont  # type: ignore[import-not-found]
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle  # type: ignore[import-not-found]
    except ImportError as exc:
        html_doc = _sections_to_html(str(title or "Báo cáo"), str(subtitle or "").strip(), norm_secs)
        engine_used = _render_html_to_pdf_playwright(html_doc, target)
        if engine_used:
            return {"ok": True, "path": norm_rel, "size": target.stat().st_size, "engine": engine_used}
        return {"ok": False, "error": f"Thiếu thư viện reportlab và không thể render PDF qua Playwright: {exc}"}

    reg_ttf, bold_ttf = _find_unicode_font_pair()
    font_reg = "Helvetica"
    font_bold = "Helvetica-Bold"
    if reg_ttf:
        try:
            pdfmetrics.registerFont(TTFont("LV-VN", reg_ttf))
            pdfmetrics.registerFont(TTFont("LV-VN-Bold", bold_ttf or reg_ttf))
            font_reg, font_bold = "LV-VN", "LV-VN-Bold"
        except Exception:
            pass

    styles = getSampleStyleSheet()
    st_title = ParagraphStyle("LVTitle", parent=styles["Title"], fontName=font_bold, fontSize=18, leading=23, textColor=colors.HexColor("#0F172A"), spaceAfter=4)
    st_sub = ParagraphStyle("LVSub", parent=styles["Normal"], fontName=font_reg, fontSize=10.5, leading=14, textColor=colors.HexColor("#475569"), spaceAfter=14)
    st_h1 = ParagraphStyle("LVH1", parent=styles["Heading2"], fontName=font_bold, fontSize=13, leading=17, textColor=colors.HexColor("#0F172A"), spaceBefore=10, spaceAfter=5)
    st_body = ParagraphStyle("LVBody", parent=styles["Normal"], fontName=font_reg, fontSize=10.5, leading=15, textColor=colors.HexColor("#1E293B"), spaceAfter=6)
    st_bul = ParagraphStyle("LVBul", parent=st_body, leftIndent=14, spaceAfter=4)
    st_cell = ParagraphStyle("LVCell", parent=st_body, fontSize=9.5, leading=12.5, spaceAfter=0)
    st_cell_hdr = ParagraphStyle("LVCellHdr", parent=st_cell, fontName=font_bold, textColor=colors.white)

    story: list[Any] = [Paragraph(html_mod.escape(str(title or "Báo cáo")), st_title)]
    sub_line = str(subtitle or "").strip() or f"Lưu Vân AI · {datetime.now().strftime('%d/%m/%Y')}"
    story.append(Paragraph(html_mod.escape(sub_line), st_sub))

    for sec in norm_secs:
        if sec["heading"]:
            story.append(Paragraph(html_mod.escape(sec["heading"]), st_h1))
        for p in sec["paragraphs"]:
            story.append(Paragraph(html_mod.escape(p), st_body))
        for b in sec["bullets"]:
            story.append(Paragraph(f"• {html_mod.escape(b)}", st_bul))
        if sec["callout"]:
            story.append(Paragraph(f"<b>Lưu ý:</b> {html_mod.escape(sec['callout'])}", st_body))
        tbl = sec["table"]
        if tbl:
            headers = [str(h) for h in (tbl.get("headers") or [])]
            rows = tbl.get("rows") or []
            tdata: list[list[Any]] = []
            if headers:
                tdata.append([Paragraph(html_mod.escape(h), st_cell_hdr) for h in headers])
            for r in rows:
                vals = list(r) if isinstance(r, (list, tuple)) else [r]
                tdata.append([Paragraph(html_mod.escape(str(v)), st_cell) for v in vals])
            if tdata:
                ncols = max(len(r) for r in tdata)
                col_w = (A4[0] - 88) / max(1, ncols)
                rl_tbl = Table(tdata, colWidths=[col_w] * ncols, repeatRows=1 if headers else 0)
                ts_cmds = [
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
                if headers:
                    ts_cmds.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")))
                rl_tbl.setStyle(TableStyle(ts_cmds))
                story.append(Spacer(1, 4))
                story.append(rl_tbl)
                story.append(Spacer(1, 8))

    if len(story) <= 2:
        story.append(Paragraph(html_mod.escape(str(title or "")), st_body))

    tmp = target.with_name(f".__pdf_{os.getpid()}_{target.name}")
    pdf_doc = SimpleDocTemplate(str(tmp), pagesize=A4, leftMargin=44, rightMargin=44, topMargin=44, bottomMargin=44)
    pdf_doc.build(story)
    os.replace(tmp, target)
    return {"ok": True, "path": norm_rel, "size": target.stat().st_size, "engine": f"reportlab:{font_reg}"}


def create_slides(
    ws_id: str,
    path: str,
    title: str,
    subtitle: str = "",
    theme: str = "dark",
    slides: list[dict] | None = None,
    also_pptx: bool = False,
) -> dict:
    """Create a 16:9 interactive HTML presentation deck (Canvas-ready) and optional .pptx."""
    raw_path = str(path or "deck.html").strip()
    wants_pptx = raw_path.lower().endswith(".pptx") or bool(also_pptx)
    html_rel_in = raw_path[:-5] + ".html" if raw_path.lower().endswith(".pptx") else _ensure_ext(raw_path, ".html")
    _, html_target, html_rel = _jail_office_target(ws_id, html_rel_in, ".html")

    raw_slides = slides if isinstance(slides, list) and slides else [{"title": title, "bullets": [subtitle or "Lưu Vân AI"]}]
    norm_slides: list[dict] = []
    for idx, s in enumerate(raw_slides[:MAX_SLIDES]):
        if isinstance(s, str):
            norm_slides.append({"title": f"Slide {idx + 1}", "bullets": [s], "stat": "", "stat_label": "", "note": ""})
        elif isinstance(s, dict):
            raw_b = s.get("bullets") or s.get("points") or []
            if isinstance(raw_b, str):
                buls = [x.strip() for x in raw_b.splitlines() if x.strip()]
            elif isinstance(raw_b, list):
                buls = [str(x).strip() for x in raw_b if str(x).strip()]
            else:
                buls = []
            norm_slides.append({
                "title": str(s.get("title") or f"Slide {idx + 1}").strip(),
                "bullets": buls[:8],
                "stat": str(s.get("stat") or "").strip(),
                "stat_label": str(s.get("stat_label") or "").strip(),
                "note": str(s.get("note") or "").strip(),
            })

    is_light = str(theme or "dark").strip().lower() == "light"
    bg = "#f8fafc" if is_light else "#0b0f14"
    card_bg = "#ffffff" if is_light else "#121821"
    ink = "#0f172a" if is_light else "#eef3f7"
    muted = "#475569" if is_light else "#94a3b8"
    accent = "#2563eb" if is_light else "#c8f542"
    rule = "#cbd5e1" if is_light else "#243040"

    slide_blocks: list[str] = [
        f"<section class='slide is-active' data-idx='0'>"
        f"<div class='slide-meta'>LƯU VÂN AI DECK · 1 / {len(norm_slides) + 1}</div>"
        f"<h1 class='cover-title'>{html_mod.escape(title)}</h1>"
        f"<p class='cover-sub'>{html_mod.escape(subtitle or datetime.now().strftime('%d/%m/%Y'))}</p>"
        f"</section>"
    ]
    for idx, sl in enumerate(norm_slides, 1):
        stat_html = (
            f"<div class='stat-box'><div class='stat-val'>{html_mod.escape(sl['stat'])}</div>"
            f"<div class='stat-lbl'>{html_mod.escape(sl['stat_label'])}</div></div>"
            if sl["stat"]
            else ""
        )
        bul_html = "".join(f"<li>{html_mod.escape(b)}</li>" for b in sl["bullets"])
        note_html = f"<div class='slide-note'>{html_mod.escape(sl['note'])}</div>" if sl["note"] else ""
        slide_blocks.append(
            f"<section class='slide' data-idx='{idx}'>"
            f"<div class='slide-meta'>{html_mod.escape(title)} · {idx + 1} / {len(norm_slides) + 1}</div>"
            f"<h2>{html_mod.escape(sl['title'])}</h2>"
            f"<div class='slide-grid'>{stat_html}<ul>{bul_html}</ul></div>"
            f"{note_html}</section>"
        )

    deck_html = f"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html_mod.escape(title)}</title>
  <style>
    @page {{ size: 13.333in 7.5in; margin: 0; }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; background: {bg}; color: {ink}; font-family: system-ui, -apple-system, 'Segoe UI', sans-serif; height: 100vh; display: flex; flex-direction: column; overflow: hidden; }}
    .stage {{ flex: 1; display: grid; place-items: center; padding: 24px; }}
    .slide {{ display: none; width: min(1120px, 94vw); aspect-ratio: 16 / 9; background: {card_bg}; border: 1px solid {rule}; border-radius: 12px; padding: clamp(24px, 4vw, 56px); flex-direction: column; justify-content: center; gap: 18px; }}
    .slide.is-active {{ display: flex; }}
    .slide-meta {{ font-size: 13px; color: {accent}; font-weight: 600; }}
    .cover-title {{ font-size: clamp(28px, 4.2vw, 52px); line-height: 1.15; margin: 0; }}
    .cover-sub {{ font-size: clamp(16px, 2vw, 22px); color: {muted}; margin: 0; }}
    h2 {{ font-size: clamp(22px, 3vw, 36px); margin: 0; line-height: 1.2; }}
    .slide-grid {{ display: flex; gap: 28px; align-items: flex-start; flex-wrap: wrap; }}
    .stat-box {{ min-width: 200px; border-left: 3px solid {accent}; padding: 8px 16px; }}
    .stat-val {{ font-size: 36px; font-weight: 700; color: {accent}; }}
    .stat-lbl {{ font-size: 14px; color: {muted}; }}
    ul {{ margin: 0; padding-left: 22px; flex: 1; display: flex; flex-direction: column; gap: 10px; font-size: clamp(15px, 1.8vw, 20px); line-height: 1.45; }}
    .slide-note {{ font-size: 13px; color: {muted}; border-top: 1px solid {rule}; padding-top: 10px; margin-top: auto; }}
    .bar {{ height: 48px; display: flex; align-items: center; justify-content: space-between; padding: 0 20px; border-top: 1px solid {rule}; font-size: 13px; color: {muted}; }}
    .nav-btns {{ display: flex; gap: 8px; }}
    button {{ background: transparent; color: {ink}; border: 1px solid {rule}; border-radius: 6px; padding: 6px 14px; cursor: pointer; font-size: 13px; }}
    @media print {{ body {{ height: auto; overflow: visible; }} .bar {{ display: none; }} .stage {{ display: block; padding: 0; }} .slide {{ display: flex !important; width: 100%; page-break-after: always; border: 0; border-radius: 0; }} }}
  </style>
</head>
<body>
  <main class="stage">{''.join(slide_blocks)}</main>
  <footer class="bar">
    <span id="counter">1 / {len(norm_slides) + 1}</span>
    <span>Dùng phím mũi tên trái/phải để chuyển slide</span>
    <div class="nav-btns">
      <button type="button" onclick="go(-1)">Trước</button>
      <button type="button" onclick="go(1)">Tiếp</button>
    </div>
  </footer>
  <script>
    const slides = Array.from(document.querySelectorAll('.slide'));
    let cur = 0;
    function show(n) {{
      cur = Math.max(0, Math.min(slides.length - 1, n));
      slides.forEach((el, i) => el.classList.toggle('is-active', i === cur));
      document.getElementById('counter').textContent = (cur + 1) + ' / ' + slides.length;
    }}
    function go(d) {{ show(cur + d); }}
    document.addEventListener('keydown', (e) => {{
      if (e.key === 'ArrowRight' || e.key === ' ' || e.key === 'PageDown') go(1);
      if (e.key === 'ArrowLeft' || e.key === 'PageUp') go(-1);
      if (e.key === 'Home') show(0);
      if (e.key === 'End') show(slides.length - 1);
    }});
  </script>
</body>
</html>"""

    html_target.write_text(deck_html, encoding="utf-8")
    out_info: dict[str, Any] = {
        "ok": True,
        "path": html_rel,
        "html_path": html_rel,
        "size": html_target.stat().st_size,
        "slides_count": len(norm_slides) + 1,
        "pptx_path": None,
    }

    if wants_pptx:
        try:
            from pptx import Presentation  # type: ignore[import-not-found]
            from pptx.util import Inches  # type: ignore[import-not-found]

            pptx_in = raw_path if raw_path.lower().endswith(".pptx") else raw_path.rsplit(".", 1)[0] + ".pptx"
            _, pptx_target, pptx_rel = _jail_office_target(ws_id, pptx_in, ".pptx")
            prs = Presentation()
            prs.slide_width = Inches(13.333)
            prs.slide_height = Inches(7.5)
            cover = prs.slides.add_slide(prs.slide_layouts[0])
            cover.shapes.title.text = str(title)
            if len(cover.placeholders) > 1:
                cover.placeholders[1].text = str(subtitle or datetime.now().strftime("%d/%m/%Y"))
            for sl in norm_slides:
                slide_obj = prs.slides.add_slide(prs.slide_layouts[1])
                slide_obj.shapes.title.text = sl["title"]
                if len(slide_obj.placeholders) > 1:
                    tf = slide_obj.placeholders[1].text_frame
                    tf.clear()
                    bullets = ([f"{sl['stat']} — {sl['stat_label']}"] if sl["stat"] else []) + sl["bullets"]
                    for i, b in enumerate(bullets or [""]):
                        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                        p.text = b
            tmp_p = pptx_target.with_name(f".__pptx_{os.getpid()}_{pptx_target.name}")
            prs.save(str(tmp_p))
            os.replace(tmp_p, pptx_target)
            out_info["pptx_path"] = pptx_rel
            out_info["path"] = pptx_rel if raw_path.lower().endswith(".pptx") else html_rel
            out_info["size"] = pptx_target.stat().st_size if raw_path.lower().endswith(".pptx") else html_target.stat().st_size
        except ImportError:
            pass

    return out_info


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def analyze_data_file(ws_id: str, path: str, max_rows: int = MAX_ANALYZE_ROWS) -> dict:
    """Profile CSV, XLSX, or JSON dataset cleanly into column statistics + preview."""
    root = ide_engine._ws_root(ws_id)
    target, norm_rel = ide_engine._jail_path(root, str(path or "").strip())
    if target.is_symlink() or not target.is_file():
        return {"ok": False, "path": norm_rel, "error": f"Không tìm thấy tệp dữ liệu `{norm_rel}`."}

    ext = target.suffix.lower()
    cap = max(10, min(int(max_rows or MAX_ANALYZE_ROWS), MAX_ANALYZE_ROWS))
    headers: list[str] = []
    rows: list[list[Any]] = []

    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        with open(target, "r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.reader(f, delimiter=delim)
            for idx, r in enumerate(reader):
                if idx == 0:
                    headers = [str(c or f"col_{i+1}").strip() for i, c in enumerate(r)]
                else:
                    rows.append(r)
                    if len(rows) >= cap:
                        break
    elif ext in (".xlsx", ".xlsm"):
        try:
            from openpyxl import load_workbook  # type: ignore[import-not-found]
        except ImportError as exc:
            return {"ok": False, "path": norm_rel, "error": f"Thiếu thư viện openpyxl: {exc}"}
        wb = load_workbook(str(target), read_only=True, data_only=True)
        ws = wb.active
        for idx, r in enumerate(ws.iter_rows(values_only=True)):
            if idx == 0:
                headers = [str(c if c is not None else f"col_{i+1}").strip() for i, c in enumerate(r)]
            else:
                rows.append(list(r))
                if len(rows) >= cap:
                    break
        wb.close()
    elif ext == ".json":
        data = json.loads(target.read_text(encoding="utf-8", errors="replace"))
        if isinstance(data, list) and data and isinstance(data[0], dict):
            headers = list(dict.fromkeys(k for obj in data[:200] if isinstance(obj, dict) for k in obj.keys()))
            for obj in data[:cap]:
                if isinstance(obj, dict):
                    rows.append([obj.get(h) for h in headers])
        elif isinstance(data, dict):
            headers = ["Key", "Value"]
            rows = [[k, json.dumps(v, ensure_ascii=False)[:180] if isinstance(v, (dict, list)) else v] for k, v in list(data.items())[:cap]]
    else:
        return {"ok": False, "path": norm_rel, "error": f"Chưa hỗ trợ phân tích định dạng `{ext}` (chỉ hỗ trợ .csv, .tsv, .xlsx, .json)."}

    if not headers:
        return {"ok": False, "path": norm_rel, "error": "Tệp không có dòng tiêu đề/dữ liệu hợp lệ."}

    lines = [
        f"### Hồ sơ dữ liệu `{norm_rel}`",
        f"- **Số dòng đọc:** {len(rows)} · **Số cột:** {len(headers)}",
        "",
        "| Cột | Kiểu | Thiếu | Thống kê nổi bật |",
        "|---|---|---|---|",
    ]
    for c_i, col in enumerate(headers[:40]):
        col_vals = [r[c_i] if c_i < len(r) else None for r in rows]
        non_null = [v for v in col_vals if v is not None and str(v).strip() != ""]
        missing = len(rows) - len(non_null)
        nums = [f for v in non_null if (f := _to_float(v)) is not None]
        if nums and len(nums) >= max(1, int(len(non_null) * 0.7)):
            kind = "number"
            stat_txt = (
                f"min={min(nums):g}, mean={statistics.mean(nums):.2f}, "
                f"median={statistics.median(nums):g}, max={max(nums):g}"
            )
        else:
            kind = "text" if non_null else "empty"
            freq: dict[str, int] = {}
            for v in non_null:
                sv = str(v)[:40]
                freq[sv] = freq.get(sv, 0) + 1
            top = sorted(freq.items(), key=lambda x: x[1], reverse=True)[:3]
            stat_txt = f"unique={len(freq)}; top: " + ", ".join(f"{k} ({cnt})" for k, cnt in top)
        lines.append(f"| `{col}` | {kind} | {missing} | {stat_txt} |")

    lines.append("\n**5 dòng mẫu đầu tiên:**")
    lines.append("| " + " | ".join(headers[:10]) + " |")
    lines.append("|" + "|".join(["---"] * min(len(headers), 10)) + "|")
    for r in rows[:5]:
        cells = [str(r[i] if i < len(r) and r[i] is not None else "")[:36].replace("|", "/") for i in range(min(len(headers), 10))]
        lines.append("| " + " | ".join(cells) + " |")

    return {
        "ok": True,
        "path": norm_rel,
        "rows": len(rows),
        "cols": len(headers),
        "summary": f"{norm_rel}: {len(rows)} dòng x {len(headers)} cột",
        "markdown": "\n".join(lines),
    }
