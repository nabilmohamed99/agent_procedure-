"""
graph.py — Pipeline LangGraph du Procedure DeepAgent.



Chaque nœud est une fonction qui :
  1. Lit depuis AgentState
  2. Appelle le LLM avec des outils si nécessaire
  3. Retourne les mises à jour d'état
"""

import json
import os
import re
import sys

from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from langchain_core.tools import tool
from langgraph.graph import StateGraph, END
from langgraph.prebuilt import create_react_agent

# Add parent to path for imports
PROJECT_ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, PROJECT_ROOT)

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(PROJECT_ROOT, ".env"))
except Exception:
    pass

from agents.state import AgentState, SectionPlan, ProcedureMetadata, ClarificationQuestion, ExampleAnalysis
from tools.file_tools import FILE_TOOLS, clear_workspace, load_all_sections, WORKSPACE_DIR, scan_examples, EXAMPLES_DIR, extract_pdf_full, extract_docx_text
from tools.docx_builder import build_docx
from prompts.prompts import (
    CLARIFIER_PROMPT, PLANNER_PROMPT,
    SECTION_WRITER_PROMPT, VALIDATOR_PROMPT,
    DEEP_EXAMPLES_ANALYSIS_PROMPT,
    EXECUTIVE_SUMMARY_PROMPT,
)
from tools.executive_summary import (
    load_procedure_sections,
    build_procedure_text_for_summary,
    generate_executive_summary,
    save_executive_summary,
)
from tools.orange_pptx_tool import build_executive_summary_pptx
from tools.orange_docx_tool import build_executive_summary_docx


