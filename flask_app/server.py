"""
server.py — Flask backend for Procedure DeepAgent.

API-only (no Jinja templates). Serves JSON to the HTML/JS frontend.
Start: python flask_app/server.py
"""

import os, sys, uuid, json, threading, queue, traceback, re
from flask import Flask, jsonify, request, Response, send_file
from werkzeug.utils import secure_filename

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from agents.state import AgentState, SectionPlan, ProcedureMetadata, ClarificationQuestion
from agents.graph import (
    get_llm, clarify_node, diagram_only_node, analyze_examples_node, plan_node,
    execute_section_node, validate_node, build_docx_node, executive_summary_node,
    analyze_uploaded_doc_node,
    _parse_json_from_response,
)
from tools.file_tools import (
    FILE_TOOLS, clear_workspace, load_all_sections, WORKSPACE_DIR,
    extract_pdf_text, EXAMPLES_DIR, file_write,
    extract_pdf_pages_pymupdf, extract_page_image_bytes,
    extract_pdf_full, extract_docx_text as extract_docx_text_server,
)
from tools.docx_builder import build_from_workspace
from prompts.prompts import UNIVERSAL_DIAGRAM_PROMPT, MATPLOTLIB_DIAGRAM_PROMPT, EDITOR_PROMPT, PDF_TARGETED_EDIT_PROMPT
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from langgraph.prebuilt import create_react_agent

# ══════════════════════════════════════════════════════════════════
# APP + SESSION STORE
# ══════════════════════════════════════════════════════════════════

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.secret_key = os.environ.get("FLASK_SECRET", "change-me-in-env")


@app.route("/")
def index():
    resp = app.send_static_file("index.html")
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    resp.headers["Pragma"] = "no-cache"
    return resp


@app.route("/<path:filename>")
def serve_static_root(filename):
    """Serve static assets (JS, CSS, images) from the root path."""
    # Only serve known static file extensions — never intercept /api/* paths
    static_exts = {'.js', '.css', '.png', '.jpg', '.jpeg', '.gif', '.svg',
                   '.ico', '.woff', '.woff2', '.ttf', '.eot', '.map'}
    import posixpath
    ext = posixpath.splitext(filename)[1].lower()
    if ext in static_exts:
        return app.send_static_file(filename)
    # Fallback: serve index.html for any unknown non-API path (SPA behaviour)
    resp = app.send_static_file("index.html")
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return resp

_sessions: dict[str, dict] = {}
_task_queues: dict[str, queue.Queue] = {}
_lock = threading.Lock()
_SID_COOKIE = "proc_sid"


def _sid() -> str:
    return request.cookies.get(_SID_COOKIE, "")


def _sess(sid: str) -> dict:
    with _lock:
        if sid not in _sessions:
            _sessions[sid] = _new_session()
        return _sessions[sid]


def _new_session() -> dict:
    return {
        "agent_state":            None,
        "messages":               [],
        "procedure_ready":        False,
        "metadata":               None,
        "docx_path":              None,
        "uploaded_pdf_path":      None,
        "uploaded_pdf_name":      None,
        "diagram_data":           None,
        "diagram_type":           None,
        "diagram_mermaid":        None,
        "diagram_spec":           None,
        "diagram_render":         None,   # "matplotlib" | "mermaid"
        "diagram_png_b64":        None,
        "diagram_draft":          None,
        "clarification_active":   False,
        "clarification_questions": [],
        "plan_validation_active": False,
        "plan_to_validate":       None,
        "cancelled":              False,   # cancellation flag for running tasks
        "current_task_id":        None,
        "executive_summary":      None,   # structured executive summary dict
        "executive_summary_docx_path": None,  # path to executive summary DOCX
        "executive_summary_pptx_path": None,  # path to executive summary PPTX
        # ── Uploaded document (procedure analysis mode) ──
        "uploaded_doc_path":      None,   # path to uploaded PDF/DOCX
        "uploaded_doc_name":      None,   # original filename
        "uploaded_doc_text":      None,   # extracted text
        "doc_mode":               False,  # True when a doc is loaded for analysis
    }


def _json_resp(data: dict, status: int = 200):
    r = jsonify(data)
    r.status_code = status
    sid = _sid()
    if not sid:
        sid = str(uuid.uuid4())
        r.set_cookie(_SID_COOKIE, sid, max_age=86400 * 7, httponly=True, samesite="Lax")
    return r


def _de_state(state_dict: dict | None) -> AgentState:
    if not state_dict:
        return AgentState()
    return AgentState.model_validate(state_dict)


# ══════════════════════════════════════════════════════════════════
# STATIC + SESSION INIT
# ══════════════════════════════════════════════════════════════════

@app.after_request
def add_no_cache(response):
    """Disable browser caching for JS/CSS so changes are always picked up."""
    if request.path.endswith(('.js', '.css')):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    return response


@app.route("/api/session/new", methods=["POST"])
def session_new():
    sid = str(uuid.uuid4())
    with _lock:
        _sessions[sid] = _new_session()
    r = jsonify({"ok": True, "session_id": sid})
    r.set_cookie(_SID_COOKIE, sid, max_age=86400 * 7, httponly=True, samesite="Lax")
    return r


@app.route("/api/state", methods=["GET"])
def get_state():
    sid = _sid()
    sess = _sess(sid)
    state = _de_state(sess["agent_state"]) if sess.get("agent_state") else None
    return _json_resp({
        "procedure_ready":         sess["procedure_ready"],
        "clarification_active":    sess["clarification_active"],
        "clarification_questions": sess["clarification_questions"],
        "clarification_intent":    state.request_intent if state else "procedure",
        "plan_validation_active":  sess["plan_validation_active"],
        "plan_to_validate":        sess["plan_to_validate"],
        "messages":                sess["messages"],
        "diagram_data":            sess["diagram_data"],
        "diagram_type":            sess["diagram_type"],
        "diagram_mermaid":         sess["diagram_mermaid"],
        "diagram_draft":           sess["diagram_draft"],
        "has_docx":                bool(sess["docx_path"] and os.path.exists(sess["docx_path"])),
        "uploaded_pdf_name":       sess["uploaded_pdf_name"],
        "metadata":                sess["metadata"],
        "executive_summary":       sess.get("executive_summary"),
        "has_executive_summary_docx": bool(sess.get("executive_summary_docx_path") and os.path.exists(sess.get("executive_summary_docx_path", ""))),
        "has_executive_summary_pptx": bool(sess.get("executive_summary_pptx_path") and os.path.exists(sess.get("executive_summary_pptx_path", ""))),
        "doc_mode":                sess.get("doc_mode", False),
        "uploaded_doc_name":       sess.get("uploaded_doc_name"),
    })


@app.route("/api/reset", methods=["POST"])
def reset():
    sid = _sid()
    clear_workspace()
    with _lock:
        _sessions[sid] = _new_session()
    return _json_resp({"ok": True})


@app.route("/api/cancel", methods=["POST"])
def cancel_task():
    """
    Signal the running generation task to stop.
    1. Set the cancellation flag (background task checks it between sections).
    2. Push a 'cancelled' event + None to the SSE queue so the stream closes
       immediately without waiting for the current LLM call to finish.
    """
    sid  = _sid()
    sess = _sess(sid)
    sess["cancelled"] = True
    task_id = sess.get("current_task_id")
    if task_id and task_id in _task_queues:
        q = _task_queues[task_id]
        q.put({"type": "cancelled", "data": {
            "message": "Génération annulée après la section en cours.",
            "done": 0,
            "total": 0,
        }})
        q.put(None)   # close the SSE stream immediately
    return _json_resp({"ok": True})


# ══════════════════════════════════════════════════════════════════
# PDF UPLOAD (legacy — for procedure conversion)
# ══════════════════════════════════════════════════════════════════

@app.route("/api/pdf/upload", methods=["POST"])
def pdf_upload():
    sid = _sid()
    sess = _sess(sid)
    if "file" not in request.files:
        return _json_resp({"error": "No file"}, 400)
    f = request.files["file"]
    name = secure_filename(f.filename)
    os.makedirs(EXAMPLES_DIR, exist_ok=True)
    save_path = os.path.join(EXAMPLES_DIR, f"upload_{name}")
    f.save(save_path)
    sess["uploaded_pdf_path"] = save_path
    sess["uploaded_pdf_name"] = name
    return _json_resp({"ok": True, "filename": name})


# ══════════════════════════════════════════════════════════════════
# DOCUMENT UPLOAD — for procedure analysis (summary / diagram / Q&A)
# ══════════════════════════════════════════════════════════════════

