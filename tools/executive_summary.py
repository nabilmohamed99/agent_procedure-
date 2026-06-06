"""
executive_summary.py — Executive Summary generator tool for ProcGen.

Generates:
- Executive summary JSON
- Professional DOCX
- Professional PPTX

═══════════════════════════════════════════════════════════
DEPENDENCIES  (install separately)
═══════════════════════════════════════════════════════════

Python packages:
    pip install python-docx python-pptx

═══════════════════════════════════════════════════════════
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from tools.file_tools import WORKSPACE_DIR


# ─────────────────────────────────────────────────────────────
# LOAD PROCEDURE SECTIONS
# ─────────────────────────────────────────────────────────────

def load_procedure_sections() -> list[dict]:

    sections = []

    for fname in sorted(os.listdir(WORKSPACE_DIR)):

        if not fname.endswith(".json"):
            continue

        if fname == "executive_summary.json":
            continue

        section_id = fname.replace(".json", "")
        fpath = os.path.join(WORKSPACE_DIR, fname)

        try:
            with open(fpath, "r", encoding="utf-8") as f:
                content = json.load(f)

            sections.append({
                "section_id": section_id,
                "content": content,
            })

        except Exception:
            continue

    return sections


# ─────────────────────────────────────────────────────────────
# BUILD SUMMARY INPUT TEXT
# ─────────────────────────────────────────────────────────────

def build_procedure_text_for_summary(
    sections: list[dict],
    max_chars: int = 20000,
) -> str:

    parts = []
    total = 0

    for sec in sections:

        sid = sec["section_id"]
        content = sec["content"]
        title = content.get("titre", sid)
        block = f"\n## {title}\n"
        desc = content.get("description", "")

        if desc:
            block += f"{desc}\n"

        for sub in content.get("sous_sections", []):
            sub_title = sub.get("titre", "")
            sub_desc = sub.get("description", "")

            if sub_title:
                block += f"\n### {sub_title}\n"

            if sub_desc:
                block += f"{sub_desc}\n"

            for item in sub.get("items", []):
                block += f"- {item}\n"

        for jalon in content.get("jalons", []):
            j_title = jalon.get("titre", "")

            if j_title:
                block += f"\n### {j_title}\n"

            for step in jalon.get("etapes", []):
                s_title = step.get("titre", "")
                s_desc = step.get("description", "")

                if s_title:
                    block += f"- {s_title}"

                    if s_desc:
                        block += f": {s_desc}"

                    block += "\n"

        remaining = max_chars - total

        if len(block) > remaining:
            block = block[:remaining] + "\n[... tronqué]"
            parts.append(block)
            break

        parts.append(block)
        total += len(block)

    return "\n".join(parts)


# ─────────────────────────────────────────────────────────────
# GENERATE EXEC SUMMARY
# ─────────────────────────────────────────────────────────────

def generate_executive_summary(
    llm,
    procedure_text: str,
    metadata: dict,
    prompt: str,
) -> dict:

    from langchain_core.messages import SystemMessage, HumanMessage

    proc_name = metadata.get("processus_nom", "Procédure")
    proc_code = metadata.get("code", "PR-DRAFT")
    proc_version = metadata.get("version", "1")
    proc_date = metadata.get("date_vigueur", "")
    proc_parent = metadata.get("processus_parent", "")

    user_content = (
        f"**Procédure :** {proc_name}\n"
        f"**Code :** {proc_code} — Version {proc_version}"
        + (f" — Date : {proc_date}" if proc_date else "")
        + (f"\n**Domaine :** {proc_parent}" if proc_parent else "")
        + f"\n\n---\n\n{procedure_text}"
    )

    messages = [
        SystemMessage(content=prompt),
        HumanMessage(content=user_content),
    ]

    response = llm.invoke(messages)

    return response.content


# ─────────────────────────────────────────────────────────────
# SAVE SUMMARY
# ─────────────────────────────────────────────────────────────

def save_executive_summary(summary: dict) -> str:

    fpath = os.path.join(WORKSPACE_DIR, "executive_summary.json")

    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    return fpath


# ─────────────────────────────────────────────────────────────
# DOCX SECTION HEADER
# ─────────────────────────────────────────────────────────────

def _add_section_header(doc, title: str, color) -> None:

    from docx.shared import Pt
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement

    para = doc.add_paragraph()
    run = para.add_run(title)
    run.font.size = Pt(16)
    run.font.bold = True
    run.font.color.rgb = color

    pPr = para._element.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "12")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), "FF7900")
    pBdr.append(bottom)
    pPr.append(pBdr)


# ─────────────────────────────────────────────────────────────
# DOCX GENERATION
# ─────────────────────────────────────────────────────────────

def build_executive_summary_docx(
    summary: dict,
    metadata: dict,
    output_path: str,
    logo_path: str = None,
) -> str:

    from docx import Document
    from docx.shared import Pt, RGBColor, Inches
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    import datetime

    doc = Document()

    # ── Page setup ───────────────────────────────────────────

    sec = doc.sections[0]
    sec.page_height = Inches(11.69)          # A4
    sec.page_width = Inches(8.27)
    sec.top_margin = Inches(0.8)
    sec.bottom_margin = Inches(0.8)
    sec.left_margin = Inches(1.0)
    sec.right_margin = Inches(1.0)

    # ── Colours ──────────────────────────────────────────────

    ORANGE = RGBColor(255, 121, 0)
    GREY_500 = RGBColor(142, 142, 147)

    # ── Header: logo + date ──────────────────────────────────

    header_table = doc.add_table(rows=1, cols=2)

    logo_cell = header_table.rows[0].cells[0]
    logo_para = logo_cell.paragraphs[0]

    if logo_path and os.path.exists(logo_path):
        try:
            logo_para.add_run().add_picture(logo_path, width=Inches(1.2))
        except Exception:
            r = logo_para.add_run("Procedure")
            r.font.size = Pt(14)
            r.font.bold = True
            r.font.color.rgb = ORANGE
    else:
        r = logo_para.add_run("Procedure")
        r.font.size = Pt(14)
        r.font.bold = True
        r.font.color.rgb = ORANGE

    date_cell = header_table.rows[0].cells[1]
    date_para = date_cell.paragraphs[0]
    date_para.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    dr = date_para.add_run(datetime.datetime.now().strftime("%B %Y"))
    dr.font.size = Pt(11)
    dr.font.bold = True

    # ── Title ────────────────────────────────────────────────

    title_para = doc.add_paragraph()
    tr = title_para.add_run("Résumé Exécutif")
    tr.font.size = Pt(32)
    tr.font.bold = True
    tr.font.color.rgb = ORANGE

    doc.add_paragraph()

    # ── Intro ────────────────────────────────────────────────

    intro_text = summary.get("objet", "")
    perimetre = summary.get("perimetre", "")

    if perimetre:
        intro_text += f" {perimetre}"

    if intro_text:
        p = doc.add_paragraph(intro_text)
        p.style.font.size = Pt(11)

    # ── Acteurs clés ─────────────────────────────────────────

    acteurs = summary.get("acteurs_cles", [])

    if acteurs:
        _add_section_header(doc, "Acteurs Clés", ORANGE)

        table = doc.add_table(rows=1 + len(acteurs), cols=2)
        table.style = "Light Grid Accent 1"

        hdr = table.rows[0].cells
        hdr[0].text = "Rôle"
        hdr[1].text = "Responsabilité"

        for i, acteur in enumerate(acteurs, start=1):
            row = table.rows[i]
            row.cells[0].text = acteur.get("role", "")
            row.cells[1].text = acteur.get("responsabilite", "")

        doc.add_paragraph()

    # ── Points critiques ─────────────────────────────────────

    points = summary.get("points_critiques", [])

    if points:
        _add_section_header(doc, "Points Critiques", ORANGE)

        for point in points:
            doc.add_paragraph(point, style="List Bullet")

    # ── Bénéfices attendus ───────────────────────────────────

    benefices = summary.get("benefices_attendus", [])

    if benefices:
        _add_section_header(doc, "Bénéfices Attendus", ORANGE)

        for benefice in benefices:
            doc.add_paragraph(benefice, style="List Bullet")

    # ── KPI table ────────────────────────────────────────────

    kpis = summary.get("indicateurs_performance", [])

    if kpis:
        _add_section_header(doc, "Indicateurs de Performance", ORANGE)

        table = doc.add_table(rows=1 + len(kpis), cols=3)
        table.style = "Light Grid Accent 1"

        hdr = table.rows[0].cells
        hdr[0].text = "KPI"
        hdr[1].text = "Description"
        hdr[2].text = "Cible"

        for i, kpi in enumerate(kpis, start=1):
            row = table.rows[i]
            row.cells[0].text = kpi.get("kpi", "")
            row.cells[1].text = kpi.get("description", "")
            row.cells[2].text = kpi.get("cible", "")

    # ── Résumé narratif ──────────────────────────────────────

    narratif = summary.get("resume_narratif", "")

    if narratif:
        _add_section_header(doc, "Résumé Narratif", ORANGE)
        p = doc.add_paragraph(narratif)
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    # ── Footer ───────────────────────────────────────────────

    doc.add_paragraph()
    footer = doc.add_paragraph()
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER

    footer_text = (
        f"{metadata.get('processus_nom', '')} "
        f"{metadata.get('code', '')} "
        f"v{metadata.get('version', '')}"
    )

    fr = footer.add_run(footer_text)
    fr.font.size = Pt(9)
    fr.font.italic = True
    fr.font.color.rgb = GREY_500

    # ── Save ─────────────────────────────────────────────────

    output_dir = os.path.dirname(output_path)

    if output_dir:
        os.makedirs(output_dir, exist_ok=True)

    doc.save(output_path)

    return output_path




# ─────────────────────────────────────────────────────────────
# PPTX GENERATION
# ─────────────────────────────────────────────────────────────
# NOTE: PPTX generation is now handled by tools/orange_pptx_tool.py
# which supports multi-slide layouts with automatic overflow handling.