def get_llm():
    """Return the configured chat model.

    The public demo defaults to NVIDIA AI Endpoints. Configure it with
    NVIDIA_API_KEY, and optionally NVIDIA_MODEL, LLM_TEMPERATURE, LLM_TOP_P
    and LLM_MAX_TOKENS. Set LLM_PROVIDER=openai to use an OpenAI-compatible
    endpoint instead.
    """
    provider = os.environ.get("LLM_PROVIDER", "nvidia").strip().lower()
    temperature = float(os.environ.get("LLM_TEMPERATURE", "1"))
    max_tokens = int(os.environ.get("LLM_MAX_TOKENS", "16384"))

    if provider == "openai":
        from langchain_openai import ChatOpenAI

        api_key = os.environ.get("OPENAI_API_KEY")
        base_url = os.environ.get("OPENAI_BASE_URL")
        model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is required when LLM_PROVIDER=openai")

        kwargs = {
            "model": model,
            "api_key": api_key,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if base_url:
            kwargs["base_url"] = base_url
        return ChatOpenAI(**kwargs)

    api_key = os.environ.get("NVIDIA_API_KEY") or os.environ.get("NVAPI_KEY")
    if not api_key:
        raise RuntimeError("NVIDIA_API_KEY is required for the default NVIDIA provider")

    if os.environ.get("LLM_USE_PROXY", "0").lower() not in ("1", "true", "yes"):
        for proxy_key in (
            "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
            "http_proxy", "https_proxy", "all_proxy",
        ):
            os.environ.pop(proxy_key, None)

    from langchain_nvidia_ai_endpoints import ChatNVIDIA

    return ChatNVIDIA(
        model=os.environ.get("NVIDIA_MODEL", "z-ai/glm-5.1"),
        api_key=api_key,
        temperature=temperature,
        top_p=float(os.environ.get("LLM_TOP_P", "1")),
        max_completion_tokens=max_tokens,
    )


def _sanitize_json_strings(s: str) -> str:
    """
    Character-by-character scan: escape bare control characters that appear
    INSIDE JSON string values (newlines, carriage returns, tabs, other ctrl chars).
    These cause 'Unterminated string' / 'Invalid control character' errors from
    json.loads when the LLM writes multi-line text in string values.
    """
    out: list[str] = []
    in_str = False
    i = 0
    while i < len(s):
        c = s[i]
        if c == '\\' and in_str and i + 1 < len(s):
            # Keep escape sequences intact
            out.append(c)
            out.append(s[i + 1])
            i += 2
            continue
        if c == '"':
            in_str = not in_str
            out.append(c)
        elif in_str and c == '\n':
            out.append('\\n')
        elif in_str and c == '\r':
            out.append('\\r')
        elif in_str and c == '\t':
            out.append('\\t')
        elif in_str and ord(c) < 0x20:
            pass  # drop other bare control chars inside strings
        else:
            out.append(c)
        i += 1
    return ''.join(out)


def _apply_json_fixes(s: str) -> str:
    """Sanitize strings + fix trailing commas + strip leftover control chars."""
    s = _sanitize_json_strings(s)
    s = re.sub(r',\s*([}\]])', r'\1', s)                  # trailing commas
    s = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', ' ', s)  # stray ctrl chars
    return s


def _try_parse(s: str):
    """Return json.loads(s) or None on failure."""
    try:
        return json.loads(s)
    except (json.JSONDecodeError, ValueError):
        return None


def _parse_json_from_response(text: str) -> dict:
    """
    Extract JSON from LLM response — robust against all Gemini/LiteLLM quirks:
    - Markdown code fences (```json ... ```)
    - Real newlines inside string values  → _sanitize_json_strings
    - Trailing commas                      → _apply_json_fixes
    - Truncated arrays                     → partial object extraction
    - Diagram-specific broken JSON         → field-by-field extraction
    """
    import logging
    logger = logging.getLogger(__name__)
    original = text

    # ── 1. Strip markdown code fences ─────────────────────────────────────
    m = re.search(r'```(?:json)?\s*\n?(.*?)\n?```', text, re.DOTALL)
    if m:
        text = m.group(1)
    text = text.strip()

    # ── 2. Advance to the first { or [ ────────────────────────────────────
    brace_pos   = text.find('{')
    bracket_pos = text.find('[')
    if brace_pos == -1 and bracket_pos == -1:
        raise ValueError(f"No JSON found in response: {original[:300]}")
    start = brace_pos if (bracket_pos == -1 or (brace_pos != -1 and brace_pos <= bracket_pos)) else bracket_pos
    text = text[start:]

    # ── 3. Quick attempt on the full text (with and without sanitization) ──
    result = _try_parse(text)
    if result is not None:
        return result
    result = _try_parse(_apply_json_fixes(text))
    if result is not None:
        return result

    # ── 4. Extract the outermost balanced JSON object/array ────────────────
    open_char  = text[0]
    close_char = '}' if open_char == '{' else ']'
    depth = 0
    end_pos = -1
    for i, ch in enumerate(text):
        if ch == open_char:
            depth += 1
        elif ch == close_char:
            depth -= 1
            if depth == 0:
                end_pos = i
                break   # stop at the first (outermost) closing bracket

    if end_pos != -1:
        candidate = text[:end_pos + 1]
        result = _try_parse(candidate)
        if result is not None:
            return result
        fixed = _apply_json_fixes(candidate)
        result = _try_parse(fixed)
        if result is not None:
            return result
        logger.warning(f"[_parse_json] Balanced candidate failed even after fixes: {fixed[:200]}")

    # ── 5. Truncation repair — LLM cut off mid-array ──────────────────────
    if open_char == '[':
        objects = []
        pos = 0
        while pos < len(text):
            obj_start = text.find('{', pos)
            if obj_start == -1:
                break
            obj_depth = 0
            obj_end = -1
            for j in range(obj_start, len(text)):
                if text[j] == '{':
                    obj_depth += 1
                elif text[j] == '}':
                    obj_depth -= 1
                    if obj_depth == 0:
                        obj_end = j
                        break
            if obj_end == -1:
                break
            obj_text = text[obj_start:obj_end + 1]
            r = _try_parse(obj_text) or _try_parse(_apply_json_fixes(obj_text))
            if r:
                objects.append(r)
            pos = obj_end + 1
        if objects:
            return objects

    # ── 6. Diagram-specific repair ─────────────────────────────────────────
    dt_m    = re.search(r'"diagram_type"\s*:\s*"([^"]+)"', text)
    title_m = re.search(r'"title"\s*:\s*"([^"]+)"', text)
    mc_pos  = text.find('"diagram_code"')
    if dt_m and title_m and mc_pos != -1:
        colon  = text.find(':', mc_pos)
        q_open = text.find('"', colon + 1)
        if q_open != -1:
            raw_mc = text[q_open + 1:]
            raw_mc = re.sub(r'"\s*}\s*$', '', raw_mc).strip()
            raw_mc = raw_mc.replace('\\"', '"').replace('\\n', '\n').replace('\\t', '\t').replace('\\\\', '\\')
            return {
                "diagram_type": dt_m.group(1),
                "title":        title_m.group(1),
                "diagram_code": raw_mc,
            }

    # ── 7. Clarifier field-by-field fallback ──────────────────────────────
    # When the analysis field has severe encoding issues, extract key fields
    # individually so the pipeline can continue rather than crashing.
    clarifier_keys = {
        'needs_clarification': None, 'score': None, 'detected_domain': None,
        'detected_trigger': None, 'analysis': None,
    }
    any_found = False
    for key in clarifier_keys:
        # Boolean
        bm = re.search(rf'"{key}"\s*:\s*(true|false)', text, re.IGNORECASE)
        if bm:
            clarifier_keys[key] = bm.group(1).lower() == 'true'
            any_found = True
            continue
        # Number
        nm = re.search(rf'"{key}"\s*:\s*([\d.]+)', text)
        if nm:
            try:
                clarifier_keys[key] = float(nm.group(1))
                any_found = True
                continue
            except ValueError:
                pass
        # Null
        if re.search(rf'"{key}"\s*:\s*null', text):
            clarifier_keys[key] = None
            any_found = True
            continue
        # Short string value (single-line, for domain / trigger / analysis fallback)
        sm = re.search(rf'"{key}"\s*:\s*"([^"\n]{{0,300}})"', text)
        if sm:
            clarifier_keys[key] = sm.group(1)
            any_found = True
    if any_found:
        result = {k: v for k, v in clarifier_keys.items() if v is not None}
        result.setdefault('questions', [])
        result.setdefault('detected_actors', [])
        return result

    e_last = None
    try:
        json.loads(text)
    except json.JSONDecodeError as e:
        e_last = e
    raise ValueError(f"Could not parse JSON from LLM response: {e_last}\nResponse preview: {original[:400]}")


def _invoke_with_json_retry(llm, messages: list, first_response=None, max_retries: int = 2) -> dict:
    """
    Invoke LLM and parse JSON response. On parse failure, retry with an
    explicit correction prompt asking the LLM to fix its JSON (no newlines
    in string values, valid syntax). Up to max_retries attempts total.
    """
    import logging
    logger = logging.getLogger(__name__)

    FIX_PROMPT = (
        "⚠️ Ta réponse précédente contient du JSON invalide "
        "(sauts de ligne réels dans les valeurs string, virgules en trop, ou guillemets non échappés). "
        "Régénère EXACTEMENT le même contenu mais en JSON valide strict :\n"
        "- Toutes les valeurs string sur UNE SEULE ligne (utilise \\n si tu veux un saut de ligne)\n"
        "- Pas de virgule après le dernier élément d'un objet ou d'un tableau\n"
        "- Guillemets doubles uniquement, échappés \\\" si dans une string\n"
        "Réponds UNIQUEMENT avec le JSON corrigé, aucun texte avant ou après."
    )

    response = first_response or llm.invoke(messages)
    for attempt in range(max_retries):
        try:
            return _parse_json_from_response(response.content)
        except ValueError as e:
            if attempt < max_retries - 1:
                logger.warning(f"[JSON retry {attempt + 1}] Parse failed: {e}. Retrying LLM...")
                retry_messages = list(messages) + [
                    AIMessage(content=response.content),
                    HumanMessage(content=FIX_PROMPT),
                ]
                response = llm.invoke(retry_messages)
            else:
                raise


# ═══════════════════════════════════════════════════
# NODE 1: CLARIFIER
# ═══════════════════════════════════════════════════

def clarify_node(state: AgentState) -> dict:
    """
    Analyze user input and determine if clarification is needed.
    If user has already answered clarification questions, merge those in.
    """
    llm = get_llm()

    # Build context from user input + any previous clarification answers
    context_parts = [f"Prompt utilisateur:\n{state.user_input}"]

    if state.clarification_answers:
        context_parts.append("\nRéponses aux questions de clarification:")
        for q, a in state.clarification_answers.items():
            context_parts.append(f"Q: {q}\nR: {a}")

    messages = [
        SystemMessage(content=CLARIFIER_PROMPT),
        HumanMessage(content="\n".join(context_parts))
    ]

    response = llm.invoke(messages)
    result = _invoke_with_json_retry(llm, messages, response)

    # ── Extract intent and procedure_type ────────────────────────────
    request_intent  = result.get("request_intent", "procedure")
    procedure_type  = result.get("procedure_type", "unknown")
    if request_intent not in ("procedure", "diagram_only", "both", "executive_summary_only"):
        request_intent = "procedure"

    # ── Extract improve_mode fields ───────────────────────────────────
    improve_mode   = bool(result.get("improve_mode", False))
    improve_target = str(result.get("improve_target", "")).strip()

    updates = {
        "request_intent":  request_intent,
        "procedure_type":  procedure_type,
        "improve_mode":    improve_mode,
        "improve_target":  improve_target,
        "final_status":    "clarifying" if result.get("needs_clarification") else "planning"
    }

    # Diagram-only: skip clarification ONLY if the request is specific enough
    if request_intent == "diagram_only" and not result.get("needs_clarification"):
        updates["needs_clarification"] = False
        return updates

    # Executive-summary-only: go straight to the summary node, no forced questions
    if request_intent == "executive_summary_only" and not result.get("needs_clarification"):
        updates["needs_clarification"] = False
        updates["final_status"] = "done"
        return updates

    raw_questions = result.get("questions", [])
    questions = []
    for q in raw_questions:
        if isinstance(q, str):
            questions.append(ClarificationQuestion(question=q, context="", required=True))
        elif isinstance(q, dict):
            questions.append(ClarificationQuestion(
                question=q.get("question", str(q)),
                context=q.get("context", ""),
                required=q.get("required", True),
            ))

    # Si le LLM juge la demande claire mais qu'aucune réponse n'a encore été fournie,
    # on force quand même 3 questions contextuelles minimales pour mieux personnaliser.
    # Exception : executive_summary_only ne nécessite pas ces questions.
    first_call = not state.clarification_answers
    if first_call and not questions and request_intent not in ("executive_summary_only",):
        domain      = result.get("detected_domain", "")
        domain_hint = f" (domaine détecté : {domain})" if domain else ""
        proc_type_hint = f" de type {procedure_type}" if procedure_type and procedure_type != "unknown" else ""

        # RG01 — demander le type si non détecté
        if procedure_type in ("unknown", ""):
            questions.append(ClarificationQuestion(
                question=f"Quel est le type de procédure{domain_hint} ? (technique, métier, stratégique)",
                context="Technique = comment exécuter (SI, réseau, infra). Métier = processus opérationnel (RH, commercial). Stratégique = gouvernance, direction.",
                required=True,
            ))

        questions += [
            ClarificationQuestion(
                question=f"Quel est le domaine exact de cette procédure{proc_type_hint}{domain_hint} ? (ex: RH, SI, Commercial, Réseau, SAM, Finance…)",
                context="Précisez également le périmètre : interne collaborateurs, B2B, B2C…",
                required=False,
            ),
            ClarificationQuestion(
                question="Y a-t-il des systèmes ou outils spécifiques à mentionner ? (ex: WGASI, Portail RH, WF Demande, SIC, outil de ticketing, SAP…)",
                context="Laissez vide si vous ne savez pas — l'agent utilisera des noms génériques.",
                required=False,
            ),
        ]

    if questions or first_call:
        updates["clarification_questions"] = questions
        updates["needs_clarification"] = True
    else:
        updates["needs_clarification"] = False
        updates["conversation_history"] = state.conversation_history + [
            {"role": "system", "content": f"Analyse du clarifier: {result.get('analysis', '')}"}
        ]

    return updates


# ═══════════════════════════════════════════════════
# NODE 1.5b: DIAGRAM ONLY (shortcut — no procedure)
# ═══════════════════════════════════════════════════

def diagram_only_node(state: AgentState) -> dict:
    """
    Signal the server that this is a diagram-only request.
    The actual diagram generation is handled client-side via /api/diagram/generate.
    This node just sets the status so the server can route correctly.
    """
    return {
        "final_status":   "done",
        "request_intent": "diagram_only",
    }


# ═══════════════════════════════════════════════════
# NODE 1.5: ANALYZE EXAMPLES
# ═══════════════════════════════════════════════════

def analyze_examples_node(state: AgentState) -> dict:
    """
    Lecture LLM des PDFs de référence — max 3 fichiers uniques, 15 000 chars chacun.
    Déduplique par taille de fichier, ignore les uploads et les fichiers vides.
    Fallback sur scan regex si le LLM échoue.
    """
    if state.examples_analyzed:
        return {}

    llm = get_llm()
    analyses = []

    all_files = [
        f for f in sorted(os.listdir(EXAMPLES_DIR))
        if f.lower().endswith((".pdf", ".docx"))
    ]

    # Dédupliquer par taille, ignorer uploads et fichiers vides
    seen_sizes: set = set()
    pdf_files = []
    for f in all_files:
        fpath_check = os.path.join(EXAMPLES_DIR, f)
        fsize = os.path.getsize(fpath_check)
        if fsize == 0:                      # fichier vide
            continue
        if f.startswith("upload_"):         # fichiers uploadés par l'utilisateur
            continue
        if fsize in seen_sizes:             # doublon (même contenu)
            continue
        seen_sizes.add(fsize)
        pdf_files.append(f)

    # ── Improve mode: find the best matching file and prioritize it ─────
    matched_source_file = ""
    if state.improve_mode and state.improve_target:
        target_tokens = set(
            re.sub(r"[^a-z0-9]", " ", state.improve_target.lower()).split()
        )
        best_score, best_file = 0, ""
        for f in pdf_files:
            fname_tokens = set(re.sub(r"[^a-z0-9]", " ", f.lower()).split())
            score = len(target_tokens & fname_tokens)
            if score > best_score:
                best_score, best_file = score, f
        if best_file:
            matched_source_file = best_file
            # Put the matched file first so it gets full analysis priority
            pdf_files = [best_file] + [f for f in pdf_files if f != best_file]

    # Limiter à 3 fichiers pour ne pas bloquer la génération
    pdf_files = pdf_files[:3]

    for fname in pdf_files:
        fpath = os.path.join(EXAMPLES_DIR, fname)

        # Lire le texte du document — 15 000 chars suffisent pour extraire structure et style
        if fname.lower().endswith(".pdf"):
            full_text = extract_pdf_full(fpath, max_chars=15000)
        else:
            full_text = extract_docx_text(fpath)

        if not full_text or full_text.startswith("ERROR"):
            continue

        # Analyse LLM profonde
        try:
            messages = [
                SystemMessage(content=DEEP_EXAMPLES_ANALYSIS_PROMPT),
                HumanMessage(content=f"Document : {fname}\n\n{full_text}"),
            ]
            result = _invoke_with_json_retry(llm, messages)

            structure = result.get("structure", [])
            analyses.append(ExampleAnalysis(
                filename=fname,
                structure=structure,
                section_count=len(structure),
                has_diagrams=result.get("has_diagrams", False),
                has_sub_processes=any(
                    "." in s.split(" ")[0] and len(s.split(" ")[0].split(".")) >= 2
                    for s in structure
                ),
                has_kpi=result.get("has_kpi", False),
                has_annexes=result.get("has_annexes", False),
                summary=result.get("summary", "")[:500],
                writing_style=result.get("writing_style", ""),
                key_content_samples=result.get("key_content_samples", {}),
                terminology=result.get("terminology", []),
                full_text_analyzed=True,
            ))

        except Exception:
            # Fallback : scan regex basique si l'analyse LLM échoue
            raw = next((r for r in scan_examples() if r["filename"] == fname), None)
            if raw:
                detected = raw["detected_sections"]
                analyses.append(ExampleAnalysis(
                    filename=fname,
                    structure=detected,
                    section_count=raw["section_count"],
                    has_diagrams=any("DIAGRAMME" in s.upper() for s in detected),
                    has_sub_processes=any(
                        "." in s.split(" ")[0] and len(s.split(" ")[0].split(".")) >= 2
                        for s in detected
                    ),
                    has_kpi=any("KPI" in s.upper() for s in detected),
                    has_annexes=any("ANNEXE" in s.upper() for s in detected),
                    summary=raw["text_preview"][:500],
                    full_text_analyzed=False,
                ))

    updates = {
        "examples_analysis": analyses,
        "examples_analyzed": True,
        "final_status": "planning",
    }
    if matched_source_file:
        updates["matched_source_file"] = matched_source_file
    return updates


# ═══════════════════════════════════════════════════
# NODE 2: PLANNER (DYNAMIC STRUCTURE)
# ═══════════════════════════════════════════════════

def plan_node(state: AgentState) -> dict:
    """
    Decompose the procedure into a DYNAMIC list of sections.
    Uses examples analysis to pick the best structure pattern.
    """
    llm = get_llm()

    # Build examples analysis text for the prompt
    examples_text = ""
    if state.examples_analysis:
        for ex in state.examples_analysis:
            examples_text += f"\n### {ex.filename}\n"
            examples_text += f"Sections détectées ({ex.section_count}):\n"
            for s in ex.structure[:15]:
                examples_text += f"  - {s}\n"
            if ex.has_diagrams:
                examples_text += "  → Contient des DIAGRAMMES\n"
            if ex.has_kpi:
                examples_text += "  → Contient des KPI\n"
    else:
        examples_text = "(Aucun exemple disponible — utilise les patterns de référence)"

    # Inject examples into planner prompt
    prompt = PLANNER_PROMPT.replace("{examples_analysis}", examples_text)

    # Build user context
    context_parts = [f"Prompt utilisateur:\n{state.user_input}"]
    if state.procedure_type:
        context_parts.append(f"\nprocedure_type détecté : {state.procedure_type}")
    if state.clarification_answers:
        context_parts.append("\nRéponses aux clarifications:")
        for q, a in state.clarification_answers.items():
            context_parts.append(f"Q: {q}\nR: {a}")

    for entry in state.conversation_history:
        if entry.get("role") == "system":
            context_parts.append(f"\n{entry['content']}")

    messages = [
        SystemMessage(content=prompt),
        HumanMessage(content="\n".join(context_parts))
    ]

    result = _invoke_with_json_retry(llm, messages)

    # Parse metadata
    meta_dict = result.get("metadata", {})
    metadata = ProcedureMetadata(**{
        k: v for k, v in meta_dict.items()
        if k in ProcedureMetadata.__fields__
    })

    # Parse sections plan (DYNAMIC — flexible types)
    sections = []
    for i, s in enumerate(result.get("sections", []), start=1):
        # Robust section_number parsing: LLM may return "6.1" or "6" or 6
        raw_num = s.get("section_number", i)
        try:
            sec_num = int(float(str(raw_num)))  # "6.1" → 6.1 → 6
        except (ValueError, TypeError):
            sec_num = i

        # diagram_count: how many distinct diagrams in this section
        raw_dc = s.get("diagram_count", 1 if s.get("has_diagrams") else 0)
        try:
            diagram_count = max(0, int(raw_dc))
        except (ValueError, TypeError):
            diagram_count = 1 if s.get("has_diagrams") else 0

        sections.append(SectionPlan(
            section_id=s.get("section_id", f"s{i:02d}"),
            section_number=sec_num,
            title=s.get("title", f"Section {i}"),
            section_type=s.get("section_type", "custom"),
            instructions=s.get("instructions", ""),
            depends_on=s.get("depends_on", []),
            has_sub_processes=s.get("has_sub_processes", False),
            has_diagrams=s.get("has_diagrams", bool(diagram_count)),
            diagram_count=diagram_count,
            has_tables=s.get("has_tables", False),
            status="pending"
        ))

    # Clear workspace for fresh generation
    clear_workspace()

    detected_pattern = result.get("detected_pattern", "custom")

    return {
        "metadata": metadata,
        "sections_plan": sections,
        "detected_structure": detected_pattern,
        "planning_complete": True,
        "current_section_index": 0,
        "final_status": "executing"
    }


# ═══════════════════════════════════════════════════
# NODE 3: SECTION EXECUTOR (sub-agent per section)
# ═══════════════════════════════════════════════════

def execute_section_node(state: AgentState) -> dict:
    """
    Execute the current section's sub-agent.
    Uses create_react_agent with file tools to write section content.
    """
    idx = state.current_section_index
    if idx >= len(state.sections_plan):
        return {"execution_complete": True, "final_status": "validating"}

    section = state.sections_plan[idx]
    llm = get_llm()

    # Build the section-specific prompt
    prompt = SECTION_WRITER_PROMPT.format(
        section_instructions=section.instructions,
        process_context=state.user_input,
        section_id=section.section_id
    )

    # Create a react agent with file tools
    agent = create_react_agent(
        llm,
        tools=FILE_TOOLS,
        prompt=prompt
    )

    # Run the sub-agent
    try:
        # Construire le contexte de style issu des exemples analysés
        examples_context = ""
        analyzed = [ex for ex in state.examples_analysis if ex.full_text_analyzed]
        if analyzed:
            lines = ["\n\n## Référence de style — procédures d'entreprise anonymisees\n"]
            for ex in analyzed[:3]:  # max 3 documents pour limiter le contexte
                if ex.writing_style:
                    lines.append(f"**{ex.filename}** — Style : {ex.writing_style}")
                if ex.terminology:
                    lines.append(f"Terminologie : {', '.join(ex.terminology[:15])}")
                if ex.key_content_samples:
                    sec_type = section.section_type
                    sample = ex.key_content_samples.get(sec_type) or next(iter(ex.key_content_samples.values()), "")
                    if sample:
                        lines.append(f"Exemple de contenu ({sec_type}) : {sample[:200]}")
            examples_context = "\n".join(lines)

        # ── v4: inject few-shot passages mined from real PDFs ──
        try:
            from tools.example_miner import select_examples, render_few_shot_block
            mined = select_examples(
                procedure_type=state.procedure_type or "",
                needs_diagram=bool(section.has_diagrams),
                target_complexity="medium",
                limit=2,
            )
            if mined:
                few_shot_block = render_few_shot_block(mined, max_chars=3500)
                if few_shot_block:
                    examples_context = (examples_context + "\n\n" + few_shot_block).strip()
        except Exception:
            # Never let a miner failure block section execution
            pass

        diag_hint = ""
        if section.has_diagrams:
            n_diag = max(1, section.diagram_count)
            diag_hint = (
                f"\n\n⚠️ DIAGRAMMES : cette section requiert {n_diag} diagramme(s) swimlane. "
                f"Utilise OBLIGATOIREMENT le format diagram_spec (matplotlib) pour les flowcharts. "
                f"Acteurs = colonnes (col 0,1,2…), etapes = lignes (row 0,1,2…), "
                f"en-tetes '#C0415A', noeuds pairs '#F4C7D0' / impairs '#C8B8E8'. "
                f"Le JSON final doit avoir {n_diag} entree(s) dans la liste `diagrams`."
            )

        proc_type_hint = ""
        if state.procedure_type and state.procedure_type != "unknown":
            proc_type_hint = f"\n\nprocedure_type = '{state.procedure_type}' — appliquer les règles RG03-RG11 si technique."

        task_message = (
            f"Génère la section '{section.title}' (ID: {section.section_id}, type: {section.section_type}).\n"
            f"Instructions: {section.instructions}\n\n"
            f"Utilise l'outil file_write pour sauvegarder le résultat avec section_id='{section.section_id}'.\n"
            f"Le contenu doit être en JSON structuré selon le schéma fourni."
            f"{proc_type_hint}{diag_hint}{examples_context}"
        )

        if section.depends_on:
            task_message += f"\n\nSections dépendantes à consulter via file_read: {', '.join(section.depends_on)}"

        result = agent.invoke({"messages": [HumanMessage(content=task_message)]})

        # Update section status
        updated_sections = list(state.sections_plan)
        updated_sections[idx] = section.model_copy(update={
            "status": "done",
            "workspace_file": os.path.join(WORKSPACE_DIR, f"{section.section_id}.json")
        })

        # Track workspace file
        workspace_files = dict(state.workspace_files)
        workspace_files[section.section_id] = os.path.join(WORKSPACE_DIR, f"{section.section_id}.json")

        return {
            "sections_plan": updated_sections,
            "workspace_files": workspace_files,
            "current_section_index": idx + 1,
        }

    except Exception as e:
        # Mark as failed, continue to next
        updated_sections = list(state.sections_plan)
        updated_sections[idx] = section.model_copy(update={"status": "failed"})

        return {
            "sections_plan": updated_sections,
            "current_section_index": idx + 1,
            "error_message": f"Section '{section.section_id}' failed: {str(e)}"
        }


# ═══════════════════════════════════════════════════
# NODE 3b: CRITIC (v4)
# Runs the programmatic diagram validator on the just-finished section.
# Triggers a retry (rolls current_section_index back) if the section
# embeds invalid diagram_specs and the per-section retry budget is not exhausted.
# ═══════════════════════════════════════════════════

def critic_node(state: AgentState) -> dict:
    """Critique the section that just finished and either accept or schedule a retry.

    Programmatic-only critique for speed: inspects every `diagram_spec` in the
    workspace file via tools/diagram_validator.py. If any spec has errors and the
    section's retry_count is below state.section_max_retries, roll back so
    execute_section_node re-runs the same section with extra feedback.
    """
    # Section that just finished is at idx-1 (execute_section incremented idx).
    finished_idx = state.current_section_index - 1
    if finished_idx < 0 or finished_idx >= len(state.sections_plan):
        return {}

    section = state.sections_plan[finished_idx]
    workspace_path = os.path.join(WORKSPACE_DIR, f"{section.section_id}.json")
    if not os.path.exists(workspace_path):
        # Section writer didn't produce output — leave status as-is, no retry.
        return {}

    try:
        from tools.diagram_validator import validate_section_diagrams
    except Exception as ex:  # diagram_validator import failure: don't block pipeline
        return {"validation_issues": [f"critic_node import error: {ex}"]}

    try:
        with open(workspace_path, "r", encoding="utf-8") as f:
            section_json = json.load(f)
    except Exception as ex:
        return {"validation_issues": [f"critic_node read error on {section.section_id}: {ex}"]}

    reports = validate_section_diagrams(section_json)
    has_errors = any(not r.get("valid", True) for r in reports)
    # Aggregate fix_hints across all invalid diagrams
    fix_hints: list[str] = []
    for r in reports:
        for err in r.get("errors", []) or []:
            hint = err.get("fix_hint")
            if hint and hint not in fix_hints:
                fix_hints.append(hint)

    # Compute a simple score for telemetry (1..5)
    if not reports:
        # No diagrams in this section → don't critique
        section_score = 5
    elif has_errors:
        # 1 if any error; 3 if only warnings
        section_score = 1
    else:
        warnings_present = any(r.get("warnings") for r in reports)
        section_score = 4 if warnings_present else 5

    section_scores = dict(state.section_scores)
    section_scores[section.section_id] = section_score
    section_feedback = {k: list(v) for k, v in state.section_feedback.items()}

    # Decide retry vs accept
    if has_errors and section.retry_count < state.section_max_retries:
        # Build the augmented instruction set
        previous = section_feedback.get(section.section_id, [])
        new_feedback = previous + fix_hints[:6]  # cap to keep prompts manageable
        section_feedback[section.section_id] = new_feedback

        feedback_block = "\n".join(f"- {h}" for h in fix_hints[:6])
        retry_instructions = (
            f"{section.instructions}\n\n"
            f"⚠️ RETRY {section.retry_count + 1}/{state.section_max_retries} — "
            f"Le validator de diagrammes a detecte les erreurs suivantes. "
            f"CORRIGE-LES TOUTES dans la nouvelle version :\n{feedback_block}"
        )
        updated_sections = list(state.sections_plan)
        updated_sections[finished_idx] = section.model_copy(update={
            "status": "pending",
            "retry_count": section.retry_count + 1,
            "instructions": retry_instructions,
        })

        return {
            "sections_plan": updated_sections,
            "current_section_index": finished_idx,  # rewind
            "section_scores": section_scores,
            "section_feedback": section_feedback,
        }

    # Accept the section
    return {
        "section_scores": section_scores,
        "section_feedback": section_feedback,
    }


# ═══════════════════════════════════════════════════
# NODE 4: VALIDATOR
# ═══════════════════════════════════════════════════

def validate_node(state: AgentState) -> dict:
    """
    Validate all generated sections for completeness and coherence.
    """
    llm = get_llm()

    # Create validator agent with file tools
    agent = create_react_agent(
        llm,
        tools=[t for t in FILE_TOOLS if t.name in ("file_read", "file_list")],
        prompt=VALIDATOR_PROMPT
    )

    # Build validation request
    section_list = "\n".join([
        f"- {s.section_id} ({s.section_type}): status={s.status}"
        for s in state.sections_plan
    ])

    task = (
        f"Valide la procédure complète.\n"
        f"Sections planifiées:\n{section_list}\n\n"
        f"Utilise file_list() puis file_read() sur chaque section pour vérifier.\n"
        f"Réponds en JSON avec passed, issues, summary."
    )

    try:
        result = agent.invoke({"messages": [HumanMessage(content=task)]})

        # Extract the last AI message
        last_msg = result["messages"][-1].content if result.get("messages") else ""
        validation = _parse_json_from_response(last_msg)

        passed = validation.get("passed", False)
        issues = [
            f"[{i.get('severity', '?')}] {i.get('section_id', '?')}: {i.get('issue', '?')}"
            for i in validation.get("issues", [])
        ]

        return {
            "validation_passed": passed,
            "validation_issues": issues,
            "final_status": "done" if passed else "validating",
            "retry_count": state.retry_count + (0 if passed else 1)
        }

    except json.JSONDecodeError as e:
        # Parse error in the validator's own JSON output — treat as soft-pass
        # so we don't block the pipeline on a formatting hiccup.
        return {
            "validation_passed": True,
            "validation_issues": [f"Validation JSON parse error (soft-pass): {str(e)}"],
            "final_status": "done"
        }
    except Exception as e:
        # Semantic / runtime failure — DO NOT auto-pass. Block and let the user know.
        return {
            "validation_passed": False,
            "validation_issues": [f"Validation runtime error: {str(e)}"],
            "final_status": "error",
            "error_message": f"validate_node failed: {str(e)}",
        }


# ═══════════════════════════════════════════════════
# NODE 5: DOCX BUILDER
# ═══════════════════════════════════════════════════

def build_docx_node(state: AgentState) -> dict:
    """
    Assemble all workspace sections into the final DOCX.
    """
    output_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "output")
    os.makedirs(output_dir, exist_ok=True)

    # Build filename from procedure name
    proc_name = state.metadata.processus_nom or "procedure"
    safe_name = re.sub(r'[^\w\s-]', '', proc_name).strip().replace(' ', '_')[:50]
    output_path = os.path.join(output_dir, f"{safe_name}.docx")

    # Load all sections in order
    sections_ordered = []
    for sp in sorted(state.sections_plan, key=lambda s: s.section_number):
        fpath = os.path.join(WORKSPACE_DIR, f"{sp.section_id}.json")
        if os.path.exists(fpath):
            with open(fpath, "r", encoding="utf-8") as f:
                sections_ordered.append((sp.section_id, json.load(f)))

    # Logo path
    logo_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "templates", "header_logo.png")
    if not os.path.exists(logo_path):
        logo_path = None

    # Build the DOCX
    metadata = state.metadata.model_dump()

    try:
        result_path = build_docx(sections_ordered, metadata, output_path, logo_path)
        return {
            "output_docx_path": result_path,
            "final_status": "done"
        }
    except Exception as e:
        return {
            "error_message": f"DOCX build failed: {str(e)}",
            "final_status": "error"
        }


