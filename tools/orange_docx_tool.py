"""
Entreprise Demo DOCX Generator - Following Corporate Style Guidelines

Generates executive summary documents that strictly follow Entreprise Demo
corporate design standards matching the PPTX style guidelines.
"""

import os
import datetime
from docx import Document
from docx.shared import Pt, RGBColor, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement


def build_executive_summary_docx(
    summary: dict,
    metadata: dict,
    output_path: str,
    logo_path: str = None,
) -> str:
    """
    Generate a professional Word document following Entreprise Demo style guidelines.
    Creates content that matches the PPTX design standards.
    """
    
    doc = Document()
    
    # ── Page setup (A4, corporate margins) ──────────────────────
    section = doc.sections[0]
    section.page_height = Inches(11.69)  # A4
    section.page_width = Inches(8.27)
    section.top_margin = Inches(0.8)
    section.bottom_margin = Inches(0.8)
    section.left_margin = Inches(1.0)
    section.right_margin = Inches(1.0)
    
    # Entreprise Demo color palette (matching PPTX guidelines)
    ORANGE = RGBColor(255, 121, 0)      # #FF7900
    BLACK = RGBColor(0, 0, 0)           # #000000
    MEDIUM_GREY = RGBColor(153, 153, 153) # #999999
    LIGHT_GREY = RGBColor(233, 236, 239) # #E9ECEF
    
    # ── Header Layout (matching PPTX structure) ─────────────────
    
    # Create header table for logo and date alignment
    header_table = doc.add_table(rows=1, cols=2)
    header_table.autofit = False
    header_table.columns[0].width = Inches(3.0)
    header_table.columns[1].width = Inches(3.27)
    
    # Logo cell (left)
    logo_cell = header_table.rows[0].cells[0]
    logo_para = logo_cell.paragraphs[0]
    
    if logo_path and os.path.exists(logo_path):
        try:
            logo_para.add_run().add_picture(logo_path, width=Inches(1.0))
        except Exception:
            # Fallback to text logo
            logo_run = logo_para.add_run("Procedure")
            logo_run.font.name = "Helvetica"
            logo_run.font.size = Pt(14)
            logo_run.font.bold = True
            logo_run.font.color.rgb = ORANGE
    else:
        # Text logo (corporate style)
        logo_run = logo_para.add_run("Procedure")
        logo_run.font.name = "Helvetica"
        logo_run.font.size = Pt(14)
        logo_run.font.bold = True
        logo_run.font.color.rgb = ORANGE
    
    # Date cell (right)
    date_cell = header_table.rows[0].cells[1]
    date_para = date_cell.paragraphs[0]
    date_para.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    date_run = date_para.add_run(f"📅 {datetime.datetime.now().strftime('%B %Y')}")
    date_run.font.name = "Helvetica"
    date_run.font.size = Pt(11)
    date_run.font.color.rgb = MEDIUM_GREY
    
    # ── Main Title (matching PPTX format) ───────────────────────
    
    title_para = doc.add_paragraph()
    title_para.alignment = WD_ALIGN_PARAGRAPH.LEFT
    
    # Build title with priority and department (per guidelines)
    criticite = summary.get("niveau_criticite", "Moyen")
    domaine = summary.get("domaine", metadata.get("processus_parent", "Commercial"))
    title_content = f"📄 Résumé Exécutif [{criticite}] {domaine}"
    
    title_run = title_para.add_run(title_content)
    title_run.font.name = "Helvetica"
    title_run.font.size = Pt(24)  # 20-24pt range (using 24 for DOCX)
    title_run.font.bold = True
    title_run.font.color.rgb = ORANGE
    
    # Add spacing after title
    doc.add_paragraph()
    
    # ── Content Sections (dense, corporate style) ───────────────
    
    # 1. Objet (if exists)
    if summary.get("objet"):
        objet_para = doc.add_paragraph()
        objet_run = objet_para.add_run(summary["objet"])
        objet_run.font.name = "Helvetica"
        objet_run.font.size = Pt(11)  # 9-11pt range
        objet_run.font.color.rgb = BLACK
        objet_para.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        
        # Minimal spacing (tight per guidelines)
        _add_minimal_spacing(doc)
    
    # 2. Synthèse
    if summary.get("resume_narratif"):
        _add_section_header(doc, "Synthèse", ORANGE)
        
        synth_para = doc.add_paragraph()
        synth_run = synth_para.add_run(summary["resume_narratif"])
        synth_run.font.name = "Helvetica"
        synth_run.font.size = Pt(11)
        synth_run.font.color.rgb = BLACK
        synth_para.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        
        _add_minimal_spacing(doc)
    
    # 3. Acteurs clés (compact bullet list)
    acteurs = summary.get("acteurs_cles", [])
    if acteurs:
        _add_section_header(doc, "Acteurs clés", ORANGE)
        
        for acteur in acteurs:
            role = acteur.get("role", "")
            resp = acteur.get("responsabilite", "")
            if role or resp:
                actor_para = doc.add_paragraph(style="List Bullet")
                actor_text = f"{role}: {resp}" if role and resp else f"{role or resp}"
                actor_run = actor_para.add_run(actor_text)
                actor_run.font.name = "Helvetica"
                actor_run.font.size = Pt(10)  # Compact bullet style
                actor_run.font.color.rgb = BLACK
        
        _add_minimal_spacing(doc)
    
    # 4. Points critiques
    points = summary.get("points_critiques", [])
    if points:
        _add_section_header(doc, "Points critiques", ORANGE)
        
        for point in points:
            point_para = doc.add_paragraph(style="List Bullet")
            point_run = point_para.add_run(point)
            point_run.font.name = "Helvetica"
            point_run.font.size = Pt(10)
            point_run.font.color.rgb = BLACK
        
        _add_minimal_spacing(doc)
    
    # 5. Bénéfices attendus
    benefices = summary.get("benefices_attendus", [])
    if benefices:
        _add_section_header(doc, "Bénéfices attendus", ORANGE)
        
        for benefice in benefices:
            benefit_para = doc.add_paragraph(style="List Bullet")
            benefit_run = benefit_para.add_run(benefice)
            benefit_run.font.name = "Helvetica"
            benefit_run.font.size = Pt(10)
            benefit_run.font.color.rgb = BLACK
        
        _add_minimal_spacing(doc)
    
    # 6. Indicateurs de performance (professional table)
    kpis = summary.get("indicateurs_performance", [])
    if kpis:
        _add_section_header(doc, "Indicateurs de performance", ORANGE)
        
        # Create table (header + data rows, 3 columns)
        table = doc.add_table(rows=1 + len(kpis), cols=3)
        table.style = "Light Grid Accent 1"
        
        # Set column widths
        table.columns[0].width = Inches(2.0)  # KPI name
        table.columns[1].width = Inches(3.0)  # Description
        table.columns[2].width = Inches(1.5)  # Target
        
        # Header row
        header_cells = table.rows[0].cells
        headers = ["KPI", "Description", "Cible"]
        
        for i, header_text in enumerate(headers):
            header_para = header_cells[i].paragraphs[0]
            header_run = header_para.add_run(header_text)
            header_run.font.name = "Helvetica"
            header_run.font.size = Pt(11)
            header_run.font.bold = True
            header_run.font.color.rgb = BLACK
            header_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
            
            # Header background (light grey)
            shading = OxmlElement("w:shd")
            shading.set(qn("w:fill"), "E9ECEF")  # Light grey
            header_cells[i]._element.get_or_add_tcPr().append(shading)
        
        # Data rows
        for i, kpi in enumerate(kpis, start=1):
            row_cells = table.rows[i].cells
            
            # KPI name
            kpi_para = row_cells[0].paragraphs[0]
            kpi_run = kpi_para.add_run(kpi.get("kpi", ""))
            kpi_run.font.name = "Helvetica"
            kpi_run.font.size = Pt(10)
            kpi_run.font.color.rgb = BLACK
            
            # Description
            desc_para = row_cells[1].paragraphs[0]
            desc_run = desc_para.add_run(kpi.get("description", ""))
            desc_run.font.name = "Helvetica"
            desc_run.font.size = Pt(10)
            desc_run.font.color.rgb = BLACK
            
            # Target
            target_para = row_cells[2].paragraphs[0]
            target_run = target_para.add_run(kpi.get("cible", "—"))
            target_run.font.name = "Helvetica"
            target_run.font.size = Pt(10)
            target_run.font.color.rgb = BLACK
            target_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        
        _add_minimal_spacing(doc)
    
    # 7. Mots-clés (inline separated keywords per guidelines)
    mots_cles = summary.get("mots_cles", [])
    if mots_cles:
        _add_section_header(doc, "Mots-clés", ORANGE)
        
        tags_para = doc.add_paragraph()
        tags_text = " • ".join(mots_cles)  # Inline separated per guidelines
        tags_run = tags_para.add_run(tags_text)
        tags_run.font.name = "Helvetica"
        tags_run.font.size = Pt(10)
        tags_run.font.color.rgb = BLACK
        
        _add_minimal_spacing(doc)
    
    # ── Workflow Section (text-based workflow) ──
    
    if acteurs:
        _add_section_header(doc, "💰 Flux de Validation", ORANGE)
        
        # Text-based workflow
        _add_text_workflow(doc, acteurs, BLACK, MEDIUM_GREY)
    
    # ── Footer (bottom center, small grey metadata per guidelines) ─
    
    doc.add_paragraph()  # Spacing before footer
    
    footer_para = doc.add_paragraph()
    footer_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    
    proc_code = metadata.get("code", "PR-DRAFT")
    proc_version = metadata.get("version", "1")
    footer_content = f"• {proc_code} V{proc_version}"
    
    footer_run = footer_para.add_run(footer_content)
    footer_run.font.name = "Helvetica"
    footer_run.font.size = Pt(9)  # 7-8pt range (using 9 for DOCX readability)
    footer_run.font.color.rgb = MEDIUM_GREY
    footer_run.font.italic = True
    
    # ── Save ─────────────────────────────────────────────────────
    output_dir = os.path.dirname(output_path)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
    
    doc.save(output_path)
    return output_path


