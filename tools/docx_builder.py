"""
docx_builder.py — Assembles the final DOCX from workspace section files.

Reads all section JSON files from workspace/ and produces a formatted DOCX
matching a generic professional procedure template:
- Grey header bars for Heading 1
- Arial Narrow for headings, Garamond for body
- Orange grey (#595959) table headers
- Proper bullet lists, bold étapes, entrées/sorties labels
- Cover page with metadata tables
- Header with logo
"""

import json
import os
import re
from datetime import datetime

from docx import Document
from docx.shared import Pt, Cm, RGBColor, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml.ns import qn, nsdecls
from docx.oxml import parse_xml, OxmlElement

# ─── DESIGN CONSTANTS ───
ORANGE_GREY = "595959"   # Dark grey for heading bars
ORANGE_BRAND = "FF6600"  # Orange brand color for titles
WHITE = "FFFFFF"
BLACK = "000000"
FONT_HEADING = "Arial Narrow"
FONT_BODY = "Arial Narrow"  # Reference docs use Arial Narrow throughout
FOOTER_LINE1 = "DOCUMENT DE TRAVAIL - USAGE INTERNE"
FOOTER_LINE2 = "Modele de demonstration. Adapter les mentions legales avant diffusion."


def _set_cell_shading(cell, color):
    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{color}" w:val="clear"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def _set_paragraph_shading(paragraph, color):
    pPr = paragraph._p.get_or_add_pPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{color}" w:val="clear"/>')
    pPr.append(shd)


def _fmt_run(paragraph, text, font=FONT_BODY, size=Pt(11), bold=False, color=None):
    run = paragraph.add_run(text)
    run.font.name = font
    run.font.size = size
    run.bold = bold
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    # Ensure font is applied for non-latin chars too
    rPr = run._element.get_or_add_rPr()
    rFonts = parse_xml(f'<w:rFonts {nsdecls("w")} w:ascii="{font}" w:hAnsi="{font}" w:cs="{font}"/>')
    existing = rPr.find(qn('w:rFonts'))
    if existing is not None:
        rPr.remove(existing)
    rPr.insert(0, rFonts)
    return run


def _add_heading1(doc, text):
    """Heading 1 with grey background bar."""
    p = doc.add_paragraph()
    p.style = doc.styles['Normal']
    p.paragraph_format.space_before = Pt(18)
    p.paragraph_format.space_after = Pt(8)
    p.paragraph_format.keep_with_next = True
    _set_paragraph_shading(p, ORANGE_GREY)
    _fmt_run(p, text, font=FONT_HEADING, size=Pt(14), bold=True, color=WHITE)
    
    # Set outline level for TOC
    pPr = p._p.get_or_add_pPr()
    outline = parse_xml(f'<w:outlineLvl {nsdecls("w")} w:val="0"/>')
    pPr.append(outline)
    return p


def _add_heading2(doc, text):
    """Heading 2 / Subtitle."""
    p = doc.add_paragraph()
    p.style = doc.styles['Normal']
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    _fmt_run(p, text, font=FONT_HEADING, size=Pt(12), bold=True, color=BLACK)
    
    pPr = p._p.get_or_add_pPr()
    outline = parse_xml(f'<w:outlineLvl {nsdecls("w")} w:val="1"/>')
    pPr.append(outline)
    return p


def _render_inline_md(p, text: str, default_bold=False):
    """Add runs to paragraph p, parsing **bold** markers."""
    segments = re.split(r'\*\*(.*?)\*\*', text)
    for i, seg in enumerate(segments):
        if seg:
            _fmt_run(p, seg, bold=(default_bold or i % 2 == 1))


def _add_body(doc, text: str):
    """Body paragraph(s) — splits on \\n, renders **bold** inline markdown."""
    if not text:
        return None
    last_p = None
    for raw_line in str(text).split('\n'):
        line = raw_line.rstrip()
        if not line:
            continue
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(2)
        p.paragraph_format.space_after = Pt(2)
        # Use LEFT for: bold-field lines, numbered items, bullet lines
        if (line.startswith('**') or
                re.match(r'^\d+[\.\)]\s', line) or
                line.startswith(('* ', '• ', '- ', '→', '– '))):
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        else:
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        _render_inline_md(p, line)
        last_p = p
    return last_p


def _add_bold_label(doc, text):
    """Bold label (e.g. 'Entrées :')."""
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(2)
    _fmt_run(p, text, bold=True)
    return p


def _add_etape_title(doc, text):
    """Bold étape title."""
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(3)
    _fmt_run(p, text, bold=True, size=Pt(11))
    return p


def _add_ref_category(doc, text):
    """Bold category header for docs_reference sections (no bullet)."""
    clean = re.sub(r'^\*+|\*+$', '', text).strip()
    if not clean.endswith(':'):
        clean += ' :'
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(2)
    _fmt_run(p, clean, bold=True, size=Pt(11))
    return p


def _add_ref_item(doc, text):
    """Reference bullet with ■ prefix, bold code part (PR-XXX / ISO-XXX...)."""
    clean = re.sub(r'^\*+\s*', '', text).strip()
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Cm(0.5)
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(2)
    _fmt_run(p, "■  ", size=Pt(10))
    code_m = re.match(r'^((?:PR|IT|RG|ISO|RGPD|ANRT)[^\s:]*(?:\s+\d+[-\w]*)?)\s*:\s*(.*)', clean)
    if code_m:
        _fmt_run(p, code_m.group(1), bold=True)
        _fmt_run(p, " : " + code_m.group(2))
    else:
        _fmt_run(p, clean)
    return p


def _render_docs_ref(doc, data):
    """
    Special renderer for Documents de Référence sections.
    Handles both:
    - New format: sous_sections with titre (category) + items (references)
    - Legacy format: flat items list with **Category :** headers mixed with * PR-XXX items
    """
    sous = data.get("sous_sections", [])
    items = data.get("items", [])

    if sous:
        # New structured format
        for ss in sous:
            if ss.get("titre"):
                _add_ref_category(doc, ss["titre"])
            for item in ss.get("items", []):
                if item.strip() and '[' not in item:
                    _add_ref_item(doc, item)
    elif items:
        # Legacy flat format: detect categories by **bold :** pattern
        for item in items:
            stripped = item.strip()
            if not stripped or '[À compléter' in stripped or '[à compléter' in stripped:
                continue
            # Category header: **Text :** with nothing after, or only a placeholder
            cat_m = re.match(r'^\*\*(.*?)\*\*\s*:?\s*(\[.*\])?$', stripped)
            if cat_m and not re.search(r'PR-|IT-|RG-|ISO|ANRT|RGPD', stripped):
                _add_ref_category(doc, cat_m.group(1))
            elif re.match(r'^\*\*.*?\*\*\s*:.*(?:PR-|IT-|RG-)', stripped):
                # Inline category + ref: **Cat :** PR-XXX → split into two
                cm = re.match(r'^\*\*(.*?)\*\*\s*:?\s*(.*)', stripped)
                if cm:
                    _add_ref_category(doc, cm.group(1))
                    _add_ref_item(doc, cm.group(2))
            else:
                _add_ref_item(doc, stripped)


def _render_annexes(doc, data):
    """
    Special renderer for Annexes sections.
    Uses sous_sections if available, else fallback to items list.
    Each sub-section gets a heading2 title and ■ bulleted items.
    """
    sous = data.get("sous_sections", [])
    items = data.get("items", [])

    if sous:
        for ss in sous:
            if ss.get("titre"):
                _add_heading2(doc, ss["titre"])
            if ss.get("description"):
                _add_body(doc, ss["description"])
            for item in ss.get("items", []):
                if item.strip():
                    _add_ref_item(doc, item)
            for sss in ss.get("sous_sections", []):
                if sss.get("titre"):
                    p = doc.add_paragraph()
                    p.paragraph_format.space_before = Pt(8)
                    _fmt_run(p, sss["titre"], bold=True, size=Pt(11))
                for itm in sss.get("items", []):
                    if itm.strip():
                        _add_ref_item(doc, itm)
    elif items:
        for item in items:
            stripped = item.strip()
            if not stripped:
                continue
            ann_m = re.match(r'^\*\*(Annexe\s+\d+(?:\.\d+)?)\s*:?\s*\*\*\s*(.*)', stripped, re.I)
            if ann_m:
                _add_heading2(doc, ann_m.group(1).strip())
                if ann_m.group(2).strip():
                    _add_body(doc, ann_m.group(2).strip())
            else:
                _add_ref_item(doc, stripped)