# ═══════════════════════════════════════════════════
# NODE 5.5: EXECUTIVE SUMMARY
# ═══════════════════════════════════════════════════

def executive_summary_node(state: AgentState) -> dict:
    """
    Generate a structured executive summary from all workspace sections.

    Two modes:
    - After full procedure generation (normal path): reads workspace section files,
      flattens them into text, then calls the LLM.
    - Direct / executive_summary_only path: no workspace sections exist yet.
      The LLM generates the summary directly from user_input + clarification answers,
      treating the user's description as the source material.

    The result is saved to workspace/executive_summary.json and stored in
    state.executive_summary for downstream use (DOCX builder, API response).
    
    Also generates a professional DOCX document for the executive summary.
    """
    llm = get_llm()

    # ── Determine source text ─────────────────────────────────────────────
    sections = load_procedure_sections()

    if sections:
        # Normal path: procedure was fully generated — summarise workspace content
        procedure_text = build_procedure_text_for_summary(sections, max_chars=20000)
    else:
        # Direct path: no procedure generated — build text from user description
        parts = [f"Description du processus fournie par l'utilisateur :\n{state.user_input}"]
        if state.clarification_answers:
            parts.append("\nInformations complémentaires :")
            for q, a in state.clarification_answers.items():
                parts.append(f"Q: {q}\nR: {a}")
        procedure_text = "\n".join(parts)

    if not procedure_text.strip():
        return {
            "executive_summary": {"error": "Aucun contenu disponible pour générer le résumé exécutif."},
            "executive_summary_path": None,
            "executive_summary_docx_path": None,
            "final_status": "done",
        }

    # ── Metadata dict for context ─────────────────────────────────────────
    metadata = state.metadata.model_dump() if state.metadata else {}

    # ── Call LLM ─────────────────────────────────────────────────────────
    try:
        raw_response = generate_executive_summary(
            llm=llm,
            procedure_text=procedure_text,
            metadata=metadata,
            prompt=EXECUTIVE_SUMMARY_PROMPT,
        )
        summary = _parse_json_from_response(raw_response)
    except Exception as e:
        summary = {
            "error": f"Executive summary generation failed: {str(e)}",
            "objet": state.metadata.synthese if state.metadata else "",
            "resume_narratif": "",
        }

    # ── Persist JSON to workspace ─────────────────────────────────────────
    try:
        summary_path = save_executive_summary(summary)
    except Exception:
        summary_path = None

    # ── Generate professional DOCX and PPTX documents ────────────────────
    docx_path = None
    pptx_path = None
    if not summary.get("error"):
        try:
            from tools.orange_docx_tool import build_executive_summary_docx
            from tools.orange_pptx_tool import build_executive_summary_pptx
            import re
            
            # Build output paths
            proc_name = metadata.get("processus_nom", "resume_executif")
            safe_name = re.sub(r"[^\w\s-]", "", proc_name).strip().replace(" ", "_")[:50] or "resume_executif"
            output_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "output")
            os.makedirs(output_dir, exist_ok=True)
            docx_output = os.path.join(output_dir, f"{safe_name}_resume_executif.docx")
            pptx_output = os.path.join(output_dir, f"{safe_name}_resume_executif.pptx")
            
            # Logo path
            logo_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "templates", "header_logo.png")
            if not os.path.exists(logo_path):
                logo_path = None
            
            # Generate DOCX (clean version)
            docx_path = build_executive_summary_docx(
                summary=summary,
                metadata=metadata,
                output_path=docx_output,
                logo_path=logo_path
            )
            
            # Generate PPTX
            pptx_path = build_executive_summary_pptx(
                summary=summary,
                metadata=metadata,
                output_path=pptx_output,
                logo_path=logo_path
            )
        except Exception as e:
            import traceback
            print(f"[executive_summary_node] Document generation failed: {e}")
            traceback.print_exc()

    return {
        "executive_summary": summary,
        "executive_summary_path": summary_path,
        "executive_summary_docx_path": docx_path,
        "executive_summary_pptx_path": pptx_path,
        "final_status": "done",
    }


