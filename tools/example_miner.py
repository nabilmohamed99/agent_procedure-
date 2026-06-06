"""example_miner.py — v4 (Entreprise Demo procedure-agent)
═══════════════════════════════════════════════════════════════════════

Mine the reference PDFs in `examples/` to build a few-shot library that
section writers and the diagram generator can draw from. The library is
cached to disk and committed to the repo so the agent doesn't re-mine on
every startup.

Public API:
    build_library(force=False) -> dict
        Mines every PDF in `examples/` and writes
        `examples/cache/few_shot_library.json`. Skips files whose mtime
        is older than the cache (unless force=True).

    select_examples(procedure_type: str,
                    needs_diagram: bool,
                    target_complexity: str = "medium",
                    limit: int = 2) -> list[dict]
        Returns the top-N best-matching mined entries.

Schema of each entry:
    {
      "filename": "PR-220_Demandes_Professionnelles.pdf",
      "code": "PR-220",
      "title": "...",
      "procedure_type": "technique|metier|strategique|unknown",
      "has_diagrams": true,
      "section_titles": ["Introduction", "Champ d'application", ...],
      "dev_passages": [
        "<text excerpt 80-400 words from a developpement section>"
      ],
      "terminology": ["Demandeur", "Manager", ...],
      "estimated_complexity": "low|medium|high"
    }
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLES_DIR = os.path.join(PROJECT_ROOT, "examples")
CACHE_DIR = os.path.join(EXAMPLES_DIR, "cache")
CACHE_PATH = os.path.join(CACHE_DIR, "few_shot_library.json")


# ── Heuristic patterns for extraction ───────────────────────────────

_CODE_RE = re.compile(r"\bPR[\- ]?\d{2,4}\b", re.IGNORECASE)
_DEV_HEADER_RE = re.compile(
    r"^\s*(?:6\.\d+|Description du processus|Déroulement|Développement|"
    r"Logigramme|Acteurs(?:\s+et\s+responsabilit(?:é|e)s)?)\b",
    re.IGNORECASE | re.MULTILINE,
)
_SECTION_TITLE_RE = re.compile(
    r"^\s*(\d+(?:\.\d+)*)?\s*"
    r"(Introduction|Champ d'application|Documents? de référence|Définitions?|"
    r"Acteurs|Diagrammes?|Logigrammes?|Développement|Sous[- ]processus|"
    r"Indicateurs|KPI|Instructions|Annexes?|R[èe]gles de gestion|"
    r"Glossaire|Sommaire|Cycle de vie)\b",
    re.IGNORECASE | re.MULTILINE,
)


def _classify_procedure_type(text: str) -> str:
    t = (text[:5000] or "").lower()
    technical_markers = ("dsi", "pssi", "iso 27001", "infrastructure", "réseau",
                         "serveur", "système d'information", "active directory")
    business_markers = ("rh", "drh", "manager", "collaborateur", "achat",
                        "commercial", "client", "facturation")
    strategic_markers = ("gouvernance", "comité", "stratégique", "direction générale",
                         "feuille de route", "schéma directeur")
    scores = {
        "technique": sum(1 for m in technical_markers if m in t),
        "metier": sum(1 for m in business_markers if m in t),
        "strategique": sum(1 for m in strategic_markers if m in t),
    }
    best = max(scores, key=scores.get)
    return best if scores[best] >= 2 else "unknown"


def _extract_section_titles(text: str) -> list[str]:
    titles: list[str] = []
    for m in _SECTION_TITLE_RE.finditer(text or ""):
        title = m.group(2).strip()
        if title and title not in titles:
            titles.append(title)
    return titles[:15]


def _extract_dev_passages(text: str, max_passages: int = 2) -> list[str]:
    """Locate dev-style sections and extract a self-contained 80-400 word excerpt."""
    out: list[str] = []
    matches = list(_DEV_HEADER_RE.finditer(text or ""))
    for m in matches:
        if len(out) >= max_passages:
            break
        start = m.start()
        # Take ~2000 chars after the header
        chunk = text[start:start + 2200]
        # Stop at the next major heading
        next_h = _SECTION_TITLE_RE.search(chunk, pos=80)
        if next_h:
            chunk = chunk[: next_h.start()]
        chunk = re.sub(r"\s+", " ", chunk).strip()
        words = chunk.split()
        if 80 <= len(words) <= 600:
            out.append(" ".join(words[:400]))
        elif len(words) > 600:
            out.append(" ".join(words[:400]))
    return out


def _extract_terminology(text: str) -> list[str]:
    """Pull a handful of role-like or domain-specific nouns by heuristics."""
    if not text:
        return []
    # Capitalised noun phrases (1-3 words) appearing more than once
    candidates = re.findall(r"\b([A-ZÉÈÀÇ][a-zéèàç]+(?:\s+[A-ZÉÈÀÇ][a-zéèàç]+){0,2})\b", text)
    freq: dict[str, int] = {}
    for c in candidates:
        if 3 <= len(c) <= 35:
            freq[c] = freq.get(c, 0) + 1
    # Filter out obvious noise (common verbs/months/etc)
    noise = {"Document", "Procédure", "Janvier",
             "Février", "Mars", "Avril", "Mai", "Juin", "Juillet", "Août",
             "Septembre", "Octobre", "Novembre", "Décembre"}
    ranked = sorted(
        ((w, n) for w, n in freq.items() if w not in noise and n >= 2),
        key=lambda x: -x[1],
    )
    return [w for w, _ in ranked[:15]]


def _estimate_complexity(text: str, n_pages_estimate: int) -> str:
    if not text:
        return "low"
    chars = len(text)
    has_diagrams = bool(re.search(r"logigramme|diagramme|swimlane", text, re.IGNORECASE))
    if chars > 40000 or n_pages_estimate > 15:
        return "high"
    if chars > 15000 or has_diagrams:
        return "medium"
    return "low"


def _import_extract_pdf_full():
    """Import extract_pdf_full robustly whether we are launched as a module
    (`python -m tools.example_miner`), as a script (`python tools/example_miner.py`)
    or imported from another package."""
    try:
        from tools.file_tools import extract_pdf_full as _f  # type: ignore
        return _f
    except Exception:
        pass
    import sys
    here = os.path.dirname(os.path.abspath(__file__))
    parent = os.path.dirname(here)
    if parent not in sys.path:
        sys.path.insert(0, parent)
    try:
        from tools.file_tools import extract_pdf_full as _f  # type: ignore
        return _f
    except Exception:
        # Last resort: relative import from sibling module
        try:
            from .file_tools import extract_pdf_full as _f  # type: ignore
            return _f
        except Exception:
            return None


def mine_pdf(pdf_path: str) -> dict[str, Any]:
    """Extract a MinedExample dict from a single PDF.

    Falls back to safe defaults on extraction error.
    """
    extract_pdf_full = _import_extract_pdf_full()
    filename = os.path.basename(pdf_path)
    text = ""
    if extract_pdf_full is not None:
        try:
            text = extract_pdf_full(pdf_path, max_chars=45000)
        except Exception:
            text = ""

    code_match = _CODE_RE.search(text or filename)
    code = (code_match.group(0).upper().replace(" ", "-") if code_match else "")
    # Title: first non-empty, sufficiently long line in the first 500 chars
    title = ""
    for line in (text or "")[:800].splitlines():
        line = line.strip()
        if 15 <= len(line) <= 120 and not line.lower().startswith("page"):
            title = line
            break

    section_titles = _extract_section_titles(text)
    has_diagrams = any(t.lower().startswith(("diagramm", "logigramm")) for t in section_titles)
    if not has_diagrams:
        has_diagrams = bool(re.search(r"\blogigramme|\bdiagramme|swimlane", text or "", re.IGNORECASE))

    return {
        "filename": filename,
        "code": code,
        "title": title or filename,
        "procedure_type": _classify_procedure_type(text or ""),
        "has_diagrams": has_diagrams,
        "section_titles": section_titles,
        "dev_passages": _extract_dev_passages(text or "", max_passages=2),
        "terminology": _extract_terminology(text or ""),
        "estimated_complexity": _estimate_complexity(text or "", n_pages_estimate=len(text or "") // 2500),
    }


def build_library(force: bool = False) -> dict[str, Any]:
    """Scan examples/*.pdf and persist a few-shot library.

    The cache is mtime-gated: if every PDF is older than the cache file, we skip
    re-mining unless force=True.
    """
    os.makedirs(CACHE_DIR, exist_ok=True)
    pdf_paths: list[str] = []
    if os.path.isdir(EXAMPLES_DIR):
        for name in sorted(os.listdir(EXAMPLES_DIR)):
            if not name.lower().endswith(".pdf"):
                continue
            if name.lower().startswith("upload_"):
                # Skip user uploads — they are inputs, not reference patterns
                continue
            pdf_paths.append(os.path.join(EXAMPLES_DIR, name))

    # Decide whether to skip
    if not force and os.path.exists(CACHE_PATH):
        cache_mtime = os.path.getmtime(CACHE_PATH)
        if all(os.path.getmtime(p) <= cache_mtime for p in pdf_paths):
            try:
                with open(CACHE_PATH, "r", encoding="utf-8") as f:
                    cached = json.load(f)
                return cached
            except Exception:
                pass  # fall through to re-build

    entries: list[dict[str, Any]] = []
    for p in pdf_paths:
        try:
            entry = mine_pdf(p)
            entries.append(entry)
        except Exception as ex:
            entries.append({
                "filename": os.path.basename(p),
                "error": str(ex),
            })

    library = {"entries": entries, "n_entries": len(entries)}
    try:
        with open(CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(library, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return library


def _load_library() -> dict[str, Any]:
    if os.path.exists(CACHE_PATH):
        try:
            with open(CACHE_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return build_library(force=False)


def select_examples(procedure_type: str = "",
                    needs_diagram: bool = False,
                    target_complexity: str = "medium",
                    limit: int = 2) -> list[dict[str, Any]]:
    """Return up to `limit` mined entries best matching the requested profile."""
    lib = _load_library()
    entries = [e for e in lib.get("entries", []) if "error" not in e]
    if not entries:
        return []

    def _score(e: dict[str, Any]) -> tuple[int, int]:
        s = 0
        if procedure_type and e.get("procedure_type") == procedure_type:
            s += 10
        if needs_diagram and e.get("has_diagrams"):
            s += 5
        if e.get("estimated_complexity") == target_complexity:
            s += 3
        # Boost entries that have at least one dev_passage (more useful for few-shot)
        if e.get("dev_passages"):
            s += 2
        return (s, len(e.get("dev_passages", [])))

    ranked = sorted(entries, key=_score, reverse=True)
    return ranked[:limit]


def render_few_shot_block(examples: list[dict[str, Any]], max_chars: int = 4000) -> str:
    """Format selected mined examples as a few-shot block suitable for injection
    into SECTION_WRITER_PROMPT or UNIVERSAL_DIAGRAM_PROMPT.
    """
    if not examples:
        return ""
    parts: list[str] = ["## Référence — passages generiques de procedures d'entreprise\n"]
    used = len(parts[0])
    for e in examples:
        header = f"### {e.get('code', '')} — {e.get('title', '')}\n"
        parts.append(header)
        used += len(header)
        for passage in (e.get("dev_passages") or [])[:1]:
            snippet = passage if used + len(passage) < max_chars else passage[: max_chars - used]
            parts.append(snippet + "\n")
            used += len(snippet) + 1
            if used >= max_chars:
                break
        terms = e.get("terminology") or []
        if terms:
            line = "Terminologie : " + ", ".join(terms[:10]) + "\n"
            parts.append(line)
            used += len(line)
        if used >= max_chars:
            break
    return "\n".join(parts)


if __name__ == "__main__":
    lib = build_library(force=True)
    print(f"Mined {lib['n_entries']} entries -> {CACHE_PATH}")
    for e in lib.get("entries", [])[:5]:
        fn = (e.get("filename") or "?")[:60]
        pt = e.get("procedure_type") or "?"
        print(f"  - {fn:60s} type={pt:10s} "
              f"diag={e.get('has_diagrams')} complex={e.get('estimated_complexity')}")
    selected = select_examples(procedure_type="metier", needs_diagram=True, limit=2)
    print(f"\nSelected for metier+diagram: {len(selected)} entries")
    for e in selected:
        print(f"  - {e.get('code')} {e.get('title')[:60]}")