def _add_bullet(doc, text):
    """Bullet point with support for **bold** : rest pattern."""
    # Use List Bullet style if available, else Normal with bullet
    try:
        p = doc.add_paragraph(style='List Bullet')
    except KeyError:
        p = doc.add_paragraph()
        pPr = p._p.get_or_add_pPr()
        numPr = parse_xml(
            f'<w:numPr {nsdecls("w")}>'
            f'<w:ilvl w:val="0"/>'
            f'<w:numId w:val="1"/>'
            f'</w:numPr>'
        )
        pPr.append(numPr)
    
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(2)
    
    # Handle **bold** : rest pattern
    match = re.match(r'^\*\*(.*?)\*\*\s*:?\s*(.*)', text, re.DOTALL)
    if match:
        _fmt_run(p, match.group(1), bold=True)
        rest = match.group(2)
        if rest:
            separator = " : " if not rest.startswith(":") else " "
            _fmt_run(p, separator + rest)
    else:
        _fmt_run(p, text)
    return p


def _cell_label(cell, text, size=Pt(10)):
    """Orange bold label as first paragraph of a cell."""
    p = cell.paragraphs[0]
    _fmt_run(p, text, font=FONT_HEADING, size=size, bold=True, color=ORANGE_BRAND)
    return p


def _cell_value(cell, text, indent_cm=0.4, size=Pt(10)):
    """Add an indented value paragraph to a cell."""
    p = cell.add_paragraph()
    p.paragraph_format.space_before = Pt(1)
    p.paragraph_format.space_after = Pt(1)
    if indent_cm:
        p.paragraph_format.left_indent = Cm(indent_cm)
    _fmt_run(p, text, font=FONT_HEADING, size=size)
    return p


def _add_toc_field(doc):
    """Insert a real Word TOC field (auto-updates on F9 or document open)."""
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    run = p.add_run()

    def _fld(type_):
        e = OxmlElement("w:fldChar")
        e.set(qn("w:fldCharType"), type_)
        return e

    run._r.append(_fld("begin"))

    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = ' TOC \\o "1-3" \\h \\z \\u '
    run._r.append(instr)
    run._r.append(_fld("separate"))
    run._r.append(_fld("end"))


def _add_static_toc(doc, section_titles: list[str]):
    """
    TOC with proper XML dot-leaders and right-aligned page placeholders.
    Tab stop at 14 cm, leader=dot, right-aligned — matches Entreprise Demo style.
    Also inserts a real Word TOC field so F9 / auto-update fills page numbers.
    """
    TAB_POS = 8000   # twips ≈ 14 cm (567 twips/cm)

    for title in section_titles:
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(3)
        p.paragraph_format.space_after = Pt(3)

        # ── XML tab stop with dot leader ──────────────────────────────────
        pPr = p._p.get_or_add_pPr()
        tabs_xml = (
            f'<w:tabs {nsdecls("w")}>'
            f'<w:tab w:val="right" w:pos="{TAB_POS}" w:leader="dot"/>'
            f'</w:tabs>'
        )
        existing_tabs = pPr.find(qn('w:tabs'))
        if existing_tabs is not None:
            pPr.remove(existing_tabs)
        pPr.append(parse_xml(tabs_xml))

        # ── Detect sub-section (e.g. "6.1 …") ────────────────────────────
        is_sub = bool(re.match(r'^\d+\.\d+', title))
        if is_sub:
            p.paragraph_format.left_indent = Cm(0.6)

        # Title text
        r_title = p.add_run(title)
        r_title.font.name = FONT_HEADING
        r_title.font.size = Pt(10)
        r_title.font.bold = not is_sub
        r_title.font.color.rgb = RGBColor.from_string(BLACK)

        # Tab → right-aligned placeholder (dots drawn by leader, "—" as filler)
        r_tab = p.add_run("\t—")
        r_tab.font.name = FONT_HEADING
        r_tab.font.size = Pt(10)
        r_tab.font.color.rgb = RGBColor.from_string("888888")

    # Real Word TOC field — auto-updates page numbers on open / F9
    _add_toc_field(doc)


def _set_row_height(row, height_cm: float):
    """Force minimum row height."""
    trPr = row._tr.get_or_add_trPr()
    trHeight = OxmlElement('w:trHeight')
    trHeight.set(qn('w:val'), str(int(height_cm * 567)))  # 567 twips/cm
    trHeight.set(qn('w:hRule'), "atLeast")
    trPr.append(trHeight)


def _add_signature_section(doc):
    """
    Cadre de contrôle des signatures — style exact Entreprise Demo.
    Une seule table 4 colonnes (label + 3 zones) avec :
      - Ligne 0 : en-tête fusionné gris (Cadre de contrôle)
      - Ligne 1 : sous-titre "Signature" | "Date" col headers
      - Ligne 2 : colonnes ELABORE PAR | REVISE PAR | APPROUVE PAR
      - Lignes 3-5 : zones de signature (3 signataires possibles par colonne)
    """
    # 4 colonnes : col 0 = label (Signature/Date), cols 1-3 = les 3 rôles
    N_SIG_ROWS = 3  # nombre de lignes de signataires
    tbl = doc.add_table(rows=2 + N_SIG_ROWS, cols=3)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _set_table_borders(tbl)

    # Largeurs : 3 colonnes égales ~6 cm
    col_w = Cm(6.0)
    for row in tbl.rows:
        for cell in row.cells:
            cell.width = col_w

    # ── Row 0 : en-tête fusionné ────────────────────────────────────
    hdr = tbl.rows[0].cells[0].merge(tbl.rows[0].cells[2])
    _set_cell_shading(hdr, ORANGE_GREY)
    _set_cell_padding(hdr, top=80, bottom=80, left=120, right=120)
    p = hdr.paragraphs[0]
    _fmt_run(p, "Cadre de contrôle des signatures",
             font=FONT_HEADING, size=Pt(10), bold=True, color=WHITE)
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    # Sub-text right-aligned: Signature / Date
    r_sig = p.add_run("       Signature                                          Date")
    r_sig.font.name = FONT_HEADING
    r_sig.font.size = Pt(8)
    r_sig.font.color.rgb = RGBColor.from_string("aaaaaa")

    # ── Row 1 : headers ELABORE PAR / REVISE PAR / APPROUVE PAR ────
    for i, lbl in enumerate(["ELABORE PAR", "REVISE PAR", "APPROUVE PAR"]):
        c = tbl.rows[1].cells[i]
        _set_cell_shading(c, "e0e0e0")
        _set_cell_padding(c, top=70, bottom=70, left=100, right=100)
        p2 = c.paragraphs[0]
        p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _fmt_run(p2, lbl, font=FONT_HEADING, size=Pt(9), bold=True, color=BLACK)
    _set_row_height(tbl.rows[1], 0.7)

    # ── Rows 2-4 : zones de signature ───────────────────────────────
    # Pre-filled with placeholder data for the first row, empty for others
    sig_data = [
        [("Nom Prénom", "Fonction — Direction"), ("Nom Prénom", "Fonction — Direction"), ("Nom Prénom", "Directeur Général")],
        [("", ""), ("", ""), ("", "")],
        [("", ""), ("", ""), ("", "")],
    ]
    for r_idx, row_data in enumerate(sig_data):
        row = tbl.rows[2 + r_idx]
        _set_row_height(row, 2.2)   # tall enough to write a signature
        for c_idx, (name, role) in enumerate(row_data):
            c = row.cells[c_idx]
            _set_cell_padding(c, top=80, bottom=120, left=100, right=100)
            if name:
                p3 = c.paragraphs[0]
                _fmt_run(p3, name, font=FONT_HEADING, size=Pt(9))
                p4 = c.add_paragraph()
                p4.paragraph_format.space_before = Pt(2)
                _fmt_run(p4, role, font=FONT_HEADING, size=Pt(8), color="777777")


