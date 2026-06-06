"""
Entreprise Demo PPTX Generator - Strict 2 Slides Layout

SLIDE 1:
- Synthèse
- Acteurs clés
- Points critiques

SLIDE 2:
- Bénéfices attendus
- Mots-clés
- Indicateurs de performance

Follows Entreprise Demo corporate style guidelines.
"""

import os
import datetime

from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.enum.text import PP_ALIGN
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE


# ─────────────────────────────────────────────────────────────
# MAIN FUNCTION
# ─────────────────────────────────────────────────────────────

def build_executive_summary_pptx(
    summary: dict,
    metadata: dict,
    output_path: str,
    logo_path: str = None,
) -> str:
    """
    Generate a STRICT 2-slides executive summary PPTX.
    """

    prs = Presentation()

    # 16:9
    prs.slide_width = Inches(10)
    prs.slide_height = Inches(5.625)

    # ── Entreprise Demo palette ────────────────────────────────

    colors = {
        "ORANGE": RGBColor(255, 121, 0),
        "BLACK": RGBColor(0, 0, 0),
        "WHITE": RGBColor(255, 255, 255),
        "LIGHT_GREY": RGBColor(233, 236, 239),
        "MEDIUM_GREY": RGBColor(153, 153, 153),
        "BORDER_GREY": RGBColor(207, 207, 207),
        "BACKGROUND_GREY": RGBColor(243, 243, 243),
        "GREEN": RGBColor(34, 139, 34),
    }

    # ─────────────────────────────────────────────────────────
    # SLIDE 1
    # Synthèse + Acteurs + Points critiques
    # ─────────────────────────────────────────────────────────

    slide1 = _create_slide(
        prs,
        summary,
        metadata,
        logo_path,
        colors,
        slide_num=1,
    )

    content_x = Inches(0.3)
    content_y = Inches(0.75)
    content_width = Inches(6.7)
    content_height = Inches(4.1)

    textbox = slide1.shapes.add_textbox(
        content_x,
        content_y,
        content_width,
        content_height,
    )

    frame = textbox.text_frame
    frame.word_wrap = True

    synthese = summary.get("resume_narratif", "")
    acteurs = summary.get("acteurs_cles", [])
    points = summary.get("points_critiques", [])

    _add_slide1_content(
        frame,
        synthese,
        acteurs,
        points,
        colors,
    )

    _add_workflow_panel(slide1, acteurs, colors)

    _add_slide_footer(
        slide1,
        metadata,
        colors["MEDIUM_GREY"],
    )

    # ─────────────────────────────────────────────────────────
    # SLIDE 2
    # Bénéfices + mots-clés + KPI
    # ─────────────────────────────────────────────────────────

    slide2 = _create_slide(
        prs,
        summary,
        metadata,
        logo_path,
        colors,
        slide_num=2,
        custom_title="Bénéfices & Performance",
    )

    left_x = Inches(0.3)
    left_y = Inches(0.75)
    left_width = Inches(9.4)
    left_height = Inches(4.2)

    textbox2 = slide2.shapes.add_textbox(
        left_x,
        left_y,
        left_width,
        left_height,
    )

    frame2 = textbox2.text_frame
    frame2.word_wrap = True

    benefices = summary.get("benefices_attendus", [])
    mots_cles = summary.get("mots_cles", [])

    _add_slide2_left_content(
        frame2,
        benefices,
        mots_cles,
        colors,
    )

    # KPI TABLE RIGHT SIDE

    kpis = summary.get("indicateurs_performance", [])

    _add_kpi_table(
        slide2,
        kpis,
        Inches(0.3),
        Inches(2.8),
        Inches(9.4),
        colors,
    )

    _add_slide_footer(
        slide2,
        metadata,
        colors["MEDIUM_GREY"],
    )

    # ─────────────────────────────────────────────────────────
    # SAVE
    # ─────────────────────────────────────────────────────────

    output_dir = os.path.dirname(output_path)

    if output_dir:
        os.makedirs(output_dir, exist_ok=True)

    prs.save(output_path)

    return output_path


# ─────────────────────────────────────────────────────────────
# CREATE SLIDE
# ─────────────────────────────────────────────────────────────