# ═══════════════════════════════════════════════════
# NODE 6: ANALYZE UPLOADED DOCUMENT
# ═══════════════════════════════════════════════════

def _detect_doc_intent(user_input: str, conversation_history: list[dict] = None) -> str:
    """
    Detect user intent from the current message AND recent conversation history.
    Keyword matching — deterministic, no LLM call.

    Checks the current message first, then falls back to scanning the last few
    turns of history so references like "génère le résumé" or "et le diagramme ?"
    are resolved correctly even without repeating the document name.
    """
    SUMMARY_KEYWORDS = [
        "résumé exécutif", "resume executif", "executive summary",
        "synthèse exécutive", "fiche de synthèse", "résumé pour la direction",
        "résumé managérial", "résumé de la procédure", "synthèse de la procédure",
        "résumé", "resume", "synthèse", "synthese", "summarize", "summary",
        "génère un résumé", "genere un resume", "générer un résumé",
        "faire un résumé", "crée un résumé", "créer un résumé",
        "générer le résumé", "generer le resume",
    ]
    DIAGRAM_KEYWORDS = [
        "diagramme", "flowchart", "schéma", "schema",
        "workflow visuel", "mermaid", "diagramme seulement",
        "crée un diagramme", "créer un diagramme", "génère un diagramme",
        "faire un diagramme", "dessine", "visualise",
    ]

    # Check current message first
    text = user_input.lower().strip()
    for kw in SUMMARY_KEYWORDS:
        if kw in text:
            return "executive_summary_only"
    for kw in DIAGRAM_KEYWORDS:
        if kw in text:
            return "diagram_only"

    # Check recent conversation history (last 6 turns) for context
    if conversation_history:
        recent = " ".join(
            m.get("content", "").lower()
            for m in conversation_history[-6:]
            if m.get("role") == "user"
        )
        for kw in SUMMARY_KEYWORDS:
            if kw in recent:
                return "executive_summary_only"
        for kw in DIAGRAM_KEYWORDS:
            if kw in recent:
                return "diagram_only"

    return "followup"


