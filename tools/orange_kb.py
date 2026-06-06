"""
orange_kb.py — Knowledge Base thématique des procédures Entreprise Demo.

Scanne examples/ (organisé par dossier-thème), extrait pour chaque PDF :
    • code PR-XXX
    • titre, version, date
    • sommaire (sections + sous-sections)
    • acteurs/directions cités
    • références croisées (autres PR-XXX cités)
    • résumé court de l'introduction

Et expose une API simple pour l'agent :
    OrangeKB.find_by_theme(theme)        → liste des procédures du thème
    OrangeKB.find_similar(prompt, k=3)   → top-K plus proches
    OrangeKB.get_references(theme)       → références PR-XXX du thème
    OrangeKB.get_actors(theme)           → directions/entités du thème
    OrangeKB.themes                      → liste des thèmes disponibles
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

# Themes (folder name → canonical theme key)
THEME_FROM_FOLDER = {
    "GA - Gestion des Achats":                            "achats",
    "GF - Gestion des Moyens Financiers":                 "finance",
    "SI - Gestion des Systèmes d'Information":            "si",
    "PIR - Planification et Ingénierie Réseau":           "reseau_planification",
    "Déploiement et Acceptance Réseau":                   "reseau_deploiement",
    "Gestion des affaires juridiques":                    "juridique",
}

# Theme display labels (used in prompts)
THEME_LABELS = {
    "achats":               "Achats & Logistique",
    "finance":              "Gestion des Moyens Financiers",
    "si":                   "Systèmes d'Information",
    "reseau_planification": "Planification & Ingénierie Réseau",
    "reseau_deploiement":   "Déploiement & Acceptance Réseau",
    "juridique":            "Affaires Juridiques",
    "rh":                   "Ressources Humaines",
    "qualite":              "Qualité & Processus",
    "client":               "Service Client / SAV",
    "marketing":            "Marketing & Ventes",
    "autre":                "Autre",
}

# Heuristiques pour classer les PDFs au root
ROOT_THEME_KEYWORDS = {
    "achats":               ["achat", "marche", "fournisseur", "approvision", "stock"],
    "finance":              ["financ", "tresor", "factur", "comptable", "comptabil", "caisse", "inventaire", "immobilis"],
    "si":                   ["systeme", "informatique", "logiciel", "messag", "serveur", "donnee", "sauvegarde", "incident", "probleme", "interaction", "service desk", "acces", "mot de passe", "sap", "developpement"],
    "reseau_planification": ["planification radio", "planification core", "ingenierie reseau", "ingenierie radio"],
    "reseau_deploiement":   ["deploiement", "acceptance", "installation radio"],
    "juridique":            ["juridique", "contrat", "contentieux", "marque", "depot", "compliance", "delegation", "anti-corruption"],
    "rh":                   ["ressources humaines", "rh", "demande professionnelle", "deplacement", "frais voyage", "conge", "salarie"],
    "qualite":              ["qualite", "audit", "controle"],
}

# Acteurs/directions Entreprise Demo connus
KNOWN_ACTORS = [
    "Direction des Achats", "Direction Juridique", "Direction des Affaires Juridiques",
    "Direction Financière", "Direction Comptabilité", "Direction Ressources Humaines",
    "Direction Centrale Entreprise", "Direction des Opérations", "Direction Executive RH",
    "Direction Expérience & Relation Client", "Direction Stratégie", "Direction Marketing",
    "Direction Réseau", "Direction Système d'Information", "Direction Audit Interne",
    "Direction Qualité", "Direction Distribution", "Direction Supply Chain",
    "DSI", "DRH", "DAF", "DA", "DAC", "DCC",
    "Service Achats", "Service Comptabilité", "Service Juridique",
    "Service Desk", "Service Paie", "Service RH",
    "Prescripteur", "Acheteur", "Demandeur", "Manager", "Collaborateur",
    "Responsable", "Chef de Projet", "Chef de Service", "Chef de Département",
    "GPP", "Comité Achats", "Comité de Direction", "COMEX",
    "Qualité & Processus", "RSSI", "Auditeur",
    "Fournisseur", "Client", "Sous-traitant",
]

# Regex
RE_PR_CODE        = re.compile(r"\bPR\s*[-–]\s*0*(\d{2,4})(?:[\s ]|V\d|$)", re.IGNORECASE)
RE_PR_REFERENCE   = re.compile(r"\bPR\s*[-–]\s*(\d{2,4})", re.IGNORECASE)
RE_VERSION        = re.compile(r"\bV(?:ersion)?\s*[:\.]?\s*(\d+(?:\.\d+)?)", re.IGNORECASE)
RE_DATE           = re.compile(r"\b(\d{2})[/.\-](\d{2})[/.\-](\d{2,4})\b")
RE_SOMMAIRE_LINE  = re.compile(r"^\s*(\d+(?:\.\d+){0,3})\.?\s+([A-ZÀ-Ÿ][^\n.]{4,80})", re.MULTILINE)


@dataclass
class ProcedureRef:
    code: str                   # "PR-152", "PL-001", "CH-000", etc.
    title: str                  # "Maîtrise des Achats"
    theme: str                  # canonical theme key
    theme_label: str            # display label
    folder: str                 # source folder (e.g. "GA - Gestion des Achats")
    file_path: str              # absolute path to PDF
    version: str = ""           # "V6"
    date: str = ""              # "01/10/2013"
    sections: list[str] = field(default_factory=list)         # ["1. INTRODUCTION", "2. CHAMP", …]
    actors: list[str] = field(default_factory=list)            # ["Direction des Achats", …]
    referenced_codes: list[str] = field(default_factory=list)  # ["PR-061", "PR-184", …]
    summary: str = ""           # short intro summary (max 400 chars)
    page_count: int = 0


@dataclass
class OrangeKnowledgeBase:
    procedures: list[ProcedureRef] = field(default_factory=list)
    by_theme: dict[str, list[ProcedureRef]] = field(default_factory=dict)
    by_code: dict[str, ProcedureRef] = field(default_factory=dict)
    indexed_at: str = ""

    @property
    def themes(self) -> list[str]:
        return sorted(self.by_theme.keys())

    def find_by_theme(self, theme: str) -> list[ProcedureRef]:
        return self.by_theme.get(theme, [])

    def find_similar(self, prompt: str, k: int = 3) -> list[ProcedureRef]:
        """Token overlap with prefix matching (achat ↔ achats), title weighted ×3."""
        prompt_stems = _stems(prompt)
        if not prompt_stems:
            return []
        scored: list[tuple[float, ProcedureRef]] = []
        for p in self.procedures:
            title_stems = _stems(p.title)
            other_stems = _stems(" ".join([p.theme_label, p.folder, p.summary]))
            # Title matches count 3x (high signal), other text 1x
            title_hit = len(prompt_stems & title_stems) * 3
            other_hit = len(prompt_stems & other_stems)
            score = title_hit + other_hit
            if score > 0:
                scored.append((score, p))
        scored.sort(key=lambda x: -x[0])
        return [p for _, p in scored[:k]]

    def get_references(self, theme: str) -> list[str]:
        codes: set[str] = set()
        for p in self.find_by_theme(theme):
            codes.update(p.referenced_codes)
            codes.add(p.code)
        return sorted(codes)

    def get_actors(self, theme: str) -> list[str]:
        actors: set[str] = set()
        for p in self.find_by_theme(theme):
            actors.update(p.actors)
        return sorted(actors)

    def to_dict(self) -> dict:
        return {
            "indexed_at": self.indexed_at,
            "themes":     self.themes,
            "procedures": [asdict(p) for p in self.procedures],
        }

    def save(self, path: str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(
            json.dumps(self.to_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    @classmethod
    def load(cls, path: str) -> "OrangeKnowledgeBase":
        if not os.path.exists(path):
            return cls()
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        kb = cls(indexed_at=raw.get("indexed_at", ""))
        for d in raw.get("procedures", []):
            p = ProcedureRef(**d)
            kb.procedures.append(p)
            kb.by_theme.setdefault(p.theme, []).append(p)
            kb.by_code[p.code] = p
        return kb


# ─────────────────────────────────────────────────────────────────────
# Tokenizer + helpers
# ─────────────────────────────────────────────────────────────────────
_STOPWORDS = {
    "le", "la", "les", "de", "des", "du", "et", "en", "un", "une", "pour",
    "par", "sur", "au", "aux", "il", "elle", "ce", "cette", "qui", "que",
    "à", "a", "est", "sont", "the", "of", "and", "or", "for", "in", "on",
    "v", "v1", "v2", "v3", "v4", "v5", "v6", "vf", "draft", "version",
    "procedure", "procédure", "gestion", "page", "pdf", "docx",
}


def _tokenize(text: str) -> list[str]:
    text = text.lower()
    text = re.sub(r"[^\w\sàâäéèêëîïôöùûüÿ]", " ", text)
    return [t for t in text.split() if len(t) > 2 and t not in _STOPWORDS]


def _stem(token: str) -> str:
    """Tiny FR stemmer: strip plural/feminine endings."""
    for suffix in ("ements", "ement", "ation", "ations", "ités", "ité", "iers",
                   "ier", "ées", "ée", "és", "tion", "ions", "aux", "eaux", "es", "s"):
        if len(token) > len(suffix) + 2 and token.endswith(suffix):
            return token[: -len(suffix)]
    return token


def _stems(text: str) -> set[str]:
    return {_stem(t) for t in _tokenize(text)}


def _detect_theme_from_path(rel_path: str, title: str) -> str:
    parts = rel_path.replace("\\", "/").split("/")
    if len(parts) >= 2:
        folder = parts[0]
        if folder in THEME_FROM_FOLDER:
            return THEME_FROM_FOLDER[folder]
    # fallback: classify by title keywords
    title_lower = title.lower()
    for theme, keywords in ROOT_THEME_KEYWORDS.items():
        if any(kw in title_lower for kw in keywords):
            return theme
    return "autre"


def _extract_code(text: str, filename: str) -> str:
    """Try to extract PR-XXX code from header or filename."""
    # Try header first
    head = text[:1500]
    m = re.search(r"\b(PR|PL|CH|IT)\s*[-–]\s*0*(\d{2,4})", head, re.IGNORECASE)
    if m:
        prefix = m.group(1).upper()
        num = m.group(2).zfill(3)
        return f"{prefix}-{num}"
    # Try filename
    m = re.search(r"\b(PR|PL|CH|IT)\s*[-–_]?\s*0*(\d{2,4})", filename, re.IGNORECASE)
    if m:
        prefix = m.group(1).upper()
        num = m.group(2).zfill(3)
        return f"{prefix}-{num}"
    return ""


def _extract_title(text: str, filename: str) -> str:
    """Extract title from first lines or filename."""
    head_lines = [l.strip() for l in text[:1500].splitlines() if l.strip()]
    # Skip generic markers, look for the first substantive line after "Procédure"
    for i, line in enumerate(head_lines):
        if re.search(r"^procédure\s*$", line, re.IGNORECASE) and i + 1 < len(head_lines):
            candidate = head_lines[i + 1]
            if 5 < len(candidate) < 100:
                return candidate
    # Fallback: filename without code prefix
    name = re.sub(r"^[A-Z]{2}\s*[-_]?\s*\d{2,4}\s*[Vv]?\d*\s*", "", filename)
    name = re.sub(r"\s*\d{8}\s*$", "", name)
    name = re.sub(r"\.(pdf|docx)$", "", name, flags=re.IGNORECASE)
    return name.strip().replace("_", " ")


def _extract_version(text: str) -> str:
    head = text[:2000]
    m = RE_VERSION.search(head)
    return f"V{m.group(1)}" if m else ""


def _extract_date(text: str) -> str:
    head = text[:2000]
    m = re.search(r"(?:Date\s+de\s+mise\s+en\s+vigueur|Date)\s*[:\.]?\s*(\d{2}[/.\-]\d{2}[/.\-]\d{2,4})",
                  head, re.IGNORECASE)
    if m:
        return m.group(1)
    m = RE_DATE.search(head)
    return m.group(0) if m else ""


def _extract_sommaire(text: str) -> list[str]:
    """Find SOMMAIRE section and return numbered headings."""
    matches = []
    # Look for pattern: "X. UPPERCASE_TITLE  ......  page" or just "X. TITLE"
    for m in RE_SOMMAIRE_LINE.finditer(text[:8000]):
        num, title = m.group(1), m.group(2).strip()
        # Filter out pollution (all caps spam, footers)
        if 3 < len(title) < 90 and not title.startswith(("DOCUMENT", "ENTREPRISEECOM", "Copy")):
            matches.append(f"{num}. {title}")
    # Dedupe while preserving order
    seen = set()
    out = []
    for s in matches:
        key = s.lower()
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out[:30]


def _extract_actors(text: str) -> list[str]:
    """Find Entreprise Demo actors mentioned in the text."""
    text_lower = text.lower()
    found: set[str] = set()
    for actor in KNOWN_ACTORS:
        if actor.lower() in text_lower:
            found.add(actor)
    return sorted(found)


def _extract_referenced_codes(text: str, exclude_self: str = "") -> list[str]:
    """Find all PR-XXX cited in the document (cross-references)."""
    codes: set[str] = set()
    for m in re.finditer(r"\b(PR|PL|CH|IT)\s*[-–]\s*0*(\d{2,4})", text, re.IGNORECASE):
        prefix = m.group(1).upper()
        num = m.group(2).zfill(3)
        code = f"{prefix}-{num}"
        if code != exclude_self:
            codes.add(code)
    return sorted(codes)


def _extract_summary(text: str) -> str:
    """Extract a short summary from intro/synthese."""
    for marker in ("Synthèse", "SYNTHESE", "Synthese"):
        i = text.find(marker)
        if i >= 0:
            chunk = text[i:i + 1200]
            # Skip the marker and any leading punctuation
            chunk = re.sub(r"^Synth[èe]se\s*[:\-\.\s]*", "", chunk, flags=re.IGNORECASE)
            # Stop at next section or repeated header
            chunk = chunk.split("Validité")[0].split("Présentation")[0]
            chunk = re.sub(r"\s+", " ", chunk).strip()
            if 50 < len(chunk) < 500:
                return chunk[:400]
    # Fallback: first paragraph after "INTRODUCTION ET OBJET"
    for marker in ("INTRODUCTION ET OBJET", "Introduction et objet"):
        i = text.find(marker)
        if i >= 0:
            chunk = text[i + len(marker):i + len(marker) + 800]
            chunk = re.sub(r"\s+", " ", chunk).strip()
            return chunk[:400]
    return ""


# ─────────────────────────────────────────────────────────────────────
# INDEXER
# ─────────────────────────────────────────────────────────────────────
def index_examples(examples_dir: str, output_path: str = "data/orange_kb_index.json",
                   verbose: bool = True) -> OrangeKnowledgeBase:
    """Scan examples_dir, extract metadata from each PDF/DOCX, save index."""
    from datetime import datetime
    from tools.file_tools import extract_pdf_full, extract_docx_text

    examples_dir = os.path.abspath(examples_dir)
    if not os.path.isdir(examples_dir):
        raise FileNotFoundError(f"examples_dir not found: {examples_dir}")

    kb = OrangeKnowledgeBase(indexed_at=datetime.now().isoformat(timespec="seconds"))
    seen_codes: dict[str, ProcedureRef] = {}  # dedupe by code

    for root, _, files in os.walk(examples_dir):
        for fname in sorted(files):
            if fname.startswith(("upload_", "tttt", "~$")):
                continue
            ext = fname.lower().rsplit(".", 1)[-1]
            if ext not in ("pdf", "docx"):
                continue

            fpath = os.path.join(root, fname)
            rel   = os.path.relpath(fpath, examples_dir)
            folder_name = os.path.basename(root) if root != examples_dir else "(root)"

            if verbose:
                print(f"  ├─ {rel}", flush=True)

            # ── extract text ──
            try:
                if ext == "pdf":
                    text = extract_pdf_full(fpath, max_chars=15000)
                else:
                    text = extract_docx_text(fpath)
            except Exception as ex:
                if verbose:
                    print(f"  │   ✗ extraction failed: {ex}")
                continue

            if not text or text.startswith("ERROR") or len(text) < 200:
                if verbose:
                    print(f"  │   ⚠ skipped (empty / error)")
                continue

            # ── parse metadata ──
            code      = _extract_code(text, fname)
            title     = _extract_title(text, fname)
            version   = _extract_version(text)
            date      = _extract_date(text)
            sections  = _extract_sommaire(text)
            actors    = _extract_actors(text)
            ref_codes = _extract_referenced_codes(text, exclude_self=code)
            summary   = _extract_summary(text)
            theme     = _detect_theme_from_path(rel, title)

            if not code:
                # synthesize code from filename hash to keep it unique
                code = f"DOC-{abs(hash(fname)) % 1000:03d}"

            # Dedupe: prefer thematic folder over "autre", then most sections / actors
            if code in seen_codes:
                old = seen_codes[code]
                old_themed = old.theme != "autre"
                new_themed = theme != "autre"
                if old_themed and not new_themed:
                    continue  # keep the thematic-folder version
                if not old_themed and new_themed:
                    pass  # the new version is themed → replace
                else:
                    # both same theme-quality, compare metadata richness
                    old_score = len(old.sections) + len(old.actors) + len(old.referenced_codes)
                    new_score = len(sections) + len(actors) + len(ref_codes)
                    if new_score <= old_score:
                        continue
                # remove the old one before re-adding
                kb.procedures.remove(old)
                if old in kb.by_theme.get(old.theme, []):
                    kb.by_theme[old.theme].remove(old)

            ref = ProcedureRef(
                code=code,
                title=title,
                theme=theme,
                theme_label=THEME_LABELS.get(theme, theme),
                folder=folder_name,
                file_path=fpath,
                version=version,
                date=date,
                sections=sections,
                actors=actors,
                referenced_codes=ref_codes,
                summary=summary,
                page_count=text.count("--- Page ") if "--- Page " in text else 0,
            )
            seen_codes[code] = ref
            kb.procedures.append(ref)
            kb.by_theme.setdefault(theme, []).append(ref)
            kb.by_code[code] = ref

    # save
    kb.save(output_path)
    if verbose:
        print(f"\n✓ Indexed {len(kb.procedures)} procedures across {len(kb.themes)} themes")
        for t in kb.themes:
            print(f"    • {THEME_LABELS.get(t, t):40} {len(kb.by_theme[t])} procédure(s)")
        print(f"\n→ Saved to {output_path}")
    return kb


# ─────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import argparse, sys, io
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Index Entreprise Demo procedure knowledge base")
    parser.add_argument("--examples", default="examples", help="examples directory")
    parser.add_argument("--output",   default="data/orange_kb_index.json")
    parser.add_argument("--show",     action="store_true", help="show index after building")
    parser.add_argument("--theme",    default="", help="filter display by theme")
    parser.add_argument("--similar",  default="", help="find procedures similar to this prompt")
    args = parser.parse_args()

    # add project root to path
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, project_root)

    print(f"Indexing {args.examples}…")
    kb = index_examples(args.examples, args.output, verbose=True)

    if args.similar:
        print(f"\nTop-3 procédures similaires à '{args.similar}':")
        for p in kb.find_similar(args.similar, k=3):
            print(f"  • [{p.code}] {p.title}  ({p.theme_label})")
    elif args.show or args.theme:
        for theme_key in (args.theme.split(",") if args.theme else kb.themes):
            theme_key = theme_key.strip()
            if theme_key not in kb.by_theme:
                continue
            print(f"\n═══ {THEME_LABELS.get(theme_key, theme_key)} ═══")
            for p in kb.by_theme[theme_key]:
                print(f"  • [{p.code}] {p.title}  {p.version}  ({p.date})")
                if p.sections:
                    print(f"     Sommaire ({len(p.sections)} sect.) : {', '.join(p.sections[:3])}…")
                if p.actors:
                    print(f"     Acteurs : {', '.join(p.actors[:5])}")
                if p.referenced_codes:
                    print(f"     Références : {', '.join(p.referenced_codes[:8])}")