def _build_cover_page(doc, metadata, section_titles=None):
    """
    Build the cover page matching the Entreprise Demo reference template exactly:
    Title → metadata table (orange labels) → info table → destinataires → évolution doc
    → SOMMAIRE with real TOC field
    """
    m = metadata
    now_str = datetime.now().strftime("%d/%m/%Y")

    # ── Title ───────────────────────────────────────────────────────────────
    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_p.paragraph_format.space_before = Pt(24)
    title_p.paragraph_format.space_after = Pt(12)
    proc_name = m.get("processus_nom", "Procédure")
    _fmt_run(title_p, f"Procédure\n{proc_name}",
             font=FONT_HEADING, size=Pt(20), bold=True, color=ORANGE_BRAND)
    doc.add_paragraph()

    # ── Metadata table: 3 cols (8 | 5 | 5 cm) ──────────────────────────────
    tbl = doc.add_table(rows=5, cols=3)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _set_table_borders(tbl)
    for row in tbl.rows:
        row.cells[0].width = Cm(8)
        row.cells[1].width = Cm(5)
        row.cells[2].width = Cm(5)
        for cell in row.cells:
            _set_cell_padding(cell, top=80, bottom=80, left=120, right=120)

    # Row 0: full-width dark header
    hdr = tbl.rows[0].cells[0].merge(tbl.rows[0].cells[2])
    _set_cell_shading(hdr, ORANGE_GREY)

    # Row 1: Processus | Code (label) | Code (value)
    p = tbl.rows[1].cells[0].paragraphs[0]
    _fmt_run(p, "Processus : ", font=FONT_HEADING, size=Pt(10), bold=True, color=ORANGE_BRAND)
    _fmt_run(p, m.get("processus_nom", ""), font=FONT_HEADING, size=Pt(10))
    _fmt_run(tbl.rows[1].cells[1].paragraphs[0], "Code",
             font=FONT_HEADING, size=Pt(10), bold=True, color=ORANGE_BRAND)
    _fmt_run(tbl.rows[1].cells[2].paragraphs[0], m.get("code", "PR-DRAFT"),
             font=FONT_HEADING, size=Pt(10))

    # Row 2: SI parent | Version (label) | Version (value)
    _fmt_run(tbl.rows[2].cells[0].paragraphs[0], m.get("processus_parent", ""),
             font=FONT_HEADING, size=Pt(10))
    _fmt_run(tbl.rows[2].cells[1].paragraphs[0], "Version",
             font=FONT_HEADING, size=Pt(10), bold=True, color=ORANGE_BRAND)
    _fmt_run(tbl.rows[2].cells[2].paragraphs[0], str(m.get("version", "1")),
             font=FONT_HEADING, size=Pt(10))

    # Row 3: (empty) | Date label | Date value
    date_val = m.get("date_vigueur", now_str)
    _fmt_run(tbl.rows[3].cells[1].paragraphs[0], "Date de mise en vigueur",
             font=FONT_HEADING, size=Pt(10), bold=True, color=ORANGE_BRAND)
    _fmt_run(tbl.rows[3].cells[2].paragraphs[0], date_val,
             font=FONT_HEADING, size=Pt(10))

    # Row 4: Synthèse — merged, label + text below
    syn_cell = tbl.rows[4].cells[0].merge(tbl.rows[4].cells[2])
    _fmt_run(syn_cell.paragraphs[0], "Synthèse :",
             font=FONT_HEADING, size=Pt(10), bold=True, color=ORANGE_BRAND)
    p2 = syn_cell.add_paragraph()
    p2.paragraph_format.space_before = Pt(2)
    _fmt_run(p2, m.get("synthese", ""), font=FONT_HEADING, size=Pt(10))

    doc.add_paragraph()

    # ── Info table: Validité / Présentation / Consultation ─────────────────
    info = doc.add_table(rows=4, cols=1)
    info.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(info)
    _set_cell_shading(info.rows[0].cells[0], ORANGE_GREY)
    for row in info.rows:
        _set_cell_padding(row.cells[0], top=80, bottom=80, left=120, right=120)

    # Validité — with checkboxes
    c = info.rows[1].cells[0]
    _cell_label(c, "Validité :")
    _cell_value(c, "\u2611  Permanente")
    _cell_value(c, "\u2610  Temporaire jusqu'au : jj/mm/aaaa")

    # Présentation
    c = info.rows[2].cells[0]
    nb_pg = m.get("nb_pages", "—")
    nb_an = m.get("nb_annexes", "0")
    _cell_label(c, "Présentation :")
    _cell_value(c, f"Nombre pages : {nb_pg}")
    _cell_value(c, f"Nombre annexes : {nb_an}")

    # Consultation & Accès
    c = info.rows[3].cells[0]
    portal = m.get("consultation_portail", "https://intranet.example.com/processus")
    _cell_label(c, "Consultation & Accès :")
    _cell_value(c, f"Consultable sur le portail : {portal}")
    _cell_value(c, "Accès externe : sur autorisation des Directeurs Centraux")

    doc.add_paragraph()

    # ── Destinataires table ─────────────────────────────────────────────────
    dest = doc.add_table(rows=3, cols=1)
    dest.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(dest)
    _set_cell_shading(dest.rows[0].cells[0], ORANGE_GREY)
    for row in dest.rows:
        _set_cell_padding(row.cells[0], top=80, bottom=80, left=120, right=120)

    # Row 1: Destinataires / Pour action
    c = dest.rows[1].cells[0]
    _fmt_run(c.paragraphs[0], "Destinataires",
             font=FONT_HEADING, size=Pt(10), bold=True, color=ORANGE_BRAND)
    p2 = c.add_paragraph()
    p2.paragraph_format.space_before = Pt(2)
    _fmt_run(p2, "Pour action : ", font=FONT_HEADING, size=Pt(10), bold=True, color=ORANGE_BRAND)
    _fmt_run(p2, m.get("destinataires", "DCT"), font=FONT_HEADING, size=Pt(10))

    # Row 2: Distribution / Suivi
    c = dest.rows[2].cells[0]
    dist  = m.get("distribution", "Qualité & Process")
    suivi = m.get("suivi_par", "Qualité & Process")
    p = c.paragraphs[0]
    _fmt_run(p, "Distribution & Archivage : ", font=FONT_HEADING, size=Pt(10), bold=True, color=ORANGE_BRAND)
    _fmt_run(p, dist, font=FONT_HEADING, size=Pt(10))
    p2 = c.add_paragraph()
    p2.paragraph_format.space_before = Pt(2)
    _fmt_run(p2, "Suivi Processus Par : ", font=FONT_HEADING, size=Pt(10), bold=True, color=ORANGE_BRAND)
    _fmt_run(p2, suivi, font=FONT_HEADING, size=Pt(10))

    doc.add_paragraph()

    # ── Cadre de contrôle des signatures (style Entreprise Demo officiel) ───────
    _add_signature_section(doc)
    doc.add_paragraph()

    # ── Evolution du document ───────────────────────────────────────────────
    evo = doc.add_table(rows=10, cols=3)
    evo.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(evo)

    hdr_evo = evo.rows[0].cells[0].merge(evo.rows[0].cells[2])
    _set_cell_shading(hdr_evo, ORANGE_GREY)
    p = hdr_evo.paragraphs[0]
    _fmt_run(p, "EVOLUTION DU DOCUMENT", font=FONT_HEADING, size=Pt(10), bold=True, color=WHITE)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    for i, lbl in enumerate(["VERSION", "DATE", "MODIFICATION"]):
        p = evo.rows[1].cells[i].paragraphs[0]
        _fmt_run(p, lbl, font=FONT_HEADING, size=Pt(10), bold=True, color=ORANGE_BRAND)
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    _fmt_run(evo.rows[2].cells[0].paragraphs[0], "1", font=FONT_HEADING, size=Pt(10))
    _fmt_run(evo.rows[2].cells[1].paragraphs[0], now_str, font=FONT_HEADING, size=Pt(10))
    _fmt_run(evo.rows[2].cells[2].paragraphs[0], "Création de la procédure", font=FONT_HEADING, size=Pt(10))

    for row in evo.rows[2:]:
        for cell in row.cells:
            _set_cell_padding(cell, top=60, bottom=60, left=120, right=120)

    # Page break → sommaire
    doc.add_page_break()

    # ── SOMMAIRE avec vrai champ TOC Word ───────────────────────────────────
    som_tbl = doc.add_table(rows=1, cols=1)
    som_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_cell_shading(som_tbl.rows[0].cells[0], ORANGE_GREY)
    p = som_tbl.rows[0].cells[0].paragraphs[0]
    _fmt_run(p, "SOMMAIRE", font=FONT_HEADING, size=Pt(12), bold=True, color=WHITE)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    doc.add_paragraph()
    if section_titles:
        _add_static_toc(doc, section_titles)
    else:
        _add_toc_field(doc)
    doc.add_paragraph()
    doc.add_page_break()


def _set_table_borders(table):
    """Apply visible borders (thin black lines) to all cells in a table."""
    tbl = table._tbl
    tblPr = tbl.tblPr if tbl.tblPr is not None else tbl.get_or_add_tblPr()
    border_xml = (
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="4" w:space="0" w:color="AAAAAA"/>'
        f'<w:left w:val="single" w:sz="4" w:space="0" w:color="AAAAAA"/>'
        f'<w:bottom w:val="single" w:sz="4" w:space="0" w:color="AAAAAA"/>'
        f'<w:right w:val="single" w:sz="4" w:space="0" w:color="AAAAAA"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="DDDDDD"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="DDDDDD"/>'
        f'</w:tblBorders>'
    )
    existing = tblPr.find(qn('w:tblBorders'))
    if existing is not None:
        tblPr.remove(existing)
    tblPr.append(parse_xml(border_xml))