def analyze_uploaded_doc_node(state: AgentState) -> dict:
    """
    Handle a user-uploaded PDF/DOCX procedure.

    Uses the same file_tools.py extraction functions (extract_pdf_full,
    extract_docx_text) that analyze_examples_node uses for examples/ files.

    Two sub-modes (determined by user_input):
    - executive_summary_only → delegate to executive_summary_node
    - diagram_only           → signal server to run diagram pipeline
    - followup               → answer a question about the document
    """
    llm = get_llm()
    doc_text = state.uploaded_doc_text
    doc_name = state.uploaded_doc_name

    # ── Re-extract if text is missing or errored (e.g. pypdf failed at upload time) ──
    if (not doc_text or doc_text.startswith("ERROR")) and doc_name:
        doc_path = os.path.join(EXAMPLES_DIR, f"upload_{doc_name}")
        if os.path.exists(doc_path):
            ext = os.path.splitext(doc_name)[1].lower()
            try:
                if ext == ".pdf":
                    doc_text = extract_pdf_full(doc_path, max_chars=40000)
                else:
                    doc_text = extract_docx_text(doc_path)
                print(f"[analyze_uploaded_doc_node] Re-extracted {len(doc_text)} chars from {doc_name}")
            except Exception as e:
                print(f"[analyze_uploaded_doc_node] Re-extraction failed: {e}")

    if not doc_text or doc_text.startswith("ERROR"):
        return {
            "executive_summary": {
                "error": (
                    f"Impossible d'extraire le texte de « {doc_name} ». "
                    "Vérifiez que le fichier n'est pas protégé ou corrompu."
                )
            },
            "final_status": "done",
        }

    # ── Detect intent — keyword matching with conversation history context ──
    request_intent = _detect_doc_intent(state.user_input, state.conversation_history)

    # ── FOLLOW-UP: answer a question about the document ──────────────
    if request_intent == "followup":
        # Build conversation context so the LLM understands references
        # like "cette procédure", "le document", "les acteurs" etc.
        history_text = ""
        if state.conversation_history:
            recent = state.conversation_history[-6:]
            history_text = "\n".join(
                f"{m['role'].upper()}: {m['content']}"
                for m in recent
                if m.get("content")
            )

        try:
            answer_resp = llm.invoke([
                SystemMessage(content=(
                    "Tu es un expert en procédures internes d'entreprise. "
                    f"L'utilisateur a uploadé le document « {doc_name} ». "
                    "Réponds à sa question en te basant UNIQUEMENT sur le contenu du document fourni. "
                    "Sois précis, concis et professionnel. Réponds en français."
                )),
                HumanMessage(content=(
                    f"Document : {doc_name}\n\n"
                    f"Contenu du document :\n{doc_text[:15000]}\n\n"
                    + (f"Historique de la conversation :\n{history_text}\n\n" if history_text else "")
                    + f"Question : {state.user_input}"
                )),
            ])
            followup_answer = answer_resp.content.strip()
        except Exception as e:
            followup_answer = f"Erreur lors de l'analyse du document : {str(e)}"
        return {
            "final_status":    "done",
            "request_intent":  "followup",
            "error_message":   None,
            "executive_summary": {"followup_answer": followup_answer, "doc_name": doc_name},
        }

    # ── DIAGRAM: generate flowchart from uploaded doc ─────────────────
    if request_intent == "diagram_only":
        # Signal server to run diagram generation with doc context
        return {
            "final_status": "done",
            "request_intent": "diagram_only",
            "executive_summary": {"diagram_requested": True, "doc_name": doc_name},
        }

    # ── EXECUTIVE SUMMARY ────────────────────────────────────────────────
    # Call the exact same functions from executive_summary.py that
    # executive_summary_node uses after a full procedure generation.
    #
    # Step 1 — build procedure_text (the raw doc text is our source)
    procedure_text = doc_text[:20000]

    # Step 2 — build metadata (derive processus_nom from filename if missing)
    metadata = state.metadata.model_dump() if state.metadata else {}
    if not metadata.get("processus_nom"):
        metadata["processus_nom"] = (
            doc_name.replace(".pdf", "").replace(".docx", "").replace("_", " ")
        )

    # Step 3 — call generate_executive_summary (executive_summary.py)
    try:
        raw_response = generate_executive_summary(
            llm=llm,
            procedure_text=procedure_text,
            metadata=metadata,
            prompt=EXECUTIVE_SUMMARY_PROMPT,
        )
        summary = _parse_json_from_response(raw_response)
    except Exception as e:
        summary = {
            "error": f"Échec de la génération du résumé : {str(e)}",
            "objet": doc_name,
            "resume_narratif": "",
        }

    # Step 4 — save_executive_summary (executive_summary.py)
    try:
        summary_path = save_executive_summary(summary)
    except Exception:
        summary_path = None

    # Step 5 — build DOCX + PPTX (orange_docx_tool / orange_pptx_tool)
    docx_path = None
    pptx_path = None
    if not summary.get("error"):
        try:
            safe_name = (
                re.sub(r"[^\w\s-]", "", metadata["processus_nom"])
                .strip().replace(" ", "_")[:50] or "resume_executif"
            )
            output_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "output")
            os.makedirs(output_dir, exist_ok=True)

            logo_path = os.path.join(
                os.path.dirname(os.path.dirname(__file__)), "templates", "header_logo.png"
            )
            if not os.path.exists(logo_path):
                logo_path = None

            docx_path = build_executive_summary_docx(
                summary=summary,
                metadata=metadata,
                output_path=os.path.join(output_dir, f"{safe_name}_resume_executif.docx"),
                logo_path=logo_path,
            )
            pptx_path = build_executive_summary_pptx(
                summary=summary,
                metadata=metadata,
                output_path=os.path.join(output_dir, f"{safe_name}_resume_executif.pptx"),
                logo_path=logo_path,
            )
        except Exception as e:
            import traceback
            print(f"[analyze_uploaded_doc_node] DOCX/PPTX generation failed: {e}")
            traceback.print_exc()

    return {
        "executive_summary":           summary,
        "executive_summary_path":      summary_path,
        "executive_summary_docx_path": docx_path,
        "executive_summary_pptx_path": pptx_path,
        "final_status":                "done",
        "request_intent":              "executive_summary_only",
    }