@app.route("/api/doc/upload", methods=["POST"])
def doc_upload():
    """
    Upload a PDF or DOCX procedure for analysis.
    Extracts text and stores it in the session for follow-up chat.
    """
    sid = _sid()
    sess = _sess(sid)
    if "file" not in request.files:
        return _json_resp({"error": "No file"}, 400)
    f = request.files["file"]
    name = secure_filename(f.filename)
    ext = os.path.splitext(name)[1].lower()
    if ext not in (".pdf", ".docx"):
        return _json_resp({"error": "Seuls les fichiers PDF et DOCX sont acceptés."}, 400)

    os.makedirs(EXAMPLES_DIR, exist_ok=True)
    save_path = os.path.join(EXAMPLES_DIR, f"upload_{name}")
    f.save(save_path)

    # Extract text using the same file_tools.py functions used for examples/ procedures.
    # extract_pdf_full uses PyMuPDF (fitz) with fallback to pypdf — identical to analyze_examples_node.
    # extract_docx_text uses pandoc — identical to how DOCX examples are processed.
    doc_text = ""
    try:
        if ext == ".pdf":
            doc_text = extract_pdf_full(save_path, max_chars=40000)
        else:
            doc_text = extract_docx_text_server(save_path)
    except Exception as e:
        print(f"[doc_upload] Text extraction failed: {e}")

    sess["uploaded_doc_path"] = save_path
    sess["uploaded_doc_name"] = name
    sess["uploaded_doc_text"] = doc_text or ""
    sess["doc_mode"]          = True

    # Reset any previous procedure state so the chat routes to doc analysis
    sess["procedure_ready"]   = False
    sess["uploaded_pdf_path"] = None  # don't trigger old PDF convert mode

    # Persist doc info in agent state
    state = _de_state(sess.get("agent_state"))
    state = state.model_copy(update={
        "uploaded_doc_text": doc_text or "",
        "uploaded_doc_name": name,
    })
    sess["agent_state"] = state.model_dump()

    char_count = len(doc_text) if doc_text else 0
    return _json_resp({
        "ok":        True,
        "filename":  name,
        "chars":     char_count,
        "has_text":  char_count > 0,
    })


# ══════════════════════════════════════════════════════════════════
# CHAT MESSAGE — main dispatch
# ══════════════════════════════════════════════════════════════════

@app.route("/api/message", methods=["POST"])
def send_message():
    sid  = _sid()
    sess = _sess(sid)
    body = request.get_json(force=True)
    prompt = (body.get("message") or "").strip()
    if not prompt:
        return _json_resp({"error": "Empty message"}, 400)

    sess["messages"].append({"role": "user", "content": prompt})

    # MODE: Document analysis (uploaded PDF/DOCX for summary/diagram/Q&A)
    # Route here whenever doc_mode is active — even if text extraction failed at
    # upload time, the node will re-extract from disk.
    if sess.get("doc_mode") and sess.get("uploaded_doc_name"):
        task_id = str(uuid.uuid4())
        _task_queues[task_id] = queue.Queue()
        threading.Thread(target=_task_analyze_uploaded_doc, args=(sid, task_id, prompt), daemon=True).start()
        return _json_resp({"status": "streaming", "task_id": task_id, "mode": "doc_analysis"})

    # MODE: PDF convert
    if sess["uploaded_pdf_path"] and not sess["procedure_ready"]:
        task_id = str(uuid.uuid4())
        _task_queues[task_id] = queue.Queue()
        threading.Thread(target=_task_pdf_convert, args=(sid, task_id, prompt), daemon=True).start()
        return _json_resp({"status": "streaming", "task_id": task_id, "mode": "pdf_convert"})

    # MODE: New procedure (or diagram-only / both)
    if not sess["procedure_ready"]:
        state = AgentState(user_input=prompt)
        try:
            updates = clarify_node(state)
            state = state.model_copy(update=updates)
        except Exception as e:
            return _json_resp({"error": str(e)}, 500)

        sess["agent_state"] = state.model_dump()

        # ── DIAGRAM ONLY — skip procedure pipeline entirely ──────────────
        if state.request_intent == "diagram_only":
            sess["messages"].append({
                "role": "assistant",
                "content": "Je génère le diagramme demandé…",
            })
            task_id = str(uuid.uuid4())
            _task_queues[task_id] = queue.Queue()
            threading.Thread(target=_task_diagram_only, args=(sid, task_id, prompt), daemon=True).start()
            return _json_resp({"status": "streaming", "task_id": task_id, "mode": "diagram_only"})

        # ── EXECUTIVE SUMMARY ONLY — generate summary directly from description ──
        if state.request_intent == "executive_summary_only" and not state.needs_clarification:
            sess["messages"].append({
                "role": "assistant",
                "content": "Je génère le résumé exécutif…",
            })
            task_id = str(uuid.uuid4())
            _task_queues[task_id] = queue.Queue()
            threading.Thread(target=_task_executive_summary_only, args=(sid, task_id), daemon=True).start()
            return _json_resp({"status": "streaming", "task_id": task_id, "mode": "executive_summary_only"})

        # ── NEEDS CLARIFICATION ───────────────────────────────────────────
        if state.needs_clarification:
            questions_list = [
                {"question": q.question, "context": q.context}
                for q in state.clarification_questions
            ]
            sess["clarification_active"]    = True
            sess["clarification_questions"] = questions_list
            if state.request_intent == "diagram_only":
                clarif_msg = "J'ai besoin de quelques précisions pour générer un diagramme pertinent."
            else:
                clarif_msg = "J'ai besoin de quelques précisions avant de générer la procédure."
            sess["messages"].append({"role": "assistant", "content": clarif_msg})
            return _json_resp({
                "status":         "clarification_needed",
                "questions":      questions_list,
                "request_intent": state.request_intent,
            })

        # No clarification needed → straight to analyze + plan
        task_id = str(uuid.uuid4())
        _task_queues[task_id] = queue.Queue()
        threading.Thread(target=_task_analyze_and_plan, args=(sid, task_id), daemon=True).start()
        return _json_resp({"status": "streaming", "task_id": task_id, "mode": "analyze_plan"})

    # MODE: Edit existing procedure
    task_id = str(uuid.uuid4())
    _task_queues[task_id] = queue.Queue()
    threading.Thread(target=_task_edit, args=(sid, task_id, prompt), daemon=True).start()
    return _json_resp({"status": "streaming", "task_id": task_id, "mode": "edit"})


# ══════════════════════════════════════════════════════════════════
# CLARIFICATION SUBMIT
# ══════════════════════════════════════════════════════════════════

@app.route("/api/clarify/submit", methods=["POST"])
def clarify_submit():
    sid  = _sid()
    sess = _sess(sid)
    body = request.get_json(force=True)
    answers = body.get("answers", {})
    skip    = body.get("skip", False)

    state = _de_state(sess["agent_state"])
    merged = dict(state.clarification_answers)
    if not skip:
        for qt, ans in answers.items():
            if str(ans).strip():
                merged[qt] = str(ans).strip()

    state = state.model_copy(update={
        "clarification_answers":  merged,
        "needs_clarification":    False,
        "clarification_questions": [],
    })
    sess["agent_state"]             = state.model_dump()
    sess["clarification_active"]    = False
    sess["clarification_questions"] = []

    if not skip and any(str(v).strip() for v in answers.values()):
        ans_text = "\n".join(
            f"{i+1}. {v}" for i, v in enumerate(answers.values()) if str(v).strip()
        )
        sess["messages"].append({"role": "user", "content": ans_text})

    task_id = str(uuid.uuid4())
    _task_queues[task_id] = queue.Queue()
    # If clarification was for a diagram request, route to diagram task
    if state.request_intent == "diagram_only":
        original_prompt = state.user_input
        threading.Thread(target=_task_diagram_only, args=(sid, task_id, original_prompt), daemon=True).start()
        return _json_resp({"status": "streaming", "task_id": task_id, "mode": "diagram_only"})
    threading.Thread(target=_task_analyze_and_plan, args=(sid, task_id), daemon=True).start()
    return _json_resp({"status": "streaming", "task_id": task_id, "mode": "analyze_plan"})


# ══════════════════════════════════════════════════════════════════
# PLAN CONFIRM / CANCEL
# ══════════════════════════════════════════════════════════════════

@app.route("/api/plan/confirm", methods=["POST"])
def plan_confirm():
    sid  = _sid()
    sess = _sess(sid)
    body = request.get_json(force=True)
    included_indices = body.get("included", [])
    additional_notes = (body.get("notes") or "").strip()

    plan = sess.get("plan_to_validate") or []
    confirmed = [plan[i] for i in included_indices if 0 <= i < len(plan)]

    state = _de_state(sess["agent_state"])
    if additional_notes:
        state = state.model_copy(update={
            "user_input": state.user_input + "\n\nNotes supplémentaires: " + additional_notes
        })

    new_sections = [
        SectionPlan(
            section_id=s.get("section_id", f"s{idx+1}"),
            section_number=idx + 1,
            title=s.get("title", ""),
            section_type=s.get("section_type", "custom"),
            has_diagrams=s.get("has_diagrams", False),
            has_tables=s.get("has_tables", False),
            instructions=s.get("instructions", ""),
        )
        for idx, s in enumerate(confirmed)
    ]
    state = state.model_copy(update={"sections_plan": new_sections})
    sess["agent_state"]            = state.model_dump()
    sess["plan_validation_active"] = False
    sess["plan_to_validate"]       = None

    titles = ", ".join(s.get("title", "?") for s in confirmed[:5])
    if len(confirmed) > 5:
        titles += f" … +{len(confirmed)-5}"
    sess["messages"].append({
        "role": "user",
        "content": f"Plan confirmé — {len(confirmed)} sections : {titles}"
        + (f"\n\nNotes : {additional_notes}" if additional_notes else ""),
    })

    task_id = str(uuid.uuid4())
    _task_queues[task_id] = queue.Queue()
    threading.Thread(target=_task_generate, args=(sid, task_id), daemon=True).start()
    return _json_resp({"status": "streaming", "task_id": task_id, "mode": "generate"})


@app.route("/api/plan/cancel", methods=["POST"])
def plan_cancel():
    sid  = _sid()
    sess = _sess(sid)
    sess["plan_validation_active"] = False
    sess["plan_to_validate"]       = None
    sess["messages"].append({"role": "assistant", "content": "Plan annulé. Reformulez votre demande."})
    return _json_resp({"ok": True})


# ══════════════════════════════════════════════════════════════════
# DIAGRAM
# ══════════════════════════════════════════════════════════════════