def _create_slide(
    prs,
    summary,
    metadata,
    logo_path,
    colors,
    slide_num=1,
    custom_title=None,
):
    """
    Create styled slide.
    """

    slide_layout = prs.slide_layouts[6]

    slide = prs.slides.add_slide(slide_layout)

    # Background

    background = slide.background
    fill = background.fill
    fill.solid()
    fill.fore_color.rgb = colors["BACKGROUND_GREY"]

    _add_slide_header(
        slide,
        summary,
        metadata,
        logo_path,
        colors,
        slide_num,
        custom_title,
    )

    return slide


# ─────────────────────────────────────────────────────────────
# HEADER
# ─────────────────────────────────────────────────────────────

def _add_slide_header(
    slide,
    summary,
    metadata,
    logo_path,
    colors,
    slide_num=1,
    custom_title=None,
):

    ORANGE = colors["ORANGE"]
    MEDIUM_GREY = colors["MEDIUM_GREY"]

    # Logo

    if logo_path and os.path.exists(logo_path):

        try:
            slide.shapes.add_picture(
                logo_path,
                Inches(0.2),
                Inches(0.1),
                height=Inches(0.4),
            )

        except Exception:
            pass

    else:

        logo = slide.shapes.add_textbox(
            Inches(0.2),
            Inches(0.1),
            Inches(1.0),
            Inches(0.3),
        )

        logo_frame = logo.text_frame
        logo_frame.text = "Procedure"

        p = logo_frame.paragraphs[0]
        p.font.name = "Helvetica"
        p.font.size = Pt(10)
        p.font.bold = True
        p.font.color.rgb = ORANGE

    # Title

    title = slide.shapes.add_textbox(
        Inches(1.5),
        Inches(0.08),
        Inches(6.0),
        Inches(0.5),
    )

    title_frame = title.text_frame

    criticite = summary.get("niveau_criticite", "Moyen")
    domaine = summary.get(
        "domaine",
        metadata.get("processus_parent", "Commercial"),
    )

    if custom_title:
        title_text = f"📊 {custom_title}"

    else:
        title_text = f"📄 Résumé Exécutif [{criticite}] {domaine}"

    title_frame.text = title_text

    p = title_frame.paragraphs[0]
    p.font.name = "Helvetica"
    p.font.size = Pt(22)
    p.font.bold = True
    p.font.color.rgb = ORANGE

    # Date

    date_box = slide.shapes.add_textbox(
        Inches(7.7),
        Inches(0.12),
        Inches(1.9),
        Inches(0.3),
    )

    date_frame = date_box.text_frame
    date_frame.text = f"📅 {datetime.datetime.now().strftime('%b %Y')}"

    p = date_frame.paragraphs[0]
    p.font.name = "Helvetica"
    p.font.size = Pt(9)
    p.font.color.rgb = MEDIUM_GREY
    p.alignment = PP_ALIGN.RIGHT


# ─────────────────────────────────────────────────────────────
# SLIDE 1 CONTENT
# ─────────────────────────────────────────────────────────────

def _add_slide1_content(
    frame,
    synthese,
    acteurs,
    points,
    colors,
):

    ORANGE = colors["ORANGE"]
    BLACK = colors["BLACK"]

    # ── Synthèse ────────────────────────────────────────────

    title = frame.paragraphs[0]
    title.text = "Synthèse"

    title.font.name = "Helvetica"
    title.font.size = Pt(15)
    title.font.bold = True
    title.font.color.rgb = ORANGE

    content = frame.add_paragraph()
    content.text = synthese

    content.font.name = "Helvetica"
    content.font.size = Pt(11)
    content.font.color.rgb = BLACK

    # ── Spacing ─────────────────────────────────────────────

    space = frame.add_paragraph()
    space.text = ""
    space.font.size = Pt(4)

    # ── Acteurs ─────────────────────────────────────────────

    title = frame.add_paragraph()
    title.text = "Acteurs clés"

    title.font.name = "Helvetica"
    title.font.size = Pt(15)
    title.font.bold = True
    title.font.color.rgb = ORANGE

    for acteur in acteurs[:4]:

        role = acteur.get("role", "")
        resp = acteur.get("responsabilite", "")

        p = frame.add_paragraph()

        p.text = f"• {role}: {resp}"

        p.font.name = "Helvetica"
        p.font.size = Pt(11)
        p.font.color.rgb = BLACK

    # ── Spacing ─────────────────────────────────────────────

    space = frame.add_paragraph()
    space.text = ""
    space.font.size = Pt(4)

    # ── Points critiques ────────────────────────────────────

    title = frame.add_paragraph()
    title.text = "Points critiques"

    title.font.name = "Helvetica"
    title.font.size = Pt(15)
    title.font.bold = True
    title.font.color.rgb = ORANGE

    for point in points[:5]:

        p = frame.add_paragraph()

        p.text = f"• {point}"

        p.font.name = "Helvetica"
        p.font.size = Pt(11)
        p.font.color.rgb = BLACK