def _set_cell_padding(cell, top=60, bottom=60, left=115, right=115):
    """Set cell padding (in twentieths of a point)."""
    tcPr = cell._tc.get_or_add_tcPr()
    mar_xml = (
        f'<w:tcMar {nsdecls("w")}>'
        f'<w:top w:w="{top}" w:type="dxa"/>'
        f'<w:left w:w="{left}" w:type="dxa"/>'
        f'<w:bottom w:w="{bottom}" w:type="dxa"/>'
        f'<w:right w:w="{right}" w:type="dxa"/>'
        f'</w:tcMar>'
    )
    existing = tcPr.find(qn('w:tcMar'))
    if existing is not None:
        tcPr.remove(existing)
    tcPr.append(parse_xml(mar_xml))


def _add_table(doc, table_data):
    """
    Render a table from JSON data.
    Format: {"headers": ["Col1", "Col2"], "rows": [["val1", "val2"], ...]}
    """
    headers = table_data.get("headers", [])
    rows = table_data.get("rows", [])
    if not headers and not rows:
        return

    n_cols = len(headers) if headers else (len(rows[0]) if rows else 0)
    n_rows = (1 if headers else 0) + len(rows)

    table = doc.add_table(rows=n_rows, cols=n_cols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    _set_table_borders(table)

    row_idx = 0
    # Header row
    if headers:
        for i, h in enumerate(headers):
            cell = table.rows[0].cells[i]
            _set_cell_shading(cell, ORANGE_GREY)
            _set_cell_padding(cell)
            cell.text = ""
            _fmt_run(cell.paragraphs[0], str(h), font=FONT_HEADING, size=Pt(10), bold=True, color=WHITE)
            cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        row_idx = 1

    # Data rows — alternate light grey for even rows
    for r, row_data in enumerate(rows):
        for c, val in enumerate(row_data):
            cell = table.rows[row_idx + r].cells[c]
            _set_cell_padding(cell)
            if r % 2 == 1:
                _set_cell_shading(cell, "F5F5F5")
            cell.text = ""
            text = str(val)
            # Support **bold** in cell text
            match = re.match(r'^\*\*(.*?)\*\*\s*:?\s*(.*)', text, re.DOTALL)
            if match:
                _fmt_run(cell.paragraphs[0], match.group(1), font=FONT_BODY, size=Pt(10), bold=True)
                if match.group(2):
                    _fmt_run(cell.paragraphs[0], " : " + match.group(2), font=FONT_BODY, size=Pt(10))
            else:
                _fmt_run(cell.paragraphs[0], text, font=FONT_BODY, size=Pt(10))

    doc.add_paragraph()  # Spacer after table


def _node_hw(ntype: str):
    """Return (half_width, half_height) for each node shape."""
    if ntype == "decision":
        return (2.0, 0.85)
    if ntype in ("start", "end"):
        return (1.6, 0.5)
    if ntype == "connector":   # numbered circle connector between sub-diagrams
        return (0.7, 0.7)
    return (2.2, 0.6)


def _compute_diagram_layout(nodes: list, edges: list) -> tuple:
    """
    Rank-based layered layout for professional flowcharts.

    Algorithm:
    1. Detect back-edges (cycles) via DFS
    2. Assign ranks via BFS longest-path on DAG
    3. Assign columns: 0=main (Oui/unlabelled), 1=branch (Non)
       Convergence nodes (multiple in-edges from different cols) → col 0
    4. Convert (rank, col) → (x, y) with TOP at high y

    Returns:
      positions  : {node_id: (x, y, col)}
      back_edges : set of (src_id, dst_id) that are back-edges (loops)
    """
    from collections import deque

    node_map = {n["id"]: n for n in nodes}

    # Build adjacency
    succ = {n["id"]: [] for n in nodes}
    pred = {n["id"]: [] for n in nodes}
    for e in edges:
        s, t = e.get("from", ""), e.get("to", "")
        if s in succ and t in pred:
            succ[s].append((t, e.get("label", "")))
            pred[t].append((s, e.get("label", "")))

    # Find start node
    start = next((n["id"] for n in nodes if n.get("type") == "start"), None)
    if start is None:
        start = min(nodes, key=lambda n: len(pred[n["id"]]))["id"]

    # Detect back-edges via DFS (grey = in current stack)
    back_edges: set = set()
    color = {n["id"]: 0 for n in nodes}

    def _dfs(u):
        color[u] = 1
        for v, _ in succ.get(u, []):
            if color.get(v) == 1:
                back_edges.add((u, v))
            elif color.get(v) == 0:
                _dfs(v)
        color[u] = 2

    _dfs(start)
    for n in nodes:
        if color[n["id"]] == 0:
            _dfs(n["id"])

    # Topological sort (Kahn's algorithm on DAG — ignores back-edges)
    in_deg = {n["id"]: 0 for n in nodes}
    for e in edges:
        s, t = e.get("from", ""), e.get("to", "")
        if s in in_deg and t in in_deg and (s, t) not in back_edges:
            in_deg[t] += 1

    topo: list = []
    q = deque(nid for nid in in_deg if in_deg[nid] == 0)
    while q:
        u = q.popleft()
        topo.append(u)
        for v, _ in succ.get(u, []):
            if (u, v) not in back_edges:
                in_deg[v] -= 1
                if in_deg[v] == 0:
                    q.append(v)

    # Longest-path DP on topological order
    rank = {n["id"]: 0 for n in nodes}
    for u in topo:
        for v, _ in succ.get(u, []):
            if (u, v) not in back_edges:
                rank[v] = max(rank[v], rank[u] + 1)

    # ── Pre-pass: handle multi-branch decisions (3+ outgoing edges) ──────────
    # Decision nodes with N≥3 branches get their targets spread across columns.
    # The "main" (Oui / unlabelled / first) branch stays center (col 0).
    # Others get assigned left (-1) or right (1, 2) evenly around it.
    forced_col: dict = {}   # {node_id: col} — overrides generic logic
    for nid in topo:
        if node_map.get(nid, {}).get("type") != "decision":
            continue
        out = [(v, lbl) for v, lbl in succ.get(nid, []) if (nid, v) not in back_edges]
        if len(out) < 3:
            continue
        # Find index of the "main" (Oui or unlabelled) branch
        main_idx = next(
            (i for i, (_, lbl) in enumerate(out)
             if "oui" in lbl.lower() or lbl.strip() == ""),
            len(out) // 2,
        )
        n = len(out)
        # Column spread: main=0, each step left/right ±1
        for i, (v, lbl) in enumerate(out):
            forced_col[v] = i - main_idx  # e.g. -1, 0, 1 for 3-way

    # Column assignment: 0=main, 1=right-branch, -1=left-branch, 2=far-right
    col = {n["id"]: 0 for n in nodes}
    ordered_ids = sorted(rank, key=lambda nid: rank[nid])
    for nid in ordered_ids:
        # Multi-branch pre-assignment takes priority
        if nid in forced_col:
            col[nid] = forced_col[nid]
            continue

        parents = [(s, lbl) for s, lbl in pred.get(nid, []) if (s, nid) not in back_edges]
        if not parents:
            col[nid] = 0
            continue

        parent_cols = [col.get(s, 0) for s, _ in parents]

        # Convergence: node has parents from multiple columns → back to col 0
        if len(parents) > 1 and len(set(parent_cols)) > 1:
            col[nid] = 0
            continue

        # If has a col-0 parent with non-"Non" outgoing edge → main path
        non_branch = any(
            col.get(s, 0) == 0 and not lbl.lower().startswith("non")
            for s, lbl in parents
            if (s, nid) not in back_edges
        )
        if non_branch or (len(parents) > 1 and 0 in parent_cols):
            col[nid] = 0
        else:
            # Inherit direction from parent edge label
            for s, lbl in parents:
                ll = lbl.lower()
                pc = col.get(s, 0)
                if ll.startswith("non") and pc == 0:
                    col[nid] = 1       # Non → right branch
                elif ll.startswith("non") and pc == 1:
                    col[nid] = 2       # Double-non → far right
                elif "prépayé" in ll or "left" in ll:
                    col[nid] = -1      # Explicit left branch
                elif pc != 0:
                    col[nid] = pc      # Inherit parent column
                else:
                    col[nid] = 0
                break

    # Spacing constants — wider for complex multi-column diagrams
    X_COLS = {-1: 0.0, 0: 4.5, 1: 9.5, 2: 14.5}
    Y_STEP = 2.8
    max_rank = max(rank.values()) if rank else 0
    TOP_Y = (max_rank + 1) * Y_STEP

    positions = {}
    for n in nodes:
        nid = n["id"]
        c = col.get(nid, 0)
        x = X_COLS.get(c, X_COLS[0])
        y = TOP_Y - rank[nid] * Y_STEP
        positions[nid] = (x, y, c)

    return positions, back_edges


def _draw_node(ax, x: float, y: float, label: str, ntype: str):
    """Draw a single flowchart node at (x, y)."""
    import matplotlib.patches as mpatches

    label = label.replace("\\n", "\n")
    hw, hh = _node_hw(ntype)

    if ntype == "decision":
        diamond = mpatches.Polygon(
            [(x, y + hh), (x + hw, y), (x, y - hh), (x - hw, y)],
            closed=True, facecolor="#FFF3E0", edgecolor="#FF7900", linewidth=1.5, zorder=3
        )
        ax.add_patch(diamond)
        ax.text(x, y, label, ha="center", va="center", fontsize=7,
                color="#333333", multialignment="center", zorder=4)

    elif ntype == "connector":
        # Numbered circle connector (links between sub-diagrams)
        circ = mpatches.Circle(
            (x, y), hw,
            facecolor="#FFFFFF", edgecolor="#595959", linewidth=1.5, zorder=3
        )
        ax.add_patch(circ)
        ax.text(x, y, label.replace("\\n", " "), ha="center", va="center",
                fontsize=9, color="#333333", fontweight="bold", zorder=4)

    elif ntype in ("start", "end"):
        ell = mpatches.Ellipse(
            (x, y), hw * 2, hh * 2,
            facecolor="#595959", edgecolor="#404040", linewidth=1.5, zorder=3
        )
        ax.add_patch(ell)
        ax.text(x, y, label, ha="center", va="center", fontsize=8,
                color="white", fontweight="bold", multialignment="center", zorder=4)

    else:  # process
        rect = mpatches.FancyBboxPatch(
            (x - hw, y - hh), hw * 2, hh * 2,
            boxstyle="round,pad=0.12",
            facecolor="#FFFFFF", edgecolor="#FF7900", linewidth=1.5, zorder=3
        )
        ax.add_patch(rect)
        ax.text(x, y, label, ha="center", va="center", fontsize=7,
                color="#333333", multialignment="center", zorder=4)


def _arrowhead(ax, x, y, direction="down", color="#595959"):
    """Draw a filled arrowhead at (x, y) pointing in direction."""
    import matplotlib.patches as mpatches
    S = 0.25  # half-size
    if direction == "down":
        pts = [(x, y), (x - S, y + S * 1.4), (x + S, y + S * 1.4)]
    elif direction == "right":
        pts = [(x, y), (x - S * 1.4, y - S), (x - S * 1.4, y + S)]
    elif direction == "left":
        pts = [(x, y), (x + S * 1.4, y - S), (x + S * 1.4, y + S)]
    else:  # up
        pts = [(x, y), (x - S, y - S * 1.4), (x + S, y - S * 1.4)]
    ax.add_patch(mpatches.Polygon(pts, closed=True, facecolor=color,
                                  edgecolor=color, linewidth=0, zorder=5))


def _draw_edge(ax, x1, y1, x2, y2, label="",
               src_type="process", dst_type="process", is_back=False):
    """
    Draw an orthogonal arrow between two nodes with a clean label.

    Cases handled:
    - Vertical down (same x): straight line + arrowhead
    - Right branch (x2 > x1): L-shape from right side of source, horizontal then vertical
    - Left convergence (x2 < x1): L-shape from bottom of source, down, left, up
    - Back-edge (loop): arc to the LEFT, outside all nodes
    """
    CLR = "#595959"
    LBLCLR = "#FF7900"
    LW = 1.4

    sw, sh = _node_hw(src_type)
    dw, dh = _node_hw(dst_type)

    lbl_kw = dict(
        fontsize=6.5, color=LBLCLR,
        fontstyle="italic", fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.12", facecolor="white",
                  edgecolor="none", alpha=0.95),
        zorder=6
    )

    going_up = y2 > y1  # true → loop-back

    # ── BACK EDGE: arc around the left side ──────────────────────────────
    if is_back or going_up:
        lx = min(x1, x2) - sw - 2.0
        # Start: left edge of source, End: left edge of target
        sx, sy = x1 - sw, y1
        ex, ey = x2 - dw, y2
        ax.plot([sx, lx, lx, ex], [sy, sy, ey, ey], color=CLR, lw=LW, zorder=2,
                solid_capstyle="round")
        _arrowhead(ax, ex, ey, direction="right", color=CLR)
        if label:
            ax.text(lx - 0.4, (sy + ey) / 2, label, ha="right", va="center", **lbl_kw)
        return

    same_col = abs(x2 - x1) < 0.5

    # ── VERTICAL (same column) ────────────────────────────────────────────
    if same_col:
        # Start from bottom of source, end at top of target
        # For decision: bottom vertex is (x, y - hh)
        if src_type == "decision":
            sy = y1 - sh   # bottom vertex of diamond
        else:
            sy = y1 - sh
        ty = y2 + dh
        ax.plot([x1, x2], [sy, ty], color=CLR, lw=LW, zorder=2)
        _arrowhead(ax, x2, ty, direction="down", color=CLR)
        if label:
            ax.text(x1 + 0.7, (sy + ty) / 2, label, ha="left", va="center", **lbl_kw)
        return

    # ── RIGHT BRANCH (col0 → col1) ────────────────────────────────────────
    if x2 > x1:
        # Exit from right vertex of source (decision: right side at y1)
        sx = x1 + sw
        sy = y1
        ty = y2 + dh
        # L-shape: horizontal right, then vertical down
        ax.plot([sx, x2, x2], [sy, sy, ty], color=CLR, lw=LW, zorder=2,
                solid_capstyle="round")
        _arrowhead(ax, x2, ty, direction="down", color=CLR)
        if label:
            # Label on horizontal segment, slightly above
            ax.text((sx + x2) / 2, sy + 0.22, label,
                    ha="center", va="bottom", **lbl_kw)
        return

    # ── LEFT CONVERGENCE (col1 → col0) ────────────────────────────────────
    # Route: from source center, go down to target's y, then left to target's right edge
    rx = x2 + dw   # right edge of target node
    ry = y2        # target center y

    if abs(y1 - y2) < 0.4:
        # Same level: straight horizontal from left edge of source to right edge of target
        ax.plot([x1 - sw, rx], [y1, ry], color=CLR, lw=LW, zorder=2)
        _arrowhead(ax, rx, ry, direction="left", color=CLR)
        if label:
            ax.text((x1 + x2) / 2, y1 + 0.25, label, ha="center", va="bottom", **lbl_kw)
    else:
        # L-shape: down from source center to target y, then left to target right edge
        ax.plot([x1, x1, rx], [y1 - sh, ry, ry],
                color=CLR, lw=LW, zorder=2, solid_capstyle="round")
        _arrowhead(ax, rx, ry, direction="left", color=CLR)
        if label:
            ax.text((x1 + rx) / 2, ry + 0.22, label, ha="center", va="bottom", **lbl_kw)