def _render_diagram_spec_to_b64(spec_dict: dict) -> str:
    """
    Render a DiagramSpec dict → base64 PNG string.
    Runs matplotlib in a subprocess to avoid Flask thread-safety issues on Windows.
    Returns '' on error.
    """
    import subprocess, json as _json, sys as _sys
    try:
        worker = os.path.join(PROJECT_ROOT, "tools", "render_worker.py")
        # On Windows, prevent child from inheriting Flask's HTTP socket handles.
        # Without this, the child closing those handles resets live connections (WinError 10054).
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        result = subprocess.run(
            [_sys.executable, worker],
            input=_json.dumps(spec_dict).encode("utf-8"),
            capture_output=True,
            timeout=60,
            cwd=PROJECT_ROOT,
            close_fds=True,
            creationflags=creationflags,
        )
        if result.returncode == 0 and result.stdout:
            return result.stdout.decode("ascii")
        stderr = result.stderr.decode("utf-8", errors="replace")
        print(f"[server] render_worker failed (exit {result.returncode}): {stderr[:400]}")
        return ""
    except subprocess.TimeoutExpired:
        print("[server] render_worker timeout (60s)")
        return ""
    except Exception as _ex:
        import traceback
        print(f"[server] _render_diagram_spec_to_b64 error: {_ex}\n{traceback.format_exc()}")
        return ""


@app.route("/api/diagram/generate", methods=["POST"])
def diagram_generate():
    sid  = _sid()
    sess = _sess(sid)
    body = request.get_json(force=True)
    prompt = (body.get("prompt") or "").strip()
    if not prompt:
        return _json_resp({"error": "Empty prompt"}, 400)
    try:
        llm = get_llm()
        # ──────────────────────────────────────────────────────────────
        # PROMPT UNIFIÉ : matplotlib (flowchart_tool) UNIQUEMENT.
        # Plus aucun Mermaid. Le LLM peut renvoyer :
        #   • un JSON de clarification (needs_clarification=true)
        #   • un diagram_spec (rendu matplotlib)
        # ──────────────────────────────────────────────────────────────
        msgs       = [SystemMessage(content=UNIVERSAL_DIAGRAM_PROMPT), HumanMessage(content=prompt)]
        draft      = None
        last_error = ""

        for _ in range(3):
            resp = llm.invoke(msgs)
            try:
                parsed = _parse_json_from_response(resp.content)
            except Exception as pe:
                last_error = str(pe); draft = None; continue

            # ── A) Clarification demandée par l'agent ──
            if parsed.get("needs_clarification"):
                questions = parsed.get("questions") or []
                if not isinstance(questions, list) or not questions:
                    questions = ["Pouvez-vous préciser le processus à modéliser ?"]
                sess["diagram_draft"] = None
                sess["messages"].append({
                    "role": "assistant",
                    "content": "Pour générer le diagramme, j'ai besoin de précisions :\n• " + "\n• ".join(questions),
                })
                return _json_resp({
                    "ok": True,
                    "needs_clarification": True,
                    "questions": questions,
                })

            # ── B) Diagram_spec attendu ──
            spec = parsed.get("diagram_spec")
            if not spec or not isinstance(spec, dict):
                last_error = "diagram_spec manquant"
                msgs.append(AIMessage(content=resp.content))
                msgs.append(HumanMessage(content=(
                    "ERREUR: le champ diagram_spec est absent. "
                    "Renvoie UNIQUEMENT un JSON avec diagram_spec (jamais mermaid_code)."
                )))
                draft = None; continue

            # Validation : render matplotlib
            png_b64 = _render_diagram_spec_to_b64(spec)
            if not png_b64:
                last_error = "Rendu matplotlib échoué"
                msgs.append(AIMessage(content=resp.content))
                msgs.append(HumanMessage(content=(
                    f"ERREUR de rendu: {last_error}. "
                    "Verifie les IDs, les coordonnees col/row, et la coherence des edges."
                )))
                draft = None; continue

            draft = {
                "diagram_type": parsed.get("diagram_type", "flowchart"),
                "title":        parsed.get("title", "Diagramme"),
                "diagram_spec": spec,
                "render":       "matplotlib",
            }
            sess["diagram_png_b64"] = png_b64
            break

        if draft is None:
            return _json_resp({"error": f"Génération échouée : {last_error}"}, 500)

        sess["diagram_draft"] = draft
        sess["messages"].append({"role": "assistant", "content": "Aperçu du diagramme prêt."})
        return _json_resp({
            "ok":      True,
            "draft":   draft,
            "has_png": bool(sess.get("diagram_png_b64")),
        })
    except Exception as e:
        import traceback; traceback.print_exc()
        return _json_resp({"error": str(e)}, 500)


@app.route("/api/diagram/confirm", methods=["POST"])
def diagram_confirm():
    sid  = _sid()
    sess = _sess(sid)
    body = request.get_json(force=True)
    draft = sess.get("diagram_draft") or {}
    # Detect engine: body takes priority, then draft, then fallback to mermaid
    render = (
        "matplotlib" if body.get("diagram_spec") or draft.get("render") == "matplotlib"
        else "mermaid"
    )

    if render == "matplotlib":
        # PNG already generated during /generate — just confirm
        spec = body.get("diagram_spec") or draft.get("diagram_spec") or {}
        if spec and not sess.get("diagram_png_b64"):
            # Re-render if needed (e.g. spec was edited client-side)
            sess["diagram_png_b64"] = _render_diagram_spec_to_b64(spec)
        final = {
            "diagram_type": draft.get("diagram_type", "flowchart"),
            "title":        draft.get("title", "Diagramme"),
            "diagram_spec": spec,
            "render":       "matplotlib",
        }
        sess["diagram_spec"]  = spec
        sess["diagram_render"] = "matplotlib"
    else:
        # Mermaid path
        mermaid_code = body.get("mermaid_code") or draft.get("mermaid_code", "")
        final = {
            "diagram_type": draft.get("diagram_type", "flowchart"),
            "title":        draft.get("title", "Diagramme"),
            "mermaid_code": mermaid_code,
            "render":       "mermaid",
        }
        sess["diagram_mermaid"]  = mermaid_code
        sess["diagram_render"]   = "mermaid"
        sess["diagram_png_b64"]  = None
        try:
            from tools.docx_builder import _mermaid_playwright_png
            png = _mermaid_playwright_png(mermaid_code, width=1600, height=700)
            if png:
                import base64 as _b64
                sess["diagram_png_b64"] = _b64.b64encode(png).decode()
        except Exception:
            pass

    sess["diagram_data"]  = final
    sess["diagram_type"]  = final["diagram_type"]
    sess["diagram_draft"] = None
    sess["messages"].append({
        "role": "assistant",
        "content": f"Diagramme **{final['title']}** confirmé.",
    })
    return _json_resp({
        "ok":      True,
        "diagram": final,
        "has_png": bool(sess.get("diagram_png_b64")),
    })


@app.route("/api/diagram/edit", methods=["POST"])
def diagram_edit():
    sid  = _sid()
    sess = _sess(sid)
    body = request.get_json(force=True)
    prompt  = (body.get("prompt") or "").strip()
    current = sess.get("diagram_data") or sess.get("diagram_draft") or {}
    if not current:
        return _json_resp({"error": "No diagram to edit"}, 400)
    try:
        llm    = get_llm()
        render = current.get("render", sess.get("diagram_render", "mermaid"))

        if render == "matplotlib":
            current_spec = json.dumps(current.get("diagram_spec", {}), ensure_ascii=False)
            resp = llm.invoke([
                SystemMessage(content=(
                    "Tu modifies un DiagramSpec JSON pour une procedure d'entreprise. "
                    "Réponds UNIQUEMENT avec un JSON : "
                    "{\"diagram_type\": \"...\", \"title\": \"...\", \"diagram_spec\": {...}}. "
                    "Aucun texte avant ou après le JSON. "
                    "Conserve tous les IDs existants, ajoute seulement ce qui est demandé."
                )),
                HumanMessage(content=(
                    f"SPEC ACTUEL :\n{current_spec}\n\n"
                    f"MODIFICATION : {prompt}"
                )),
            ])
            parsed = _parse_json_from_response(resp.content)
            spec   = parsed.get("diagram_spec", current.get("diagram_spec", {}))
            png_b64 = _render_diagram_spec_to_b64(spec)
            final = {
                "diagram_type": parsed.get("diagram_type", current.get("diagram_type")),
                "title":        parsed.get("title", current.get("title")),
                "diagram_spec": spec,
                "render":       "matplotlib",
            }
            sess["diagram_spec"]   = spec
            sess["diagram_render"] = "matplotlib"
            if png_b64:
                sess["diagram_png_b64"] = png_b64
        else:
            resp = llm.invoke([
                SystemMessage(content=(
                    "Tu modifies du code Mermaid pour une procedure d'entreprise. "
                    "Réponds UNIQUEMENT avec un JSON : "
                    "{\"diagram_type\": \"...\", \"title\": \"...\", \"mermaid_code\": \"...\"}. "
                    "Aucun texte avant ou après le JSON."
                )),
                HumanMessage(content=(
                    f"CODE ACTUEL :\n```\n{current.get('mermaid_code', '')}\n```\n\n"
                    f"MODIFICATION : {prompt}"
                )),
            ])
            updated = _parse_json_from_response(resp.content)
            final = {
                "diagram_type": updated.get("diagram_type", current.get("diagram_type")),
                "title":        updated.get("title", current.get("title")),
                "mermaid_code": updated.get("mermaid_code", current.get("mermaid_code")),
                "render":       "mermaid",
            }
            sess["diagram_mermaid"] = final["mermaid_code"]

        sess["diagram_data"] = final
        sess["diagram_type"] = final["diagram_type"]
        sess["messages"].append({"role": "assistant", "content": f"Diagramme **{final['title']}** mis à jour."})
        return _json_resp({"ok": True, "diagram": final})
    except Exception as e:
        return _json_resp({"error": str(e)}, 500)


