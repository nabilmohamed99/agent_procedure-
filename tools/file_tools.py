"""
file_tools.py — Workspace file I/O tools for sub-agents.

These tools let sub-agents write sections incrementally to disk,
avoiding context window overflow for large procedures.

Each section gets its own JSON file in workspace/.
The DOCX builder reads all files at the end to assemble the final doc.
"""

import json
import os
from typing import Optional
from langchain_core.tools import tool

WORKSPACE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "workspace")
os.makedirs(WORKSPACE_DIR, exist_ok=True)


@tool
def file_write(section_id: str, content: dict) -> str:
    """
    Write a complete section to the workspace as JSON.
    Overwrites any existing content for this section_id.
    
    Args:
        section_id: Unique section identifier (e.g. 's1_introduction')
        content: Dict with the section content following the schema:
            {
                "titre": "Section title",
                "description": "Intro text for the section",
                "sous_sections": [
                    {
                        "titre": "Sub-section title",
                        "description": "Text content",
                        "items": ["bullet 1", "bullet 2"]
                    }
                ],
                "jalons": [  # Only for processus_jalon type
                    {
                        "titre": "JALON 1 — Titre",
                        "entrees": ["Input 1", "Input 2"],
                        "etapes": [
                            {
                                "titre": "Étape 1 — Titre",
                                "description": "Step description",
                                "items": ["detail 1", "detail 2"]
                            }
                        ],
                        "sorties": ["Output 1", "Output 2"]
                    }
                ]
            }
    
    Returns:
        Confirmation message with file path.
    """
    filepath = os.path.join(WORKSPACE_DIR, f"{section_id}.json")
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(content, f, ensure_ascii=False, indent=2)
    return f"Section '{section_id}' written to {filepath} ({len(json.dumps(content))} chars)"


@tool
def file_read(section_id: str) -> str:
    """
    Read a section's content from workspace.
    
    Args:
        section_id: The section ID to read.
    
    Returns:
        JSON string of the section content, or error message.
    """
    filepath = os.path.join(WORKSPACE_DIR, f"{section_id}.json")
    if not os.path.exists(filepath):
        return f"ERROR: Section '{section_id}' not found at {filepath}"
    with open(filepath, "r", encoding="utf-8") as f:
        content = json.load(f)
    return json.dumps(content, ensure_ascii=False, indent=2)


@tool
def file_append(section_id: str, key: str, value: str) -> str:
    """
    Append or update a specific key within an existing section file.
    Useful for incrementally building large sections (e.g., adding jalons one by one).
    
    Args:
        section_id: The section ID to update.
        key: The key to append/update (e.g. 'jalons', 'sous_sections').
        value: JSON string of the value to append. If key holds a list, appends to it. Otherwise overwrites.
               Example: '[{"titre": "Sub 1"}]' or '"some text"'
    
    Returns:
        Confirmation message.
    """
    filepath = os.path.join(WORKSPACE_DIR, f"{section_id}.json")
    if os.path.exists(filepath):
        with open(filepath, "r", encoding="utf-8") as f:
            content = json.load(f)
    else:
        content = {}
    
    # Parse value from JSON string
    try:
        parsed_value = json.loads(value) if isinstance(value, str) else value
    except (json.JSONDecodeError, TypeError):
        parsed_value = value
    
    # If existing value is a list and new value is also a list or single item, append
    if key in content and isinstance(content[key], list):
        if isinstance(parsed_value, list):
            content[key].extend(parsed_value)
        else:
            content[key].append(parsed_value)
    else:
        content[key] = parsed_value
    
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(content, f, ensure_ascii=False, indent=2)
    
    return f"Key '{key}' updated in section '{section_id}'"


@tool
def file_list() -> str:
    """
    List all section files currently in workspace.
    
    Returns:
        List of section IDs and their file sizes.
    """
    files = []
    for fname in sorted(os.listdir(WORKSPACE_DIR)):
        if fname.endswith(".json"):
            fpath = os.path.join(WORKSPACE_DIR, fname)
            size = os.path.getsize(fpath)
            section_id = fname.replace(".json", "")
            files.append(f"  {section_id}: {size} bytes")
    
    if not files:
        return "Workspace is empty — no sections generated yet."
    return "Workspace files:\n" + "\n".join(files)


@tool
def file_delete(section_id: str) -> str:
    """
    Delete a section file from workspace (for re-generation).
    
    Args:
        section_id: The section ID to delete.
    
    Returns:
        Confirmation message.
    """
    filepath = os.path.join(WORKSPACE_DIR, f"{section_id}.json")
    if os.path.exists(filepath):
        os.remove(filepath)
        return f"Section '{section_id}' deleted."
    return f"Section '{section_id}' not found — nothing to delete."


def clear_workspace():
    """Clear all files in workspace (called at start of new procedure)."""
    for fname in os.listdir(WORKSPACE_DIR):
        if fname.endswith(".json"):
            os.remove(os.path.join(WORKSPACE_DIR, fname))


def load_all_sections() -> dict:
    """Load all section files from workspace, ordered by filename."""
    sections = {}
    for fname in sorted(os.listdir(WORKSPACE_DIR)):
        if fname.endswith(".json"):
            fpath = os.path.join(WORKSPACE_DIR, fname)
            with open(fpath, "r", encoding="utf-8") as f:
                section_id = fname.replace(".json", "")
                sections[section_id] = json.load(f)
    return sections


# Export tool list for agent binding
FILE_TOOLS = [file_write, file_read, file_append, file_list, file_delete]


# ═══════════════════════════════════════════════════
# EXAMPLE PDF TOOLS (not LangChain tools — utility functions)
# ═══════════════════════════════════════════════════