def _mermaid_ink_png(mermaid_code: str) -> bytes:
    """
    Fetch PNG from mermaid.ink public API (no local browser needed).
    Returns empty bytes on any failure.
    """
    import base64, urllib.request, urllib.error
    try:
        encoded = base64.urlsafe_b64encode(mermaid_code.encode("utf-8")).decode("ascii")
        url = f"https://mermaid.ink/img/{encoded}?bgColor=ffffff"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.read()
    except Exception:
        return b""


def _mermaid_playwright_png(mermaid_code: str, width: int = 1000, height: int = 900) -> bytes:
    """
    Render Mermaid code to PNG using Playwright + local CDN-served HTML.
    Returns empty bytes if Playwright is unavailable or rendering fails.
    """
    import os as _os, sys as _sys, tempfile as _tmp
    _tools_dir = _os.path.dirname(_os.path.abspath(__file__))
    if _tools_dir not in _sys.path:
        _sys.path.insert(0, _tools_dir)
    try:
        from flowchart_renderer import render_mermaid_from_code
        from playwright.sync_api import sync_playwright

        html = render_mermaid_from_code(mermaid_code, "", height=height)
        with _tmp.NamedTemporaryFile(suffix=".html", delete=False, mode="w", encoding="utf-8") as f:
            f.write(html)
            tmp_path = f.name

        png_bytes = b""
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": width, "height": height})
            page.goto(f"file:///{tmp_path.replace(chr(92), '/')}")
            try:
                page.wait_for_selector("#diagram svg", timeout=15000)
                page.wait_for_timeout(500)
            except Exception:
                pass
            # Auto-detect real SVG dimensions and expand viewport
            try:
                svg_dims = page.evaluate(
                    "() => { const s = document.querySelector('#diagram svg'); "
                    "if (!s) return {w:0,h:0}; "
                    "const r = s.getBoundingClientRect(); "
                    "return {w: Math.ceil(r.width)+80, h: Math.ceil(r.height)+80}; }"
                )
                new_w = max(width,  svg_dims.get("w", width))
                new_h = max(height, svg_dims.get("h", height))
                if new_w != width or new_h != height:
                    page.set_viewport_size({"width": new_w, "height": new_h})
                    page.wait_for_timeout(300)
            except Exception:
                pass
            # Only screenshot if the SVG actually rendered
            svg_found = page.query_selector("#diagram svg")
            if svg_found:
                diagram_el = page.query_selector("#diagram")
                png_bytes = diagram_el.screenshot() if diagram_el else page.screenshot()
            browser.close()

        _os.unlink(tmp_path)
        return png_bytes

    except Exception:
        return b""