# ─────────────────────────────────────────────────────────────
# SLIDE 2 LEFT CONTENT
# ─────────────────────────────────────────────────────────────

def _add_slide2_left_content(
    frame,
    benefices,
    mots_cles,
    colors,
):

    ORANGE = colors["ORANGE"]
    BLACK = colors["BLACK"]

    # ── Benefits ────────────────────────────────────────────

    title = frame.paragraphs[0]
    title.text = "Bénéfices attendus"

    title.font.name = "Helvetica"
    title.font.size = Pt(15)
    title.font.bold = True
    title.font.color.rgb = ORANGE

    for benefice in benefices[:5]:

        p = frame.add_paragraph()

        p.text = f"• {benefice}"

        p.font.name = "Helvetica"
        p.font.size = Pt(11)
        p.font.color.rgb = BLACK

    # ── Spacing ─────────────────────────────────────────────

    space = frame.add_paragraph()
    space.text = ""
    space.font.size = Pt(4)

    # ── Keywords ────────────────────────────────────────────

    title = frame.add_paragraph()
    title.text = "Mots-clés"

    title.font.name = "Helvetica"
    title.font.size = Pt(15)
    title.font.bold = True
    title.font.color.rgb = ORANGE

    keywords = frame.add_paragraph()

    keywords.text = " • ".join(mots_cles)

    keywords.font.name = "Helvetica"
    keywords.font.size = Pt(11)
    keywords.font.color.rgb = BLACK


# ─────────────────────────────────────────────────────────────
# KPI TABLE
# ─────────────────────────────────────────────────────────────

def _add_kpi_table(
    slide,
    kpis,
    x,
    y,
    width,
    colors,
):

    ORANGE = colors["ORANGE"]
    BLACK = colors["BLACK"]
    LIGHT_GREY = colors["LIGHT_GREY"]

    # Title

    title_box = slide.shapes.add_textbox(
        x,
        y,
        width,
        Inches(0.3),
    )

    title_frame = title_box.text_frame
    title_frame.text = "Indicateurs de performance"

    p = title_frame.paragraphs[0]

    p.font.name = "Helvetica"
    p.font.size = Pt(14)
    p.font.bold = True
    p.font.color.rgb = ORANGE

    # Table

    table_y = y + Inches(0.45)

    rows = max(2, len(kpis) + 1)
    cols = 3

    table = slide.shapes.add_table(
        rows,
        cols,
        x,
        table_y,
        width,
        Inches(0.28 * rows),
    ).table

    # Column sizes

    table.columns[0].width = Inches(2.8)
    table.columns[1].width = Inches(4.8)
    table.columns[2].width = Inches(1.8)

    # Headers

    headers = ["KPI", "Description", "Cible"]

    for i, text in enumerate(headers):

        cell = table.rows[0].cells[i]

        cell.text = text

        cell.fill.solid()
        cell.fill.fore_color.rgb = LIGHT_GREY

        for paragraph in cell.text_frame.paragraphs:
            for run in paragraph.runs:

                run.font.name = "Helvetica"
                run.font.size = Pt(11)
                run.font.bold = True
                run.font.color.rgb = BLACK

    # KPI rows

    for i, kpi in enumerate(kpis[:5], start=1):

        table.rows[i].cells[0].text = kpi.get("kpi", "")
        table.rows[i].cells[1].text = kpi.get("description", "")
        table.rows[i].cells[2].text = kpi.get("cible", "—")

        for cell in table.rows[i].cells:

            for paragraph in cell.text_frame.paragraphs:
                for run in paragraph.runs:

                    run.font.name = "Helvetica"
                    run.font.size = Pt(11)
                    run.font.color.rgb = BLACK