EXAMPLES_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "examples")


def extract_pdf_text(pdf_path: str, max_pages: int = 8) -> str:
    """Extract text from a PDF file (first N pages)."""
    try:
        from pypdf import PdfReader
        reader = PdfReader(pdf_path)
        pages_text = []
        for i, page in enumerate(reader.pages[:max_pages]):
            text = page.extract_text()
            if text:
                pages_text.append(f"--- Page {i+1} ---\n{text}")
        return "\n\n".join(pages_text)
    except Exception as e:
        return f"ERROR reading {pdf_path}: {e}"


def extract_pdf_pages(pdf_path: str) -> list[dict]:
    """
    Extract text per page with metadata.
    Returns list of {"page": N, "text": "...", "char_count": N}.
    """
    try:
        from pypdf import PdfReader
        reader = PdfReader(pdf_path)
        result = []
        for i, page in enumerate(reader.pages):
            text = page.extract_text() or ""
            result.append({
                "page": i + 1,
                "text": text,
                "char_count": len(text),
            })
        return result
    except Exception as e:
        return [{"page": 0, "text": f"ERROR: {e}", "char_count": 0}]


def extract_pdf_full(pdf_path: str, max_chars: int = 40000) -> str:
    """
    Extract ALL pages of a PDF, up to max_chars total.
    Returns concatenated text with page markers.
    """
    pages = extract_pdf_pages(pdf_path)
    total = 0
    parts = []
    for p in pages:
        if total >= max_chars:
            parts.append(f"--- Page {p['page']} --- [tronqué]")
            break
        chunk = p["text"][:max_chars - total]
        if chunk.strip():
            parts.append(f"--- Page {p['page']} ---\n{chunk}")
        total += len(chunk)
    return "\n\n".join(parts)


def extract_pdf_pages_pymupdf(pdf_path: str) -> list[dict]:
    """
    Extract text per page using PyMuPDF (cleaner than pypdf — no extra spaces).
    Returns list of {"page": N, "text": "...", "char_count": N}.
    Falls back to pypdf if fitz unavailable.
    """
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(pdf_path)
        result = []
        for i, page in enumerate(doc):
            # sort=True orders text by reading direction (top-to-bottom, left-to-right)
            # flags controls what to include; avoid extra whitespace from layout
            text = page.get_text("text", sort=True) or ""
            result.append({
                "page": i + 1,
                "text": text,
                "char_count": len(text),
            })
        doc.close()
        return result
    except ImportError:
        return extract_pdf_pages(pdf_path)
    except Exception as e:
        return [{"page": 0, "text": f"ERROR: {e}", "char_count": 0}]


def extract_page_image_bytes(pdf_path: str, page_num: int, dpi: int = 150) -> bytes | None:
    """
    Render a single PDF page as PNG bytes using PyMuPDF.
    page_num is 1-indexed. Returns None on error.
    """
    try:
        import fitz
        doc = fitz.open(pdf_path)
        if page_num < 1 or page_num > len(doc):
            doc.close()
            return None
        page = doc[page_num - 1]
        mat = fitz.Matrix(dpi / 72, dpi / 72)
        pix = page.get_pixmap(matrix=mat, colorspace=fitz.csRGB)
        png_bytes = pix.tobytes("png")
        doc.close()
        return png_bytes
    except Exception:
        return None


def extract_docx_text(docx_path: str) -> str:
    """Extract text from a DOCX file via pandoc."""
    import subprocess
    try:
        result = subprocess.run(
            ["pandoc", docx_path, "-t", "markdown"],
            capture_output=True, text=True, timeout=30
        )
        return result.stdout[:8000]  # Limit context size
    except Exception as e:
        return f"ERROR reading {docx_path}: {e}"


def scan_examples() -> list[dict]:
    """
    Scan all PDF/DOCX files in examples/ directory.
    Returns a list of {filename, text_preview, detected_sections}.
    """
    os.makedirs(EXAMPLES_DIR, exist_ok=True)
    results = []

    for fname in sorted(os.listdir(EXAMPLES_DIR)):
        fpath = os.path.join(EXAMPLES_DIR, fname)

        if fname.lower().endswith(".pdf"):
            text = extract_pdf_text(fpath, max_pages=5)  # First 5 pages = cover + TOC + intro
        elif fname.lower().endswith(".docx"):
            text = extract_docx_text(fpath)
        else:
            continue

        # Detect section structure from TOC or headings
        import re
        sections = []
        for line in text.split("\n"):
            line = line.strip()
            # Match patterns like "1. INTRODUCTION", "6.1 TEST", "5.2. Procédé de..."
            m = re.match(r'^(\d+\.?\d*\.?\d*\.?)\s+([A-ZÉÀÈÊÂ\s&\',\-/()]+)', line)
            if m and len(m.group(2).strip()) > 3:
                sections.append(f"{m.group(1)} {m.group(2).strip()}")
            # Also match markdown headings from pandoc
            m2 = re.match(r'^#{1,3}\s+(\d+\.?\d*\.?)\s+(.*)', line)
            if m2:
                sections.append(f"{m2.group(1)} {m2.group(2).strip()}")

        # Deduplicate while preserving order
        seen = set()
        unique_sections = []
        for s in sections:
            key = s[:50].lower()
            if key not in seen:
                seen.add(key)
                unique_sections.append(s)

        results.append({
            "filename": fname,
            "text_preview": text[:3000],
            "detected_sections": unique_sections[:25],  # Cap at 25
            "section_count": len(unique_sections),
        })

    return results