def _add_section_header(doc, title: str, color: RGBColor):
    """Add a section header with Entreprise Demo styling."""
    
    para = doc.add_paragraph()
    run = para.add_run(title)
    run.font.name = "Helvetica"
    run.font.size = Pt(16)  # 14-16pt range (using 16 for DOCX)
    run.font.bold = True
    run.font.color.rgb = color
    
    # Add subtle underline (optional per guidelines)
    pPr = para._element.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")  # Thin line
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), "FF7900")  # Orange color
    pBdr.append(bottom)
    pPr.append(pBdr)


def _add_minimal_spacing(doc):
    """Add minimal spacing between sections (tight per guidelines)."""
    
    spacing_para = doc.add_paragraph()
    spacing_run = spacing_para.add_run("")
    spacing_run.font.size = Pt(3)  # Minimal spacing


def _add_text_workflow(doc, acteurs, BLACK, MEDIUM_GREY):
    """Add text-based workflow as fallback."""
    
    # Create workflow as structured text
    workflow_para = doc.add_paragraph()
    workflow_text = "↗ Début"
    
    for i, acteur in enumerate(acteurs[:3], 1):
        role = acteur.get("role", f"Acteur {i}")
        workflow_text += f" → ✓ {role}"
    
    workflow_text += " → ✔ Validé"
    
    workflow_run = workflow_para.add_run(workflow_text)
    workflow_run.font.name = "Helvetica"
    workflow_run.font.size = Pt(11)
    workflow_run.font.color.rgb = BLACK
    workflow_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    
    # Add workflow description
    desc_para = doc.add_paragraph()
    desc_text = "Processus de validation séquentiel impliquant les acteurs clés pour assurer la conformité et l'approbation."
    desc_run = desc_para.add_run(desc_text)
    desc_run.font.name = "Helvetica"
    desc_run.font.size = Pt(10)
    desc_run.font.color.rgb = MEDIUM_GREY
    desc_run.font.italic = True
    desc_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