def _mermaid_to_png_bytes(mermaid_code: str, width: int = 1000, height: int = 900) -> bytes:
    """
    Render Mermaid code to PNG bytes.
    Priority: 1. Playwright (local, best quality)  2. mermaid.ink API (fallback)
    Returns empty bytes if both fail.
    """
    png = _mermaid_playwright_png(mermaid_code, width, height)
    if png:
        return png
    # Fallback: public mermaid.ink API
    return _mermaid_ink_png(mermaid_code)


def _legacy_to_diagram_spec(diagram_data: dict) -> dict:
    """
    Convert legacy diagram format ({nodes:[{id,type,label}], edges:[{from,to,label}]})
    to the v3 diagram_spec format used by flowchart_tool (matplotlib).

    Auto-layout: vertical chain. Decisions create branches col 0 / col 1.
    """
    legacy_nodes = diagram_data.get("nodes", [])
    legacy_edges = diagram_data.get("edges", [])
    if not legacy_nodes:
        return {}

    SHAPE_BY_TYPE = {
        "start":    "oval",
        "end":      "oval",
        "process":  "rect",
        "decision": "diamond",
        "diamond":  "diamond",
        "data":     "parallelogram",
    }
    # Style minimaliste Entreprise Demo : tout en blanc avec bordure noire fine
    DEFAULT_FILL   = "#FFFFFF"
    DEFAULT_STROKE = "#000000"
    DEFAULT_TEXT   = "#000000"

    # Topological position : map id → (col, row). Default vertical chain.
    pos: dict[str, tuple[float, float]] = {}
    incoming: dict[str, list[str]] = {n.get("id"): [] for n in legacy_nodes}
    outgoing: dict[str, list[str]] = {n.get("id"): [] for n in legacy_nodes}
    for e in legacy_edges:
        src = e.get("from") or e.get("src")
        dst = e.get("to")   or e.get("dst")
        if src in incoming and dst in incoming:
            outgoing[src].append(dst)
            incoming[dst].append(src)

    # Order : start node first, others by topological scan
    start_ids = [n["id"] for n in legacy_nodes if n.get("type") == "start"]
    if not start_ids:
        # heuristic : node with no incoming edges
        start_ids = [nid for nid, inc in incoming.items() if not inc] or [legacy_nodes[0]["id"]]

    visited: set[str] = set()
    order: list[str] = []
    stack = list(start_ids)
    while stack:
        nid = stack.pop(0)
        if nid in visited:
            continue
        visited.add(nid)
        order.append(nid)
        for child in outgoing.get(nid, []):
            if child not in visited:
                stack.append(child)
    # Add any orphan nodes
    for n in legacy_nodes:
        if n["id"] not in visited:
            order.append(n["id"])

    # Place nodes : decisions and their NO branch get col=1, the rest col=0
    no_branch_ids: set[str] = set()
    for e in legacy_edges:
        if (e.get("label", "") or "").lower().startswith(("non", "no", "n", "ko", "rejet")):
            tgt = e.get("to") or e.get("dst")
            if tgt:
                no_branch_ids.add(tgt)

    nodes_spec: list[dict] = []
    for i, nid in enumerate(order):
        legacy = next((n for n in legacy_nodes if n.get("id") == nid), None)
        if not legacy:
            continue
        ntype  = (legacy.get("type") or "process").lower()
        shape  = SHAPE_BY_TYPE.get(ntype, "rect")
        col    = 1 if nid in no_branch_ids else 0
        row    = i
        node = {
            "id":         nid,
            "label":      legacy.get("label", nid),
            "shape":      shape,
            "col":        col,
            "row":        row,
            "fill":       DEFAULT_FILL,
            "stroke":     DEFAULT_STROKE,
            "text_color": DEFAULT_TEXT,
        }
        if shape == "oval":
            node["w_frac"] = 0.45
            node["h_frac"] = 0.42
        elif shape == "diamond":
            node["w_frac"] = 0.60
            node["h_frac"] = 0.65
        nodes_spec.append(node)

    edges_spec = []
    for e in legacy_edges:
        src = e.get("from") or e.get("src")
        dst = e.get("to")   or e.get("dst")
        if not src or not dst:
            continue
        spec_e = {"src": src, "dst": dst, "color": DEFAULT_STROKE}
        if e.get("label"):
            spec_e["label"] = e["label"]
        src_col = next((n["col"] for n in nodes_spec if n["id"] == src), 0)
        dst_col = next((n["col"] for n in nodes_spec if n["id"] == dst), 0)
        if src_col != dst_col:
            spec_e["exit_dir"]  = "right" if dst_col > src_col else "left"
            spec_e["enter_dir"] = "left"  if dst_col > src_col else "right"
        edges_spec.append(spec_e)

    return {
        "title":      diagram_data.get("title", ""),
        "swimlanes":  [],
        "nodes":      nodes_spec,
        "edges":      edges_spec,
        "col_width":   2.5,
        "row_height":  1.0,
        "dpi":         150,
        "stroke_width": 0.9,
        "outer_border": True,
    }


def _generate_diagram_description(diagram_data: dict) -> str:
    """Fallback : produire une description courte à partir du diagram_spec."""
    spec = diagram_data.get("diagram_spec") or {}
    swimlanes = spec.get("swimlanes", [])
    nodes     = spec.get("nodes", [])
    edges     = spec.get("edges", [])
    if not nodes:
        return ""
    actors = ", ".join(s.get("label", "") for s in swimlanes if s.get("label"))
    n_steps = sum(1 for n in nodes if n.get("shape") in (None, "rect", "process", "subprocess"))
    n_dec   = sum(1 for n in nodes if n.get("shape") == "diamond")
    parts = []
    if actors:
        parts.append(f"Le processus implique les acteurs suivants : {actors}.")
    parts.append(f"Il comporte {n_steps} étape(s) et {n_dec} point(s) de décision.")
    if n_dec > 0:
        parts.append("Les décisions conditionnent l'enchaînement entre les étapes (validations, vérifications, conformité).")
    parts.append("Le déroulement complet est détaillé dans les sous-sections suivantes.")
    return " ".join(parts)