# ─────────────────────────────────────────────────────────────
# WORKFLOW PANEL
# ─────────────────────────────────────────────────────────────

def _add_workflow_panel(
    slide,
    acteurs,
    colors,
):

    ORANGE = colors["ORANGE"]
    BLACK = colors["BLACK"]
    WHITE = colors["WHITE"]
    LIGHT_GREY = colors["LIGHT_GREY"]
    BORDER_GREY = colors["BORDER_GREY"]
    MEDIUM_GREY = colors["MEDIUM_GREY"]
    GREEN = colors["GREEN"]

    x = Inches(7.2)
    y = Inches(0.8)

    title = slide.shapes.add_textbox(
        x,
        y,
        Inches(2.4),
        Inches(0.3),
    )

    title_frame = title.text_frame
    title_frame.text = "🔄 Flux de Validation"

    p = title_frame.paragraphs[0]

    p.font.name = "Helvetica"
    p.font.size = Pt(13)
    p.font.bold = True
    p.font.color.rgb = ORANGE
    p.alignment = PP_ALIGN.CENTER

    current_y = y + Inches(0.5)

    step_height = Inches(0.35)
    spacing = Inches(0.45)

    # START

    _workflow_box(
        slide,
        "↗ Début",
        x + Inches(0.3),
        current_y,
        Inches(1.8),
        step_height,
        ORANGE,
        WHITE,
    )

    current_y += spacing

    # Actors

    for acteur in acteurs[:3]:

        role = acteur.get("role", "Acteur")

        _workflow_box(
            slide,
            f"✓ {role}",
            x + Inches(0.1),
            current_y,
            Inches(2.2),
            step_height,
            LIGHT_GREY,
            BLACK,
            border=BORDER_GREY,
        )

        # Connector

        connector = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE,
            x + Inches(1.15),
            current_y + step_height,
            Pt(1),
            Inches(0.12),
        )

        connector.fill.solid()
        connector.fill.fore_color.rgb = MEDIUM_GREY
        connector.line.fill.background()

        current_y += spacing

    # Final

    _workflow_box(
        slide,
        "✔ Validé",
        x + Inches(0.3),
        current_y,
        Inches(1.8),
        step_height,
        GREEN,
        WHITE,
    )


# ─────────────────────────────────────────────────────────────
# WORKFLOW BOX
# ─────────────────────────────────────────────────────────────

def _workflow_box(
    slide,
    text,
    x,
    y,
    width,
    height,
    fill_color,
    text_color,
    border=None,
):

    shape = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        x,
        y,
        width,
        height,
    )

    shape.fill.solid()
    shape.fill.fore_color.rgb = fill_color

    if border:
        shape.line.color.rgb = border
    else:
        shape.line.color.rgb = fill_color

    textbox = slide.shapes.add_textbox(
        x,
        y,
        width,
        height,
    )

    frame = textbox.text_frame
    frame.text = text

    p = frame.paragraphs[0]

    p.font.name = "Helvetica"
    p.font.size = Pt(8)
    p.font.bold = True
    p.font.color.rgb = text_color
    p.alignment = PP_ALIGN.CENTER


# ─────────────────────────────────────────────────────────────
# FOOTER
# ─────────────────────────────────────────────────────────────

def _add_slide_footer(
    slide,
    metadata,
    MEDIUM_GREY,
):

    code = metadata.get("code", "PR-DRAFT")
    version = metadata.get("version", "1")

    footer = slide.shapes.add_textbox(
        Inches(0.3),
        Inches(5.2),
        Inches(9.2),
        Inches(0.2),
    )

    frame = footer.text_frame
    frame.text = f"• {code} V{version}"

    p = frame.paragraphs[0]

    p.font.name = "Helvetica"
    p.font.size = Pt(8)
    p.font.color.rgb = MEDIUM_GREY
    p.alignment = PP_ALIGN.CENTER