# ═══════════════════════════════════════════════════
# ROUTING FUNCTIONS
# ═══════════════════════════════════════════════════

def route_after_clarify(state: AgentState) -> str:
    """Route after clarification: ask user, diagram-only path, executive summary shortcut, or full procedure pipeline."""
    if state.needs_clarification:
        return "ask_user"
    if state.request_intent == "diagram_only":
        return "diagram_only"
    if state.request_intent == "executive_summary_only":
        return "executive_summary"
    return "analyze_examples"


def route_after_execute(state: AgentState) -> str:
    """Route after section execution: critique the just-finished section, OR
    if we've already advanced past the last section, jump to global validation."""
    if state.current_section_index >= len(state.sections_plan):
        return "validate"
    # Always pass through critic for the section we just produced (idx-1)
    # so its diagrams get programmatic checks before moving on.
    return "critic"


def route_after_critic(state: AgentState) -> str:
    """After critic: either retry the same section (status=pending again),
    continue with the next section, or jump to global validation if done."""
    idx = state.current_section_index
    if idx >= len(state.sections_plan):
        return "validate"
    # If critic rewound idx (section.status back to pending), re-run executor
    if state.sections_plan[idx].status == "pending":
        return "execute_section"
    return "execute_section"


def route_after_validate(state: AgentState) -> str:
    """Route after validation: build DOCX or retry failed sections."""
    if state.validation_passed:
        return "build_docx"
    if state.retry_count < state.max_retries:
        return "execute_section"
    return "build_docx"