def _add_diagram(doc, diagram_data):
    """
    Embed a diagram as PNG in the DOCX.
    Priority:
      1. diagram_spec  → render via tools.flowchart_tool (matplotlib — best quality)
      2. mermaid_code  → render via Playwright (sequence diagrams, gantt, etc.)
      3. nodes/edges   → render via legacy flowchart_renderer
      4. Text fallback
    """
    import io as _io, os as _os, sys as _sys, logging as _log

    title_txt    = diagram_data.get("title", diagram_data.get("titre", "Diagramme"))
    diagram_spec = diagram_data.get("diagram_spec")
    mermaid_code = diagram_data.get("mermaid_code", "")
    nodes        = diagram_data.get("nodes", [])

    # ── AUTO-CONVERT legacy {nodes, edges} → diagram_spec (matplotlib v3) ──
    # The agent sometimes still emits the legacy format. Convert it
    # transparently so we always render with the high-quality flowchart_tool.
    if not diagram_spec and nodes:
        try:
            diagram_spec = _legacy_to_diagram_spec(diagram_data)
        except Exception as exc:
            _log.warning(f"[docx_builder] legacy→spec conversion failed for '{title_txt}': {exc}")
            diagram_spec = None

    png_bytes = b""

    # ── 1. Matplotlib flowchart_tool (swimlane / flowchart) ───────────────
    if diagram_spec and isinstance(diagram_spec, dict):
        try:
            from tools.flowchart_tool import render_spec_to_bytes
            png_bytes = render_spec_to_bytes(diagram_spec) or b""
            if not png_bytes:
                _log.warning(f"[docx_builder] flowchart_tool returned empty bytes for '{title_txt}'")
        except Exception as exc:
            _log.warning(f"[docx_builder] flowchart_tool failed for '{title_txt}': {exc}")

    # ── 2. Mermaid via Playwright (sequence, gantt, etc.) ─────────────────
    if not png_bytes and mermaid_code:
        try:
            png_bytes = _mermaid_to_png_bytes(mermaid_code)
            if not png_bytes:
                _log.warning(f"[docx_builder] Mermaid rendering returned empty bytes for '{title_txt}'")
        except Exception as exc:
            _log.warning(f"[docx_builder] Mermaid rendering failed for '{title_txt}': {exc}")

    # ── 3. Legacy renderer (last-resort safety net) ───────────────────────
    if not png_bytes and nodes:
        try:
            _tools_dir = _os.path.dirname(_os.path.abspath(__file__))
            if _tools_dir not in _sys.path:
                _sys.path.insert(0, _tools_dir)
            from flowchart_renderer import render_png
            png_bytes = render_png(diagram_data) or b""
        except Exception:
            pass

    if png_bytes:
        try:
            doc.add_picture(_io.BytesIO(png_bytes), width=Cm(14))
            doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER

            # ── Caption sous le diagramme ──
            caption = diagram_data.get("caption") or f"Figure : {title_txt}"
            cap_p = doc.add_paragraph()
            cap_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            cap_run = cap_p.add_run(caption)
            cap_run.italic = True
            cap_run.font.size = Pt(9)
            cap_run.font.color.rgb = RGBColor(0x60, 0x60, 0x60)

            # ── Paragraphe explicatif (description) après le diagramme ──
            #    L'agent (SECTION_WRITER) doit fournir 'description' dans diagram_data.
            #    Sinon, on génère une description par défaut à partir des nœuds.
            description = (diagram_data.get("description") or "").strip()
            if not description:
                description = _generate_diagram_description(diagram_data)

            if description:
                _add_bold_label(doc, "Description du processus :")
                _add_body(doc, description)
            doc.add_paragraph()
            return
        except Exception as exc:
            _log.warning(f"[docx_builder] add_picture failed for '{title_txt}': {exc}")

    # ── 4. Text fallback ───────────────────────────────────────────────────
    _log.warning(f"[docx_builder] Using text fallback for diagram '{title_txt}'")
    _add_bold_label(doc, f"Diagramme : {title_txt}")
    if diagram_spec:
        for node in diagram_spec.get("nodes", []):
            lbl = node.get("label", node.get("id", "?")).replace("\\n", " — ")
            shape = node.get("shape", "rect")
            prefix = "◇" if shape == "diamond" else "●" if shape == "oval" else "□"
            _add_body(doc, f"  {prefix} {lbl}")
    for node in nodes:
        lbl = node.get("label", node.get("id", "?")).replace("\\n", " — ")
        ntype = node.get("type", "process")
        prefix = "◇" if ntype == "decision" else "●" if ntype == "end" else "□"
        _add_body(doc, f"  {prefix} {lbl}")


def _embed_page_image(doc, image_b64: str, width_cm: float = 16.0):
    """Embed a base64-encoded PNG as a picture in the document."""
    import base64
    import io
    try:
        img_bytes = base64.b64decode(image_b64)
        doc.add_picture(io.BytesIO(img_bytes), width=Cm(width_cm))
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        doc.add_paragraph()
    except Exception:
        pass


def _section_depth(titre: str) -> int:
    """
    Detect section heading depth from the title numbering.
    "6. DEVELOPPEMENT"  → depth 1 (one number)
    "6.1. DETECTION..."  → depth 2 (two numbers)
    "6.1.1 ..."          → depth 3
    Unnumbered titles    → depth 1
    """
    m = re.match(r'^(\d+(?:\.\d+)*)', titre)
    if m:
        return len(m.group(1).split('.'))
    return 1


def _render_section(doc, section_data, section_number):
    """Render a single section from its JSON data."""
    data = section_data
    titre = data.get("titre", f"Section {section_number}")

    # Choose heading level based on section depth (e.g. 6.1 = Heading 2)
    depth = _section_depth(titre)
    if depth >= 2:
        _add_heading2(doc, titre)
    elif re.match(r'^\d+[\.\s]', titre):
        _add_heading1(doc, titre)
    else:
        _add_heading1(doc, f"{section_number}. {titre}")

    # ── Special renderers for docs_reference and annexes ──────────────
    titre_up = titre.upper()
    is_docs_ref = re.search(r'DOCUMENTS?\s+DE\s+R[EÉ]F[EÉ]RENCE', titre_up)
    is_annexes  = re.search(r'^[\d.]*\s*ANNEXES?$', titre_up.strip())

    if is_docs_ref:
        if data.get("description"):
            _add_body(doc, data["description"])
        _render_docs_ref(doc, data)
        return

    if is_annexes:
        if data.get("description"):
            _add_body(doc, data["description"])
        _render_annexes(doc, data)
        return

    # Section description
    if data.get("description"):
        _add_body(doc, data["description"])

    # ── Faithful page images (exact copy of complex PDF diagrams) ──────────
    # These take priority over reconstructed JSON diagrams.
    diagram_pages = data.get("diagram_pages", [])
    if diagram_pages:
        for dp in diagram_pages:
            if dp.get("image_b64"):
                _embed_page_image(doc, dp["image_b64"], width_cm=16.0)
    else:
        # ── Reconstructed JSON diagrams (fallback / new diagrams) ──────────
        for diag in data.get("diagrams", []):
            _add_diagram(doc, diag)
    
    # Tables at section level
    for tbl in data.get("tables", []):
        _add_table(doc, tbl)

    # Sub-sections — skip if dedicated child sections exist (they render separately)
    if data.get("_has_dedicated_children"):
        return

    for ss in data.get("sous_sections", []):
        if ss.get("titre"):
            _add_heading2(doc, ss["titre"])
        if ss.get("description"):
            _add_body(doc, ss["description"])
        for item in ss.get("items", []):
            _add_bullet(doc, item)
        # Faithful page images in sub-sections
        if ss.get("diagram_pages"):
            for dp in ss["diagram_pages"]:
                if dp.get("image_b64"):
                    _embed_page_image(doc, dp["image_b64"], width_cm=15.0)
        else:
            # JSON diagrams in sub-sections
            for diag in ss.get("diagrams", []):
                _add_diagram(doc, diag)
        # Tables in sub-sections
        for tbl in ss.get("tables", []):
            _add_table(doc, tbl)
        # Deep sub-sub-sections (6.1.1, 6.1.2, ...)
        for sss in ss.get("sous_sections", []):
            if sss.get("titre"):
                p = doc.add_paragraph()
                p.paragraph_format.space_before = Pt(8)
                p.paragraph_format.space_after = Pt(3)
                _fmt_run(p, sss["titre"], bold=True, size=Pt(11))
            if sss.get("description"):
                _add_body(doc, sss["description"])
            for item in sss.get("items", []):
                _add_bullet(doc, item)
            for tbl in sss.get("tables", []):
                _add_table(doc, tbl)
    
    # Jalons (for processus sections)
    for jalon in data.get("jalons", []):
        _add_heading2(doc, jalon.get("titre", "JALON"))
        
        # Entrées
        if jalon.get("entrees"):
            _add_bold_label(doc, "Entrées :")
            for e in jalon["entrees"]:
                _add_bullet(doc, e)
        
        # Description
        if jalon.get("description_text"):
            _add_bold_label(doc, "Description :")
            _add_body(doc, jalon["description_text"])
        elif jalon.get("etapes"):
            _add_bold_label(doc, "Description :")
        
        # Étapes
        for etape in jalon.get("etapes", []):
            _add_etape_title(doc, etape.get("titre", "Étape"))
            if etape.get("description"):
                _add_body(doc, etape["description"])
            for item in etape.get("items", []):
                _add_bullet(doc, item)
            # Tables in étapes
            for tbl in etape.get("tables", []):
                _add_table(doc, tbl)
        
        # Sorties
        if jalon.get("sorties"):
            _add_bold_label(doc, "Sorties :")
            for s in jalon["sorties"]:
                _add_bullet(doc, s)