@app.route("/api/diagram/apply-code", methods=["POST"])
def diagram_apply_code():
    """Apply edited Mermaid code directly (no LLM)."""
    sid  = _sid()
    sess = _sess(sid)
    body = request.get_json(force=True)
    code = (body.get("mermaid_code") or "").strip()
    current = sess.get("diagram_data") or {}
    final = {**current, "mermaid_code": code}
    sess["diagram_data"]    = final
    sess["diagram_mermaid"] = code
    return _json_resp({"ok": True, "diagram": final})


@app.route("/api/diagram/png", methods=["GET"])
def diagram_png_download():
    sid  = _sid()
    sess = _sess(sid)
    if not sess.get("diagram_png_b64"):
        return _json_resp({"error": "No PNG"}, 404)
    import base64
    from io import BytesIO
    png = base64.b64decode(sess["diagram_png_b64"])
    return send_file(BytesIO(png), mimetype="image/png",
                     as_attachment=True, download_name="diagram.png")


# ══════════════════════════════════════════════════════════════════
# SECTIONS + DOWNLOAD
# ══════════════════════════════════════════════════════════════════

@app.route("/api/sections", methods=["GET"])
def get_sections():
    sections = load_all_sections()
    result = {
        sid: {
            "titre":            data.get("titre", sid),
            "description":      (data.get("description") or "")[:300],
            "has_tables":       bool(data.get("tables")),
            "has_sous_sections": bool(data.get("sous_sections")),
            "has_diagrams":     bool(data.get("diagrams") or data.get("diagram_pages")),
        }
        for sid, data in sections.items()
    }
    return _json_resp({"sections": result})