# ═══════════════════════════════════════════════════
# GRAPH BUILDER
# ═══════════════════════════════════════════════════

def build_graph():
    """
    Build the complete LangGraph pipeline.

    Flow:
      clarify → analyze_examples → plan → execute_section (loop) → validate → build_docx
    """

    graph = StateGraph(AgentState)

    # ── Add nodes ──
    graph.add_node("clarify", clarify_node)
    graph.add_node("diagram_only", diagram_only_node)
    graph.add_node("analyze_examples", analyze_examples_node)
    graph.add_node("plan", plan_node)
    graph.add_node("execute_section", execute_section_node)
    graph.add_node("critic", critic_node)
    graph.add_node("validate", validate_node)
    graph.add_node("build_docx", build_docx_node)
    graph.add_node("executive_summary", executive_summary_node)
    graph.add_node("analyze_uploaded_doc", analyze_uploaded_doc_node)

    # ── Entry point ──
    graph.set_entry_point("clarify")

    # ── Edges ──
    graph.add_conditional_edges(
        "clarify",
        route_after_clarify,
        {
            "ask_user":              END,
            "diagram_only":          "diagram_only",
            "executive_summary":     "executive_summary",
            "analyze_examples":      "analyze_examples",
        }
    )

    graph.add_edge("diagram_only", END)

    graph.add_edge("analyze_examples", "plan")
    graph.add_edge("plan", "execute_section")

    graph.add_conditional_edges(
        "execute_section",
        route_after_execute,
        {
            "critic":   "critic",
            "validate": "validate",
            # legacy direct-loop fallback (in case route returns "execute_section")
            "execute_section": "execute_section",
        }
    )

    graph.add_conditional_edges(
        "critic",
        route_after_critic,
        {
            "execute_section": "execute_section",
            "validate":        "validate",
        }
    )

    graph.add_conditional_edges(
        "validate",
        route_after_validate,
        {
            "execute_section": "execute_section",
            "build_docx": "build_docx"
        }
    )

    graph.add_edge("build_docx", "executive_summary")
    graph.add_edge("executive_summary", END)
    graph.add_edge("analyze_uploaded_doc", END)

    return graph.compile()