def _add_header_with_logo(doc, procedure_title, logo_path=None):
    """
    Add header matching Entreprise Demo reference:
    - Left: logo
    - Centre/Right: procedure title in orange
    """
    section = doc.sections[0]
    header = section.header
    header.is_linked_to_previous = False

    p = header.paragraphs[0] if header.paragraphs else header.add_paragraph()
    p.clear()  # Remove any existing content

    # Logo on the left
    if logo_path and os.path.exists(logo_path):
        run = p.add_run()
        run.add_picture(logo_path, width=Cm(2.5))
        p.add_run("\t")

    # Procedure title in orange (matches reference style)
    _fmt_run(
        p, f"Procédure {procedure_title}",
        font=FONT_HEADING, size=Pt(10), bold=False, color=ORANGE_BRAND
    )

    # Bottom border under header (thin grey line)
    pPr = p._p.get_or_add_pPr()
    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'<w:bottom w:val="single" w:sz="4" w:space="1" w:color="{ORANGE_GREY}"/>'
        f'</w:pBdr>'
    )
    existing = pPr.find(qn('w:pBdr'))
    if existing is not None:
        pPr.remove(existing)
    pPr.append(pBdr)


def _add_footer(doc):
    """
    Add a generic internal-use footer.
    Right side: page number
    """
    section = doc.sections[0]
    footer = section.footer
    footer.is_linked_to_previous = False

    # Clear existing paragraphs
    for p in footer.paragraphs:
        p.clear()

    p = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # Top border above footer
    pPr = p._p.get_or_add_pPr()
    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="4" w:space="1" w:color="{ORANGE_GREY}"/>'
        f'</w:pBdr>'
    )
    pPr.append(pBdr)

    # Line 1: bold copyright notice
    _fmt_run(p, FOOTER_LINE1, font=FONT_HEADING, size=Pt(7), bold=True, color=ORANGE_GREY)
    p.add_run("\n")
    # Line 2: normal copyright notice
    _fmt_run(p, FOOTER_LINE2, font=FONT_HEADING, size=Pt(7), bold=False, color=ORANGE_GREY)

    # Page number on right (via tab + field)
    p.add_run("\t")
    run_pg = p.add_run()
    fld1 = parse_xml(f'<w:fldChar {nsdecls("w")} w:fldCharType="begin"/>')
    run_pg._element.append(fld1)
    run_txt = p.add_run()
    instr = parse_xml(f'<w:instrText {nsdecls("w")} xml:space="preserve"> PAGE </w:instrText>')
    run_txt._element.append(instr)
    run_end = p.add_run()
    fld2 = parse_xml(f'<w:fldChar {nsdecls("w")} w:fldCharType="end"/>')
    run_end._element.append(fld2)


def _derive_sec_num(section_id: str) -> str:
    """
    Derive section number from section_id (filename without .json).
    s01_introduction  → "1"
    s06_1_referencement → "6.1"
    s06_2_circuit     → "6.2"
    Returns "" if pattern not recognized.
    """
    s = section_id.lstrip("s")
    parts = s.split("_")
    try:
        main = int(parts[0])
        if len(parts) > 1:
            try:
                sub = int(parts[1])
                return f"{main}.{sub}"
            except ValueError:
                pass
        return str(main)
    except (ValueError, IndexError):
        return ""


def _normalize_titre(titre: str, section_id: str) -> str:
    """Prepend derived section number to titre if it doesn't already start with one."""
    if re.match(r"^\d+[\.\s]", titre):
        return titre
    num = _derive_sec_num(section_id)
    return f"{num}. {titre}" if num else titre


def build_docx(sections_ordered: list[tuple[str, dict]], metadata: dict, output_path: str,
               logo_path: str = None) -> str:
    """
    Build the final DOCX document.

    Args:
        sections_ordered: List of (section_id, section_data) tuples, in order.
        metadata: Dict with procedure metadata.
        output_path: Path for the output DOCX file.
        logo_path: Optional path to the header logo image.

    Returns:
        Path to the generated DOCX file.
    """
    doc = Document()

    # ── Page setup ──
    section = doc.sections[0]
    section.page_width = Cm(21)     # A4
    section.page_height = Cm(29.7)
    section.top_margin = Cm(1.8)
    section.bottom_margin = Cm(2.5)
    section.left_margin = Cm(2.7)
    section.right_margin = Cm(2.2)

    # ── Default font ──
    style = doc.styles['Normal']
    font = style.font
    font.name = FONT_BODY
    font.size = Pt(11)

    # ── Header & Footer ──
    proc_name = metadata.get("processus_nom", "Procédure")
    _add_header_with_logo(doc, proc_name, logo_path)
    _add_footer(doc)

    # Normalize titres: derive section numbers from section_ids where missing
    for sid, sdata in sections_ordered:
        raw_titre = sdata.get("titre", sid)
        if raw_titre:
            sdata["titre"] = _normalize_titre(raw_titre, sid)

    # ── Detect parent wrapper sections (e.g. s08_developpement) that have
    # dedicated child files (e.g. s08_1_detection, s08_3_diagnostic).
    # When children exist, skip the parent's own sous_sections to avoid
    # duplicating content — the children render at Heading 2 level instead.
    _child_re = re.compile(r'^(s\d+)_\d+_')
    all_ids = {sid for sid, _ in sections_ordered}
    parents_with_children: set = set()
    for sid in all_ids:
        m = _child_re.match(sid)
        if m:
            prefix = m.group(1)          # e.g. 's08'
            for other in all_ids:
                if other != sid and other.startswith(prefix + '_') and not _child_re.match(other):
                    parents_with_children.add(other)

    for sid, sdata in sections_ordered:
        if sid in parents_with_children:
            sdata['_has_dedicated_children'] = True

    # ── Auto-repair child sections with wrong titles ───────────────────────
    # When a child section (s08_6_*) has the same titre as its parent
    # (LLM mistake: copied parent title instead of sub-section title),
    # promote the first sous_section's titre to fix it.
    parent_titres = {
        sdata.get('titre', '')
        for sid, sdata in sections_ordered
        if sid in parents_with_children
    }
    for sid, sdata in sections_ordered:
        if not _child_re.match(sid):
            continue
        titre = sdata.get('titre', '')
        if titre in parent_titres:
            ss_list = sdata.get('sous_sections', [])
            for i_ss, ss in enumerate(ss_list):
                ss_t = ss.get('titre', '')
                if re.match(r'^\d+\.\d+', ss_t):
                    sdata['titre'] = ss_t
                    sdata['description'] = ss.get('description', sdata.get('description', ''))
                    sdata['sous_sections'] = ss.get('sous_sections', [])
                    break

    # Extract section titles for TOC — top-level only (depth 1), deduplicated
    seen_toc: set = set()
    toc_titles = []
    for _, sdata in sections_ordered:
        t = sdata.get('titre', '')
        if t and _section_depth(t) == 1 and t not in seen_toc:
            toc_titles.append(t)
            seen_toc.add(t)

    # ── Cover page ──
    _build_cover_page(doc, metadata, section_titles=toc_titles)

    # ── Render each section (skip sommaire — already in cover page) ──
    for i, (section_id, section_data) in enumerate(sections_ordered, start=1):
        titre_up = section_data.get("titre", "").strip().upper()
        if titre_up == "SOMMAIRE" or re.match(r'^S?02[_\s]', section_id, re.IGNORECASE):
            continue
        _render_section(doc, section_data, i)

    # ── Save ──
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    doc.save(output_path)
    return output_path


def _section_file_sort_key(section_id: str):
    """
    Sort key for workspace JSON files.
    Puts parent sections (s08_developpement) before child sections (s08_1_detection).
    Also sorts child sub-numbers numerically (s08_10 comes after s08_9).
    """
    parts = section_id.split('_')
    try:
        main = int(parts[0].lstrip('s'))
    except (ValueError, IndexError):
        return (999, -1, 0, section_id)
    if len(parts) == 1:
        return (main, -1, 0, section_id)
    # Check if second part is a digit (child section like s08_1_detection)
    if parts[1].isdigit():
        sub = int(parts[1])
        return (main, sub, 1, section_id)   # sub > -1, so children come after parent
    # Non-digit second part = parent wrapper (like s08_developpement) → sort before children
    return (main, -1, 0, section_id)


def build_from_workspace(workspace_dir: str, metadata: dict, output_path: str,
                         logo_path: str = None) -> str:
    """
    Build DOCX from workspace directory.
    Reads all section JSON files, sorts parents before children, assembles DOCX.
    """
    raw_sections = []
    for fname in os.listdir(workspace_dir):
        if fname.endswith(".json"):
            fpath = os.path.join(workspace_dir, fname)
            with open(fpath, "r", encoding="utf-8") as f:
                section_id = fname.replace(".json", "")
                data = json.load(f)
                if data.get("is_cover"):
                    continue
                raw_sections.append((section_id, data))

    # Sort: parents before children, children by numeric sub-index
    sections = sorted(raw_sections, key=lambda t: _section_file_sort_key(t[0]))

    return build_docx(sections, metadata, output_path, logo_path)