@app.route("/api/download/docx", methods=["GET"])
def download_docx():
    sid  = _sid()
    sess = _sess(sid)
    path = sess.get("docx_path")
    if not path or not os.path.exists(path):
        return _json_resp({"error": "DOCX not ready"}, 404)
    return send_file(
        path, as_attachment=True,
        download_name=os.path.basename(path),
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


# ══════════════════════════════════════════════════════════════════
# EXECUTIVE SUMMARY
# ══════════════════════════════════════════════════════════════════

@app.route("/api/executive-summary", methods=["GET"])
def get_executive_summary():
    """Return the structured executive summary for the current session."""
    sid  = _sid()
    sess = _sess(sid)
    summary = sess.get("executive_summary")
    if not summary:
        return _json_resp({"error": "Résumé exécutif non disponible"}, 404)
    return _json_resp({"ok": True, "summary": summary})


@app.route("/api/download/executive-summary", methods=["GET"])
def download_executive_summary():
    """Download the executive summary as a JSON file."""
    sid  = _sid()
    sess = _sess(sid)
    summary = sess.get("executive_summary")
    if not summary:
        return _json_resp({"error": "Résumé exécutif non disponible"}, 404)
    from io import BytesIO
    content = json.dumps(summary, ensure_ascii=False, indent=2).encode("utf-8")
    proc_name = (sess.get("metadata") or {}).get("processus_nom", "procedure") if sess.get("metadata") else "procedure"
    safe_name = re.sub(r"[^\w\s-]", "", proc_name).strip().replace(" ", "_")[:40] or "procedure"
    return send_file(
        BytesIO(content),
        mimetype="application/json",
        as_attachment=True,
        download_name=f"resume_executif_{safe_name}.json",
    )


@app.route("/api/download/executive-summary-docx", methods=["GET"])
def download_executive_summary_docx():
    """Download the executive summary as a professional DOCX document."""
    sid  = _sid()
    sess = _sess(sid)
    docx_path = sess.get("executive_summary_docx_path")
    if not docx_path or not os.path.exists(docx_path):
        return _json_resp({"error": "Document résumé exécutif non disponible"}, 404)
    return send_file(
        docx_path,
        as_attachment=True,
        download_name=os.path.basename(docx_path),
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


@app.route("/api/download/executive-summary-pptx", methods=["GET"])
def download_executive_summary_pptx():
    """Download the executive summary as a professional PPTX presentation."""
    sid  = _sid()
    sess = _sess(sid)
    pptx_path = sess.get("executive_summary_pptx_path")
    if not pptx_path or not os.path.exists(pptx_path):
        return _json_resp({"error": "Présentation résumé exécutif non disponible"}, 404)
    return send_file(
        pptx_path,
        as_attachment=True,
        download_name=os.path.basename(pptx_path),
        mimetype="application/vnd.openxmlformats-officedocument.presentationml.presentation",
    )


# ══════════════════════════════════════════════════════════════════
# SSE STREAM
# ══════════════════════════════════════════════════════════════════

@app.route("/api/stream/<task_id>")
def sse_stream(task_id):
    def generate():
        q = _task_queues.get(task_id)
        if not q:
            yield f"data: {json.dumps({'type': 'error', 'data': {'message': 'Task not found'}})}\n\n"
            return
        while True:
            try:
                event = q.get(timeout=120)
            except queue.Empty:
                yield f"data: {json.dumps({'type': 'ping'})}\n\n"
                continue
            if event is None:
                yield f"data: {json.dumps({'type': 'stream_end'})}\n\n"
                break
            yield f"data: {json.dumps(event)}\n\n"
        _task_queues.pop(task_id, None)

    return Response(
        generate(),
        content_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ══════════════════════════════════════════════════════════════════
# BACKGROUND TASKS
# ══════════════════════════════════════════════════════════════════

def _emit(q: queue.Queue, event_type: str, data: dict):
    q.put({"type": event_type, "data": data})


def _task_analyze_and_plan(sid: str, task_id: str):
    """Analyze examples + plan → return plan for user validation."""
    q    = _task_queues[task_id]
    sess = _sessions[sid]
    sess["cancelled"]       = False
    sess["current_task_id"] = task_id
    try:
        state = _de_state(sess["agent_state"])

        _emit(q, "progress", {"step": "analyze", "text": "Analyse des procédures de référence…"})
        updates = analyze_examples_node(state)
        state   = state.model_copy(update=updates)
        n_ex    = len(state.examples_analysis)
        if n_ex:
            _emit(q, "progress", {"step": "analyze", "text": f"→ {n_ex} exemple(s) analysé(s)"})

        _emit(q, "progress", {"step": "plan", "text": "Planification de la structure…"})
        updates = plan_node(state)
        state   = state.model_copy(update=updates)
        n       = len(state.sections_plan)
        pattern = state.detected_structure or "custom"
        _emit(q, "progress", {"step": "plan", "text": f"→ {n} sections planifiées (pattern : {pattern})"})

        plan_dicts = [
            {
                "section_id":   s.section_id,
                "title":        s.title,
                "section_type": s.section_type,
                "has_diagrams": s.has_diagrams,
                "has_tables":   s.has_tables,
                "instructions": s.instructions,
            }
            for s in state.sections_plan
        ]
        sess["agent_state"]            = state.model_dump()
        sess["plan_to_validate"]       = plan_dicts
        sess["plan_validation_active"] = True
        msg = f"J'ai planifié {n} sections pour votre procédure. Validez le SOMMAIRE ci-dessous."
        sess["messages"].append({"role": "assistant", "content": msg})

        _emit(q, "plan_ready", {
            "plan":          plan_dicts,
            "message":       msg,
            "metadata":      state.metadata.model_dump() if state.metadata else {},
            "improve_mode":  state.improve_mode,
            "improve_target": state.improve_target,
            "matched_source": state.matched_source_file,
        })

    except Exception as e:
        _emit(q, "error", {"message": str(e), "traceback": traceback.format_exc()})
    finally:
        sess["current_task_id"] = None
        q.put(None)


def _task_generate(sid: str, task_id: str):
    """Execute all sections → validate → build DOCX, with cancellation support."""
    q    = _task_queues[task_id]
    sess = _sessions[sid]
    sess["cancelled"]       = False
    sess["current_task_id"] = task_id
    try:
        state = _de_state(sess["agent_state"])
        n     = len(state.sections_plan)
        done_count = 0

        for i in range(n):
            # ── Check cancellation before each section ──────────────
            if sess.get("cancelled"):
                cancelled_msg = (
                    f"Génération annulée après {done_count}/{n} sections. "
                    f"Les sections déjà rédigées sont disponibles dans la barre latérale."
                )
                sess["messages"].append({"role": "assistant", "content": cancelled_msg})
                # Only emit if SSE stream is still open (queue not yet drained by cancel endpoint)
                if task_id in _task_queues:
                    _emit(q, "cancelled", {"message": cancelled_msg, "done": done_count, "total": n})
                return

            sec = state.sections_plan[i]
            _emit(q, "progress", {
                "step": "execute", "current": i + 1, "total": n,
                "title": sec.title,
                "text":  f"({i+1}/{n}) {sec.title}",
            })
            state  = state.model_copy(update={"current_section_index": i})
            updates = execute_section_node(state)
            state  = state.model_copy(update=updates)
            done_count += 1

        # Final cancellation check before expensive validate + docx
        if sess.get("cancelled"):
            cancelled_msg = f"Annulé avant la validation ({done_count}/{n} sections rédigées)."
            sess["messages"].append({"role": "assistant", "content": cancelled_msg})
            if task_id in _task_queues:
                _emit(q, "cancelled", {"message": cancelled_msg, "done": done_count, "total": n})
            return

        _emit(q, "progress", {"step": "validate", "text": "Validation de la cohérence…"})
        state  = state.model_copy(update={"execution_complete": True})
        updates = validate_node(state)
        state  = state.model_copy(update=updates)

        _emit(q, "progress", {"step": "docx", "text": "Assemblage du DOCX…"})
        updates = build_docx_node(state)
        state  = state.model_copy(update=updates)

        sess["agent_state"]     = state.model_dump()
        sess["metadata"]        = state.metadata.model_dump() if state.metadata else None
        sess["procedure_ready"] = True
        sess["docx_path"]       = state.output_docx_path

        sections     = load_all_sections()
        section_list = [{"id": k, "titre": v.get("titre", k)} for k, v in sections.items()]
        done_msg     = f"Procédure générée avec succès ! {n} sections rédigées."
        sess["messages"].append({"role": "assistant", "content": done_msg, "has_docx": True})
        _emit(q, "done", {"message": done_msg, "sections": section_list, "n": n})

        # ── Generate executive summary after DOCX ──────────────────────
        try:
            _emit(q, "progress", {"step": "summary", "text": "Génération du résumé exécutif…"})
            exec_updates = executive_summary_node(state)
            state = state.model_copy(update=exec_updates)
            exec_summary = exec_updates.get("executive_summary", {})
            if exec_summary and not exec_summary.get("error"):
                sess["executive_summary"] = exec_summary
                sess["executive_summary_docx_path"] = exec_updates.get("executive_summary_docx_path")
                sess["executive_summary_pptx_path"] = exec_updates.get("executive_summary_pptx_path")
                _emit(q, "summary_ready", {"summary": exec_summary})
        except Exception as _se:
            pass  # summary failure must never block the main flow

    except Exception as e:
        _emit(q, "error", {"message": str(e), "traceback": traceback.format_exc()})
    finally:
        sess["current_task_id"] = None
        q.put(None)


def _task_executive_summary_only(sid: str, task_id: str):
    """Generate an executive summary directly from user description (no procedure needed)."""
    q    = _task_queues[task_id]
    sess = _sessions[sid]
    sess["cancelled"]       = False
    sess["current_task_id"] = task_id
    try:
        state = _de_state(sess["agent_state"])
        _emit(q, "progress", {"step": "summary", "text": "Génération du résumé exécutif…"})
        updates = executive_summary_node(state)
        exec_summary = updates.get("executive_summary", {})

        if exec_summary and not exec_summary.get("error"):
            sess["executive_summary"] = exec_summary
            sess["executive_summary_docx_path"] = updates.get("executive_summary_docx_path")
            sess["executive_summary_pptx_path"] = updates.get("executive_summary_pptx_path")
            objet = exec_summary.get("objet", "")
            msg   = f"Résumé exécutif généré.{(' — ' + objet) if objet else ''}"
            sess["messages"].append({"role": "assistant", "content": msg})
            _emit(q, "summary_ready", {"summary": exec_summary, "message": msg})
        else:
            err = (exec_summary or {}).get("error", "Erreur inconnue")
            _emit(q, "error", {"message": f"Échec du résumé exécutif : {err}"})

    except Exception as e:
        _emit(q, "error", {"message": str(e), "traceback": traceback.format_exc()})
    finally:
        sess["current_task_id"] = None
        q.put(None)


def _task_pdf_convert(sid: str, task_id: str, user_prompt: str):
    """Full PDF → workspace → DOCX pipeline."""
    q    = _task_queues[task_id]
    sess = _sessions[sid]
    try:
        from app import _pdf_faithful_convert

        pdf_path = sess["uploaded_pdf_path"]
        pdf_name = sess["uploaded_pdf_name"]

        def _cb(msg):
            _emit(q, "progress", {"step": "pdf", "text": msg})

        docx_path, metadata, diagram_map = _pdf_faithful_convert(
            pdf_path, pdf_name, user_changes=user_prompt, progress_cb=_cb,
        )
        sess["metadata"]          = metadata
        sess["procedure_ready"]   = True
        sess["docx_path"]         = docx_path
        sess["uploaded_pdf_path"] = None

        sections     = load_all_sections()
        section_list = [{"id": k, "titre": v.get("titre", k)} for k, v in sections.items()]
        n     = len(sections)
        n_d   = len(diagram_map)
        msg   = f"Conversion terminée : {n} sections extraites, {n_d} diagramme(s) régénéré(s)."
        sess["messages"].append({"role": "assistant", "content": msg, "has_docx": True})
        _emit(q, "done", {"message": msg, "sections": section_list, "n": n})

    except Exception as e:
        _emit(q, "error", {"message": str(e), "traceback": traceback.format_exc()})
    finally:
        q.put(None)


def _task_edit(sid: str, task_id: str, prompt: str):
    """Apply targeted edits to existing procedure."""
    q    = _task_queues[task_id]
    sess = _sessions[sid]
    try:
        _emit(q, "progress", {"step": "edit", "text": "Analyse des modifications demandées…"})

        # Targeted field edits (metadata, text fields)
        llm      = get_llm()
        sections = load_all_sections()
        workspace_summary = json.dumps(
            {k: {"titre": v.get("titre", ""), "description": (v.get("description") or "")[:200]}
             for k, v in sections.items()},
            ensure_ascii=False,
        )
        resp = llm.invoke([
            SystemMessage(content=PDF_TARGETED_EDIT_PROMPT),
            HumanMessage(content=(
                f"WORKSPACE :\n{workspace_summary}\n\n"
                f"MODIFICATION : {prompt}"
            )),
        ])
        changes      = _parse_json_from_response(resp.content)
        applied      = []
        meta_changes = changes.get("metadata_changes", {})

        for sc in changes.get("section_changes", []):
            sec_path = os.path.join(WORKSPACE_DIR, f"{sc.get('section_id', '')}.json")
            if os.path.exists(sec_path):
                with open(sec_path, encoding="utf-8") as f:
                    content = json.load(f)
                content[sc.get("field", "description")] = sc.get("new_value", "")
                with open(sec_path, "w", encoding="utf-8") as f:
                    json.dump(content, f, ensure_ascii=False, indent=2)
                applied.append(f"Section `{sc.get('section_id')}` mise à jour")

        # Editor agent for prose / structural changes
        _emit(q, "progress", {"step": "editor", "text": "Agent éditeur en cours…"})
        state = _de_state(sess.get("agent_state"))
        ctx   = state.user_input if state else ""
        sections_list = "\n".join(f"- {k}: {v.get('titre', '?')}" for k, v in sections.items())
        editor_prompt = EDITOR_PROMPT.format(sections_list=sections_list, process_context=ctx)
        agent  = create_react_agent(llm, tools=FILE_TOOLS, prompt=editor_prompt)
        result = agent.invoke({"messages": [HumanMessage(content=prompt)]})
        editor_response = "Modification effectuée."
        for msg in reversed(result.get("messages", [])):
            if (hasattr(msg, "content") and isinstance(msg.content, str)
                    and msg.content.strip()
                    and not msg.content.startswith("Section '")):
                editor_response = msg.content
                break

        # Rebuild DOCX
        _emit(q, "progress", {"step": "docx", "text": "Reconstruction du DOCX…"})
        if meta_changes:
            cur = sess.get("metadata") or {}
            if isinstance(cur, dict):
                cur.update(meta_changes)
            sess["metadata"] = cur

        meta       = sess.get("metadata") or {}
        proc_name  = meta.get("processus_nom", "procedure") if isinstance(meta, dict) else "procedure"
        safe       = re.sub(r"[^\w\s-]", "", proc_name).strip().replace(" ", "_")[:50] or "procedure"
        out_path   = os.path.join(PROJECT_ROOT, "output", f"{safe}.docx")
        os.makedirs(os.path.join(PROJECT_ROOT, "output"), exist_ok=True)
        logo       = os.path.join(PROJECT_ROOT, "templates", "header_logo.png")
        logo       = logo if os.path.exists(logo) else None
        docx_path  = build_from_workspace(WORKSPACE_DIR, meta, out_path, logo)
        sess["docx_path"] = docx_path

        response = editor_response
        if applied:
            response += "\n\n" + "\n".join(applied)
        sess["messages"].append({"role": "assistant", "content": response, "has_docx": True})
        _emit(q, "done", {"message": response})

    except Exception as e:
        _emit(q, "error", {"message": str(e), "traceback": traceback.format_exc()})
    finally:
        q.put(None)


_VALID_MERMAID_STARTS = (
    # Flowchart / graph
    "flowchart td", "flowchart lr", "flowchart bt", "flowchart rl",
    "graph td", "graph lr", "graph bt", "graph rl",
    # Sequence
    "sequencediagram",
    # State
    "statediagram-v2", "statediagram",
    # Pie
    "pie title", "pie\n", "pie ",
    # Gantt
    "gantt\n", "gantt ",
    # Class
    "classdiagram",
    # ER
    "erdiagram",
    # Mindmap
    "mindmap\n", "mindmap ",
    # Journey
    "journey\n", "journey ",
    # Timeline
    "timeline\n", "timeline ",
    # Git
    "gitgraph\n", "gitgraph ",
    # XY Chart
    "xychart-beta",
    # Quadrant
    "quadrantchart",
    # Kanban
    "kanban\n", "kanban ",
    # Sankey
    "sankey-beta",
    # Requirement
    "requirementdiagram",
    # C4
    "c4context", "c4container", "c4component", "c4dynamic",
    # Block / Architecture (newer Mermaid)
    "block-beta", "architecture-beta",
    # ZenUML / Radar
    "zenuml\n", "zenuml ",
)

_RESERVED_IDS = {"end", "options", "default", "subgraph", "style", "click", "direction"}


def _normalize_mermaid_code(code: str) -> str:
    """Convert literal \\n sequences to real newlines, then apply auto-fixes."""
    if not code:
        return code
    if "\\n" in code and "\n" not in code:
        code = code.replace("\\n", "\n")
    code, _ = _auto_fix_mermaid(code)
    return code


def _auto_fix_mermaid(code: str) -> tuple[str, list[str]]:
    """
    Apply automatic fixes to common Mermaid syntax errors before validation.
    Returns (fixed_code, list_of_applied_fixes).

    Fixes applied:
    1. %%{init}%% blocks removed
    2. Unquoted subgraph labels with spaces/parens/accents
    3. Semicolons in node definitions (footnote refs like ;3 after closing paren)
    4. Double-closing ));N patterns (footnote after round node)
    5. Node IDs containing hyphens → underscores
    6. Accented characters in node IDs
    """
    if not code:
        return code, []

    fixes = []
    new_lines = []

    for line in code.split("\n"):
        # ── Fix 1: %%{init}%% and config blocks ──────────────────────
        if line.strip().startswith("%%{"):
            fixes.append(f"Removed forbidden init block: {line.strip()[:60]}")
            continue

        # ── Fix 2: Unquoted subgraph labels ───────────────────────────
        sg_m = re.match(r'^(\s*subgraph\s+)(.+)$', line)
        if sg_m:
            prefix = sg_m.group(1)
            rest   = sg_m.group(2).rstrip()
            if not re.match(r'^[A-Za-z_][A-Za-z0-9_]*(\[".+"\])?$', rest):
                safe_id = re.sub(r'[^A-Za-z0-9]', '_', rest)
                safe_id = re.sub(r'_+', '_', safe_id).strip('_')[:20]
                if not safe_id or not safe_id[0].isalpha():
                    safe_id = "SG_" + safe_id
                escaped = rest.replace('"', '\\"')
                line = f'{prefix}{safe_id}["{escaped}"]'
                fixes.append(f'subgraph auto-quoted: "{rest}" → {safe_id}[...]')

        # ── Fix 3: Semicolons after node closing brackets ─────────────
        # Pattern: nodedef);3 --> or nodedef];2 --> (footnote ref in flow)
        # These come from the LLM appending footnote numbers after node defs
        if re.search(r'[\]\)\}]\s*;\s*\d+\s*-->', line):
            line = re.sub(r'([\]\)\}])\s*;\s*\d+\s*-->', r'\1 -->', line)
            fixes.append("Removed semicolon+digit footnote ref before -->")

        # ── Fix 4: Double closing paren with footnote: ));N ──────────
        # e.g. A(Label (Entité DOI));3 --> B  →  A("Label (Entite DOI)") --> B
        if re.search(r'\)\)\s*;\s*\d+', line):
            line = re.sub(r'\)\)\s*;\s*\d+', '))', line)
            fixes.append("Removed ;N after double closing paren")

        new_lines.append(line)

    fixed = "\n".join(new_lines)

    # ── Fix 5: Hyphens in node IDs ────────────────────────────────────
    def _fix_id_hyphens(m: re.Match) -> str:
        return m.group(1).replace("-", "_") + m.group(2)

    fixed_new = re.sub(
        r'\b([A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+)([\s\[\(\{]|-->|---|~~~)',
        _fix_id_hyphens, fixed
    )
    if fixed_new != fixed:
        fixes.append("Node IDs with hyphens replaced by underscores")
        fixed = fixed_new

    # ── Fix 6: Bare semicolons in flowchart lines (statement separators) ─
    # Mermaid does NOT support ; as statement separator for flowcharts
    # e.g.  A --> B; C --> D  is invalid — split into two lines
    fl_first = fixed.split("\n")[0].lower() if fixed else ""
    if fl_first.startswith(("flowchart", "graph ")):
        new_lines2 = []
        for line in fixed.split("\n"):
            stripped = line.strip()
            # Skip lines that are inside string literals or are subgraph/style/direction
            if (stripped.startswith(("subgraph", "end", "direction", "style", "%%", "classDef", "class "))
                    or not stripped or stripped.startswith("%")):
                new_lines2.append(line)
                continue
            # Split on ; only when it separates two arrow expressions
            if ";" in stripped and "-->" in stripped:
                parts = stripped.split(";")
                indent = line[:len(line) - len(line.lstrip())]
                for part in parts:
                    if part.strip():
                        new_lines2.append(indent + part.strip())
                        fixes.append(f"Split semicolon-separated statements: {stripped[:60]}")
            else:
                new_lines2.append(line)
        fixed = "\n".join(new_lines2)

    return fixed, fixes


def _validate_mermaid_draft(draft: dict) -> tuple[bool, str]:
    """Return (is_valid, error_reason). Structural checks before sending to client."""
    code_raw   = (draft.get("mermaid_code") or "").strip()
    code       = _normalize_mermaid_code(code_raw)
    first_line = code.split("\n")[0].strip()
    fl_lower   = first_line.lower()

    if not code:
        return False, "mermaid_code est vide."

    # ✗ FLOWCHART/GRAPH INTERDIT en sortie Mermaid : doit utiliser flowchart_tool (matplotlib)
    if fl_lower.startswith("flowchart") or fl_lower.startswith("graph "):
        return False, (
            "INTERDIT: les flowcharts/swimlanes/processus DOIVENT utiliser le format diagram_spec "
            "(matplotlib via flowchart_tool), PAS du Mermaid flowchart/graph. "
            "Mermaid n'est autorisé que pour : sequenceDiagram, gantt, stateDiagram-v2, "
            "mindmap, timeline, gitGraph, pie, xychart-beta, quadrantChart, kanban."
        )

    # Accept if first line matches any known start (case-insensitive)
    if not any(fl_lower.startswith(s.lower()) for s in _VALID_MERMAID_STARTS):
        return False, (
            f"Première ligne invalide : '{first_line[:80]}'. "
            "Exemples valides : 'flowchart TD', 'sequenceDiagram', 'gantt', "
            "'classDiagram', 'erDiagram', 'gitGraph', 'stateDiagram-v2', 'pie title …'"
        )

    # Detect reserved IDs used as node names
    for rid in _RESERVED_IDS:
        if re.search(rf'(?<!["\w]){rid}\s*[\[\({{]', code, re.IGNORECASE):
            return False, (
                f"Mot réservé Mermaid '{rid}' utilisé comme ID de nœud. "
                f"Remplace par un alias (ex: 'fin_nod', 'step_end', 'opt1')."
            )

    # Detect remaining unquoted subgraph labels (after auto-fix — should be rare)
    for line in code.split("\n"):
        sg_m = re.match(r'^\s*subgraph\s+(.+)$', line)
        if sg_m:
            rest = sg_m.group(1).strip()
            if not re.match(r'^[A-Za-z_][A-Za-z0-9_]*(\[".+"\])?$', rest):
                return False, (
                    f"Label de subgraph non valide : '{rest[:60]}'. "
                    "Syntaxe requise : `subgraph ID[\"Label affiché\"]` "
                    "ex: `subgraph CLI[\"Client Mail\"]`. "
                    "L'ID ne doit contenir QUE des lettres/chiffres/underscore."
                )

    # Detect multiple Mermaid statements on the same line (common LLM error)
    is_flowchart = fl_lower.startswith(("flowchart", "graph "))
    if is_flowchart:
        for i, line in enumerate(code.split("\n")[1:], start=2):
            stripped = line.strip()
            if not stripped or stripped.startswith("%"):
                continue
            # Two or more --> on the same line (e.g. A --> B C --> D)
            if stripped.count("-->") > 1 and not stripped.startswith("style"):
                return False, (
                    f"Ligne {i} : plusieurs connexions sur la même ligne ({stripped[:60]}). "
                    "Chaque `-->` doit être sur SA PROPRE ligne."
                )

    # Detect swimlane backward connections (node from lane N+1 → node in lane N)
    # This creates spider-web layouts. Detect by mapping subgraph order vs cross-connections.
    if is_flowchart and "subgraph" in code:
        sg_order: dict[str, int] = {}
        sg_nodes: dict[str, str] = {}   # node_id → subgraph_id
        current_sg = None
        current_idx = 0
        for line in code.split("\n"):
            sg_start = re.match(r'^\s*subgraph\s+([A-Za-z_][A-Za-z0-9_]*)', line)
            if sg_start:
                current_sg = sg_start.group(1)
                if current_sg not in sg_order:
                    sg_order[current_sg] = current_idx
                    current_idx += 1
            elif line.strip() == "end":
                current_sg = None
            elif current_sg:
                node_m = re.match(r'^\s*([A-Za-z_][A-Za-z0-9_]*)\s*[\[\(\{]', line)
                if node_m:
                    nid = node_m.group(1)
                    if nid not in ("direction", "style", "classDef"):
                        sg_nodes[nid] = current_sg

        # Check cross-connections declared after subgraphs
        backward_found = []
        for line in code.split("\n"):
            if "-->" not in line or line.strip().startswith(("subgraph", "style", "%", "direction")):
                continue
            arr_m = re.match(r'^\s*([A-Za-z_][A-Za-z0-9_]*).*-->\|?[^|]*\|?\s*([A-Za-z_][A-Za-z0-9_]*)', line)
            if arr_m:
                src_id, dst_id = arr_m.group(1), arr_m.group(2)
                src_sg = sg_nodes.get(src_id)
                dst_sg = sg_nodes.get(dst_id)
                if (src_sg and dst_sg and src_sg != dst_sg
                        and sg_order.get(src_sg, 0) > sg_order.get(dst_sg, 0)):
                    backward_found.append(f"{src_id}({src_sg}) → {dst_id}({dst_sg})")
        if len(backward_found) > 2:
            return False, (
                f"Connexions backward détectées dans le swimlane : {', '.join(backward_found[:3])}. "
                "RÈGLE : les connexions cross-lanes vont uniquement VERS L'AVANT (gauche→droite). "
                "Mets les nœuds de refus/notification dans la lane du refusant. "
                "Utilise un nœud global e([Fin]) HORS des subgraphs pour les terminaisons."
            )

    # Gantt: must have dateFormat
    if fl_lower.startswith("gantt") and "dateformat" not in code.lower():
        return False, "Diagramme gantt sans 'dateFormat YYYY-MM-DD'. Ajoute-la en 2ème ligne."

    # gitGraph: must NOT have direction suffix
    if fl_lower.startswith("gitgraph") and any(
        fl_lower.startswith(f"gitgraph {d}") for d in ("td", "lr", "bt", "rl")
    ):
        return False, "gitGraph ne prend PAS de direction. Utilise 'gitGraph' seul."

    return True, ""


def _build_correction_prompt(error: str) -> str:
    """
    Build a specific self-correction message tailored to the detected Mermaid error.
    Targeted guidance gets better LLM correction than a generic rules list.
    """
    base = f"⛔ Erreur Mermaid : {error}\n\n"

    if "backward" in error.lower() or "connexions backward" in error.lower():
        return base + (
            "CORRECTION REQUISE — Swimlane : connexions uniquement VERS L'AVANT\n\n"
            "RÈGLES STRICTES pour un rendu propre :\n"
            "1. `s([Debut])` et `e([Fin])` HORS de tout subgraph\n"
            "2. Chaque nœud de REFUS est dans la lane de l'acteur qui refuse — jamais dans la lane du demandeur\n"
            "3. Toutes les terminaisons (`rh4 --> e`, `dir4 --> e`, `da5 --> e`) vont vers le `e` global\n"
            "4. AUCUNE flèche ne revient vers une lane à gauche\n\n"
            "STRUCTURE CORRECTE :\n"
            "```\n"
            "flowchart LR\n"
            "    s([Debut])\n"
            "    e([Fin])\n"
            "    subgraph A[\"Acteur 1\"]\n"
            "        direction TB\n"
            "        a1[\"Etape 1\"]\n"
            "        a2{\"Decision ?\"}\n"
            "        a3[\"Refus A (notif)\"]\n"
            "        a1 --> a2\n"
            "        a2 -->|\"Non\"| a3\n"
            "    end\n"
            "    subgraph B[\"Acteur 2\"]\n"
            "        direction TB\n"
            "        b1[\"Traitement\"]\n"
            "    end\n"
            "    s --> a1\n"
            "    a2 -->|\"Oui\"| b1\n"
            "    a3 --> e\n"
            "    b1 --> e\n"
            "```\n"
            "Regénère le JSON complet avec cette structure."
        )

    if "subgraph" in error.lower():
        return base + (
            "CORRECTION REQUISE — Syntaxe obligatoire pour les sous-graphes :\n"
            "  ✅ subgraph ID[\"Label affiché\"]\n"
            "  ✅ subgraph ACTEUR_RH[\"Département RH\"]\n"
            "  ❌ subgraph Département RH          ← espaces interdits\n"
            "  ❌ subgraph Client Mail (Expéditeur) ← parenthèses interdites\n\n"
            "Règle : l'ID doit être [A-Za-z0-9_] uniquement. Le label va dans [\"...\"].\n"
            "Regénère le JSON complet avec tous les subgraph corrigés."
        )
    if "réservé" in error.lower() or "reserved" in error.lower():
        return base + (
            "CORRECTION REQUISE — Mots réservés Mermaid interdits comme IDs :\n"
            "  ❌ end, options, default, subgraph, style, graph\n"
            "  ✅ fin_nod, opt1, result_node, step_final\n"
            "Remplace TOUS les nœuds avec ces IDs réservés et regénère le JSON."
        )
    if "plusieurs connexions" in error.lower() or "même ligne" in error.lower():
        return base + (
            "CORRECTION REQUISE — Une seule instruction par ligne :\n"
            "  ❌ A --> B C --> D\n"
            "  ✅ A --> B\\nC --> D\n"
            "  ❌ A --> B style A fill:#fff\n"
            "  ✅ A --> B\\nstyle A fill:#fff\n"
            "Regénère avec chaque `-->` et chaque `style` sur sa PROPRE ligne (\\\\n)."
        )
    if "gantt" in error.lower() and "dateformat" in error.lower():
        return base + (
            "CORRECTION REQUISE — Un gantt DOIT avoir 'dateFormat YYYY-MM-DD' en ligne 2 :\n"
            "  gantt\\n    dateFormat YYYY-MM-DD\\n    title Mon Gantt\\n    ...\n"
            "Regénère le JSON complet avec cette ligne ajoutée."
        )
    if "gitgraph" in error.lower() and "direction" in error.lower():
        return base + (
            "CORRECTION REQUISE — gitGraph ne prend PAS de direction :\n"
            "  ❌ gitGraph TD\n"
            "  ✅ gitGraph\n"
            "Regénère avec 'gitGraph' seul en première ligne."
        )
    if "première ligne" in error.lower():
        return base + (
            "CORRECTION REQUISE — La PREMIÈRE ligne du code doit être le type exact :\n"
            "  flowchart TD | sequenceDiagram | gantt | stateDiagram-v2 | "
            "classDiagram | erDiagram | mindmap | pie title ... | gitGraph\n"
            "Aucun texte, commentaire ou %%{init}%% avant cette ligne.\n"
            "Regénère le JSON complet."
        )
    if "json" in error.lower():
        return base + (
            "CORRECTION REQUISE — JSON invalide détecté. Règles strictes :\n"
            "• mermaid_code sur UNE SEULE ligne JSON : vrais sauts de ligne → \\\\n\n"
            "• Guillemets dans les labels → \\\\\"\n"
            "• Pas de virgule après le dernier élément\n"
            "Réponds UNIQUEMENT avec {\"diagram_type\":\"...\",\"title\":\"...\",\"mermaid_code\":\"...\"}."
        )
    # Generic fallback
    return base + (
        "Règles de correction :\n"
        "• Subgraphs : `subgraph ID[\"Label\"]` (ID alphanumérique, label entre \\\"\\\")\n"
        "• IDs : lettres/chiffres/underscore uniquement (pas d'espace, trait d'union, accent)\n"
        "• Une instruction par ligne (\\\\n entre chaque)\n"
        "• Mots réservés interdits : end, options, default, graph, style, subgraph\n"
        "Regénère le JSON complet corrigé."
    )


def _task_analyze_uploaded_doc(sid: str, task_id: str, prompt: str):
    """
    Analyze an uploaded PDF/DOCX procedure.
    Routes to: executive summary, diagram, or follow-up Q&A.
    The full conversation history is injected so the agent understands
    references like "cette procédure" or "le document uploadé".
    """
    from agents.graph import _detect_doc_intent, analyze_uploaded_doc_node
    q    = _task_queues[task_id]
    sess = _sessions[sid]
    sess["cancelled"]       = False
    sess["current_task_id"] = task_id
    try:
        doc_name = sess.get("uploaded_doc_name", "document")
        doc_text = sess.get("uploaded_doc_text", "")

        # ── Re-extract text if missing or errored ─────────────────────
        # Mirrors the logic in analyze_uploaded_doc_node so the diagram
        # branch also gets valid text even if upload-time extraction failed.
        if (not doc_text or doc_text.startswith("ERROR")) and doc_name:
            doc_path = os.path.join(EXAMPLES_DIR, f"upload_{doc_name}")
            if os.path.exists(doc_path):
                ext = os.path.splitext(doc_name)[1].lower()
                try:
                    if ext == ".pdf":
                        doc_text = extract_pdf_full(doc_path, max_chars=40000)
                    else:
                        doc_text = extract_docx_text_server(doc_path)
                    # Persist back to session so follow-up messages don't re-extract
                    sess["uploaded_doc_text"] = doc_text
                    print(f"[_task_analyze_uploaded_doc] Re-extracted {len(doc_text)} chars")
                except Exception as e:
                    print(f"[_task_analyze_uploaded_doc] Re-extraction failed: {e}")

        if not doc_text or doc_text.startswith("ERROR"):
            _emit(q, "error", {
                "message": (
                    f"Impossible d'extraire le texte de « {doc_name} ». "
                    "Vérifiez que le fichier n'est pas protégé ou corrompu."
                )
            })
            return

        # ── Build conversation history for context ────────────────────
        conv_history = [
            {"role": m["role"], "content": m["content"]}
            for m in sess.get("messages", [])
            if m.get("content")
        ]

        # ── Detect intent with keyword matching ───────────────────────
        intent = _detect_doc_intent(prompt, conv_history)

        _emit(q, "progress", {"step": "doc_analysis", "text": f"Analyse du document « {doc_name} »…"})

        # ── DIAGRAM ───────────────────────────────────────────────────
        if intent == "diagram_only":
            enriched_prompt = (
                f"## Procédure source : {doc_name}\n\n"
                f"Génère un diagramme swimlane (flowchart) qui représente le processus "
                f"décrit dans ce document. Identifie les acteurs (colonnes), les étapes "
                f"(lignes), les décisions (losanges) et les flux entre eux.\n\n"
                f"Demande de l'utilisateur : {prompt}\n\n"
                f"---\n\n"
                f"Contenu du document :\n{doc_text[:12000]}"
            )
            _run_diagram_generation(sid, q, enriched_prompt)
            return

        # ── SUMMARY + FOLLOWUP: delegate to graph node ────────────────
        state = _de_state(sess.get("agent_state"))
        state = state.model_copy(update={
            "user_input":           prompt,
            "uploaded_doc_text":    doc_text,
            "uploaded_doc_name":    doc_name,
            "conversation_history": conv_history,
        })

        updates = analyze_uploaded_doc_node(state)
        state   = state.model_copy(update=updates)
        sess["agent_state"] = state.model_dump()

        summary = updates.get("executive_summary", {})

        # ── FOLLOW-UP answer ──────────────────────────────────────────
        if intent == "followup":
            answer = summary.get("followup_answer", "Je n'ai pas pu répondre à cette question.")
            sess["messages"].append({"role": "assistant", "content": answer})
            _emit(q, "done", {"message": answer})
            return

        # ── EXECUTIVE SUMMARY ─────────────────────────────────────────
        if summary and not summary.get("error"):
            sess["executive_summary"]           = summary
            sess["executive_summary_docx_path"] = updates.get("executive_summary_docx_path")
            sess["executive_summary_pptx_path"] = updates.get("executive_summary_pptx_path")

            objet = summary.get("objet", "")
            msg   = f"Résumé exécutif généré pour **{doc_name}**.{(' — ' + objet) if objet else ''}"
            sess["messages"].append({"role": "assistant", "content": msg})

            _emit(q, "progress", {"step": "doc_analysis", "text": "✓ Résumé exécutif généré"})
            _emit(q, "summary_ready", {
                "summary": summary,
                "message": msg,
                "has_docx": bool(sess.get("executive_summary_docx_path")),
                "has_pptx": bool(sess.get("executive_summary_pptx_path")),
            })
        else:
            err = (summary or {}).get("error", "Erreur inconnue")
            _emit(q, "error", {"message": f"Échec de l'analyse : {err}"})

    except Exception as e:
        _emit(q, "error", {"message": str(e), "traceback": traceback.format_exc()})
    finally:
        sess["current_task_id"] = None
        q.put(None)


def _run_diagram_generation(sid: str, q: queue.Queue, enriched_prompt: str) -> bool:
    """
    Core diagram generation loop — shared by _task_diagram_only and
    _task_analyze_uploaded_doc (diagram branch).

    Uses UNIVERSAL_DIAGRAM_PROMPT + matplotlib render, with up to 3 retries.
    Emits progress/diagram_preview/diagram_clarification SSE events.
    Returns True if a diagram was produced, False on total failure.
    """
    from prompts.prompts import UNIVERSAL_DIAGRAM_PROMPT
    sess      = _sessions[sid]
    llm       = get_llm()
    MAX_RETRIES = 2

    messages = [
        SystemMessage(content=UNIVERSAL_DIAGRAM_PROMPT),
        HumanMessage(content=enriched_prompt),
    ]

    draft      = None
    last_error = ""
    last_raw   = ""

    for attempt in range(MAX_RETRIES + 1):
        if attempt == 0:
            _emit(q, "progress", {"step": "diagram", "text": "Génération du diagramme…"})
        else:
            _emit(q, "progress", {"step": "diagram",
                "text": f"Correction automatique (essai {attempt}/{MAX_RETRIES})…"})
            messages.append(AIMessage(content=last_raw))
            messages.append(HumanMessage(content=(
                f"ERREUR : {last_error}\n\n"
                "Renvoie UNIQUEMENT un JSON avec diagram_spec valide. "
                "Vérifie : IDs uniques, edges référençant des nœuds existants, "
                "col/row cohérents, structure Pydantic respectée."
            )))

        resp     = llm.invoke(messages)
        last_raw = resp.content

        try:
            parsed = _parse_json_from_response(last_raw)
        except Exception as parse_err:
            last_error = f"JSON non parseable : {str(parse_err)[:120]}"
            continue

        # ── A) Clarification requested ──
        if parsed.get("needs_clarification"):
            questions = parsed.get("questions") or ["Pouvez-vous préciser le processus à modéliser ?"]
            if not isinstance(questions, list):
                questions = [str(questions)]
            msg = "Pour générer le diagramme, j'ai besoin de précisions :\n• " + "\n• ".join(questions)
            sess["messages"].append({"role": "assistant", "content": msg})
            _emit(q, "diagram_clarification", {"questions": questions, "message": msg})
            return False  # wait for user

        # ── B) diagram_spec expected ──
        spec = parsed.get("diagram_spec")
        if not spec or not isinstance(spec, dict):
            last_error = "diagram_spec manquant ou invalide"
            continue

        png_b64 = _render_diagram_spec_to_b64(spec)
        if not png_b64:
            last_error = "Rendu matplotlib échoué (vérifie les coordonnées et IDs)"
            continue

        draft = {
            "diagram_type": parsed.get("diagram_type", "flowchart"),
            "title":        parsed.get("title", "Diagramme"),
            "diagram_spec": spec,
            "render":       "matplotlib",
        }
        sess["diagram_png_b64"] = png_b64
        break

    # ── Fallback if all retries failed ──
    if draft is None:
        _emit(q, "progress", {"step": "diagram",
            "text": f"⚠️ Erreur persistante après {MAX_RETRIES + 1} essais : {last_error[:100]}"})
        fallback_spec = {
            "title": "Diagramme générique (à compléter)",
            "swimlanes": [],
            "nodes": [
                {"id":"start","label":"Début","shape":"oval","col":0,"row":0,"preset":"pink","w_frac":0.45,"h_frac":0.42},
                {"id":"s1","label":"Étape 1","shape":"rect","col":0,"row":1,"preset":"pink"},
                {"id":"s2","label":"Étape 2","shape":"rect","col":0,"row":2,"preset":"blue"},
                {"id":"s3","label":"Étape 3","shape":"rect","col":0,"row":3,"preset":"blue"},
                {"id":"end","label":"Fin","shape":"oval","col":0,"row":4,"preset":"blue","w_frac":0.45,"h_frac":0.42},
            ],
            "edges": [
                {"src":"start","dst":"s1"}, {"src":"s1","dst":"s2"},
                {"src":"s2","dst":"s3"},   {"src":"s3","dst":"end"},
            ],
            "col_width": 2.5, "row_height": 1.1, "dpi": 150, "outer_border": True,
        }
        png_b64 = _render_diagram_spec_to_b64(fallback_spec)
        draft = {
            "diagram_type": "flowchart",
            "title":        "Diagramme générique (à compléter)",
            "diagram_spec": fallback_spec,
            "render":       "matplotlib",
        }
        sess["diagram_png_b64"] = png_b64

    sess["diagram_draft"] = draft
    msg = f"Diagramme prêt : **{draft.get('title', 'Diagramme')}**. Vérifiez l'aperçu ci-dessous."
    sess["messages"].append({"role": "assistant", "content": msg})
    _emit(q, "diagram_preview", {"draft": draft, "message": msg})
    return True


def _task_diagram_only(sid: str, task_id: str, prompt: str):
    """
    Generate a standalone diagram via flowchart_tool (matplotlib).
    Builds an enriched prompt from KB context then delegates to _run_diagram_generation.
    """
    q    = _task_queues[task_id]
    sess = _sessions[sid]
    MAX_RETRIES = 2

    try:
        state = _de_state(sess["agent_state"])

        # ── Build enriched prompt with KB / improve-mode context ──────
        enriched_prompt = prompt
        context_parts: list[str] = []

        if state.improve_mode and state.matched_source_file:
            fpath = os.path.join(EXAMPLES_DIR, state.matched_source_file)
            if os.path.exists(fpath):
                if state.matched_source_file.lower().endswith(".pdf"):
                    src_text = extract_pdf_full(fpath, max_chars=12000)
                else:
                    src_text = extract_docx_text_server(fpath)
                if src_text and not src_text.startswith("ERROR"):
                    context_parts.append(
                        f"## Document de référence : {state.matched_source_file}\n"
                        f"Ce diagramme doit être basé sur / être une amélioration de ce document :\n\n"
                        f"{src_text[:8000]}"
                    )
        elif state.examples_analysis:
            summaries = [
                f"- {ex.filename}: {ex.summary}" for ex in state.examples_analysis
                if ex.summary
            ]
            if summaries:
                context_parts.append(
                    "## Procédures de référence disponibles dans la base de connaissances\n"
                    + "\n".join(summaries)
                )

        if context_parts:
            enriched_prompt = "\n\n".join(context_parts) + "\n\n## Demande\n" + prompt

        _run_diagram_generation(sid, q, enriched_prompt)

    except Exception as e:
        _emit(q, "error", {"message": str(e), "traceback": traceback.format_exc()})
    finally:
        q.put(None)


# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    # Le reloader Flask redémarre le process quand des fichiers du venv changent (pydantic, langgraph…)
    # ce qui TUE les threads de génération en cours (procédure / diagramme).
    # On garde donc le reloader DÉSACTIVÉ par défaut.
    debug = os.environ.get("FLASK_DEBUG", "0") not in ("0", "false", "False")
    use_reloader = os.environ.get("FLASK_RELOAD", "0") not in ("0", "false", "False")
    app.run(debug=debug, use_reloader=use_reloader, host="0.0.0.0", port=5001, threaded=True)
