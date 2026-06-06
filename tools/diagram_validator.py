"""diagram_validator.py — v4 (Entreprise Demo procedure-agent)
═══════════════════════════════════════════════════════════════════════

Programmatic validator for `diagram_spec` dicts produced by the LLM,
BEFORE they are passed to flowchart_tool.Renderer.

The validator catches the dense-spec / overflow / loop-back / crossing
errors that the LLM consistently makes, and returns a structured report
with `fix_hint` strings the critic/agent can lift verbatim into a retry
prompt.

Public API:
    validate_diagram_spec(spec: dict) -> ValidationReport
    format_report(report: ValidationReport) -> str    # human-readable

The report shape (TypedDict-like):
    {
      "valid": bool,
      "errors":   [{"code": "R3", "node_id": "...", "edge": "src->dst",
                    "fix_hint": "...", "severity": "error"}],
      "warnings": [{"code": "R5", ..., "severity": "warning"}],
      "stats": {"n_nodes": int, "n_edges": int, "n_lanes": int}
    }

Codes map to the MANDATORY RULES section (R1..R10) of
UNIVERSAL_DIAGRAM_PROMPT — keep in sync.
"""
from __future__ import annotations

from typing import Any


def _node_lookup(spec: dict) -> dict[str, dict]:
    return {n["id"]: n for n in spec.get("nodes", []) if isinstance(n, dict) and "id" in n}


def _label_len_excluding_newline(label: str) -> int:
    return max((len(line) for line in str(label).split("\n")), default=0)


def validate_diagram_spec(spec: dict) -> dict[str, Any]:
    """Run all 10 checks against a diagram_spec dict.

    Tolerant to missing top-level keys (treats them as empty containers).
    Never raises — always returns a report.
    """
    errors: list[dict] = []
    warnings: list[dict] = []

    if not isinstance(spec, dict):
        return {
            "valid": False,
            "errors": [{"code": "R0", "node_id": None, "edge": None,
                        "fix_hint": "diagram_spec is not a dict",
                        "severity": "error"}],
            "warnings": [],
            "stats": {"n_nodes": 0, "n_edges": 0, "n_lanes": 0},
        }

    nodes = spec.get("nodes", []) or []
    edges = spec.get("edges", []) or []
    swimlanes = spec.get("swimlanes", []) or []
    nid = _node_lookup(spec)

    # ── R1: auto_size True on every node ──────────────────────────────
    for n in nodes:
        if not isinstance(n, dict):
            continue
        # auto_size now defaults True in the renderer; flag only explicit False
        if n.get("auto_size") is False:
            errors.append({
                "code": "R1",
                "node_id": n.get("id"),
                "edge": None,
                "fix_hint": f"Node '{n.get('id')}': set auto_size=true (or omit it; default is true)",
                "severity": "error",
            })

    # ── R1/R8: w_frac in [0.40, 0.75], h_frac in [0.32, 0.85] ────────
    for n in nodes:
        if not isinstance(n, dict):
            continue
        w = n.get("w_frac")
        h = n.get("h_frac")
        if w is not None:
            try:
                wf = float(w)
                if wf > 0.75:
                    errors.append({
                        "code": "R1",
                        "node_id": n.get("id"),
                        "edge": None,
                        "fix_hint": f"Node '{n.get('id')}': w_frac={wf} > 0.75 — lower it to <=0.75 or remove (auto-size will set it)",
                        "severity": "error",
                    })
                elif wf < 0.40:
                    warnings.append({
                        "code": "R1",
                        "node_id": n.get("id"),
                        "edge": None,
                        "fix_hint": f"Node '{n.get('id')}': w_frac={wf} < 0.40 — node may be too narrow",
                        "severity": "warning",
                    })
            except (TypeError, ValueError):
                pass
        if h is not None:
            try:
                hf = float(h)
                if hf > 0.85:
                    errors.append({
                        "code": "R1",
                        "node_id": n.get("id"),
                        "edge": None,
                        "fix_hint": f"Node '{n.get('id')}': h_frac={hf} > 0.85 — lower it to <=0.85",
                        "severity": "error",
                    })
            except (TypeError, ValueError):
                pass

    # ── R2: label > 25 chars must contain "\n" ────────────────────────
    for n in nodes:
        if not isinstance(n, dict):
            continue
        label = str(n.get("label", ""))
        if _label_len_excluding_newline(label) > 25:
            errors.append({
                "code": "R2",
                "node_id": n.get("id"),
                "edge": None,
                "fix_hint": (f"Node '{n.get('id')}' label '{label[:40]}...' "
                             f"has a line > 25 chars without explicit \\n. "
                             f"Add line breaks at natural word boundaries."),
                "severity": "error",
            })

    # ── R3: loop-back must have via ───────────────────────────────────
    for e in edges:
        if not isinstance(e, dict):
            continue
        src_id = e.get("src")
        dst_id = e.get("dst")
        if src_id not in nid or dst_id not in nid:
            continue
        src_row = float(nid[src_id].get("row", 0))
        dst_row = float(nid[dst_id].get("row", 0))
        if dst_row < src_row - 0.1:  # going up = loop-back
            via = e.get("via") or []
            if not isinstance(via, list) or len(via) < 1:
                errors.append({
                    "code": "R3",
                    "node_id": None,
                    "edge": f"{src_id}->{dst_id}",
                    "fix_hint": (f"Edge {src_id}->{dst_id} is a loop-back "
                                 f"(dst.row={dst_row} < src.row={src_row}) but has no `via`. "
                                 f"Add via=[[-0.7,{src_row}],[-0.7,{dst_row}]] to route through "
                                 f"a left-margin column."),
                    "severity": "error",
                })

    # ── R4: cross-lane edges must have exit_dir + enter_dir ───────────
    for e in edges:
        if not isinstance(e, dict):
            continue
        src_id = e.get("src")
        dst_id = e.get("dst")
        if src_id not in nid or dst_id not in nid:
            continue
        src_col = float(nid[src_id].get("col", 0))
        dst_col = float(nid[dst_id].get("col", 0))
        if abs(src_col - dst_col) >= 0.5:
            exit_d = e.get("exit_dir", "auto")
            enter_d = e.get("enter_dir", "auto")
            if exit_d == "auto" or enter_d == "auto":
                errors.append({
                    "code": "R4",
                    "node_id": None,
                    "edge": f"{src_id}->{dst_id}",
                    "fix_hint": (f"Edge {src_id}->{dst_id} crosses columns "
                                 f"({src_col}->{dst_col}) but uses exit_dir/enter_dir 'auto'. "
                                 f"Set explicit values (e.g. exit_dir='right', enter_dir='left'."),
                    "severity": "error",
                })

    # ── R5: max 6 nodes per lane in same visual band (row +/- 0.5) ───
    from collections import defaultdict
    band_count: dict[tuple[int, int], list[str]] = defaultdict(list)
    for n in nodes:
        if not isinstance(n, dict):
            continue
        try:
            col_band = int(round(float(n.get("col", 0))))
            row_band = int(round(float(n.get("row", 0))))
        except (TypeError, ValueError):
            continue
        band_count[(col_band, row_band)].append(n.get("id"))
    for (c, r), ids in band_count.items():
        if len(ids) > 6:
            errors.append({
                "code": "R5",
                "node_id": None,
                "edge": None,
                "fix_hint": (f"Column {c} row band ~{r} contains {len(ids)} nodes "
                             f"({', '.join(str(i) for i in ids)}) — > 6. "
                             f"Space them more vertically or split into another column."),
                "severity": "error",
            })

    # ── R6: edges from diamond must have non-empty label ──────────────
    for e in edges:
        if not isinstance(e, dict):
            continue
        src_id = e.get("src")
        if src_id not in nid:
            continue
        if nid[src_id].get("shape") == "diamond":
            label = str(e.get("label", "")).strip()
            if not label:
                errors.append({
                    "code": "R6",
                    "node_id": None,
                    "edge": f"{src_id}->{e.get('dst')}",
                    "fix_hint": (f"Edge {src_id}->{e.get('dst')} starts at a diamond decision "
                                 f"but has no label. Add label='Oui' / 'Non' / 'Refus' / ..."),
                    "severity": "error",
                })

    # ── R7: no duplicate (col, row) pairs ─────────────────────────────
    pos_to_nodes: dict[tuple[float, float], list[str]] = defaultdict(list)
    for n in nodes:
        if not isinstance(n, dict):
            continue
        try:
            key = (round(float(n.get("col", 0)), 2), round(float(n.get("row", 0)), 2))
        except (TypeError, ValueError):
            continue
        pos_to_nodes[key].append(n.get("id"))
    for (c, r), ids in pos_to_nodes.items():
        if len(ids) > 1:
            warnings.append({
                "code": "R7",
                "node_id": None,
                "edge": None,
                "fix_hint": (f"Nodes {ids} share the same position (col={c}, row={r}). "
                             f"The renderer will cascade them; consider distinct positions."),
                "severity": "warning",
            })

    # ── R10: edge.src / edge.dst must exist in nodes ──────────────────
    for e in edges:
        if not isinstance(e, dict):
            continue
        src_id = e.get("src")
        dst_id = e.get("dst")
        if src_id not in nid:
            errors.append({
                "code": "R10",
                "node_id": None,
                "edge": f"{src_id}->{dst_id}",
                "fix_hint": f"Edge references unknown source node '{src_id}'.",
                "severity": "error",
            })
        if dst_id not in nid:
            errors.append({
                "code": "R10",
                "node_id": None,
                "edge": f"{src_id}->{dst_id}",
                "fix_hint": f"Edge references unknown destination node '{dst_id}'.",
                "severity": "error",
            })

    # ── Extra: every swimlane referenced by a node exists ─────────────
    if swimlanes:
        lane_cols = {int(s.get("col", -999)) for s in swimlanes if isinstance(s, dict)}
        for n in nodes:
            if not isinstance(n, dict):
                continue
            try:
                col_band = int(round(float(n.get("col", 0))))
            except (TypeError, ValueError):
                continue
            if col_band not in lane_cols and col_band >= 0:
                warnings.append({
                    "code": "R8",
                    "node_id": n.get("id"),
                    "edge": None,
                    "fix_hint": (f"Node '{n.get('id')}' lives in column {col_band} but no swimlane "
                                 f"is declared for that column. Add a swimlane or move the node."),
                    "severity": "warning",
                })

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "stats": {
            "n_nodes": len(nodes),
            "n_edges": len(edges),
            "n_lanes": len(swimlanes),
        },
    }


def format_report(report: dict) -> str:
    """Human-readable summary suitable for embedding in CRITIC_PROMPT input."""
    lines: list[str] = []
    valid = "PASSED" if report.get("valid") else "FAILED"
    stats = report.get("stats", {})
    lines.append(f"Validator: {valid}  (nodes={stats.get('n_nodes')}, "
                 f"edges={stats.get('n_edges')}, lanes={stats.get('n_lanes')})")
    for e in report.get("errors", []) or []:
        lines.append(f"  [error {e.get('code')}] {e.get('fix_hint')}")
    for w in report.get("warnings", []) or []:
        lines.append(f"  [warn  {w.get('code')}] {w.get('fix_hint')}")
    if not (report.get("errors") or report.get("warnings")):
        lines.append("  (no issues)")
    return "\n".join(lines)


def validate_section_diagrams(section_json: dict) -> list[dict]:
    """Convenience helper: extract every diagram_spec from a section JSON and
    validate each, returning a list of reports (one per diagram).

    The section_json shape is the workspace JSON produced by SECTION_WRITER:
        {"diagrams": [{"diagram_spec": {...}, ...}, ...], ...}
    """
    reports: list[dict] = []
    diagrams = section_json.get("diagrams") if isinstance(section_json, dict) else None
    if not isinstance(diagrams, list):
        return reports
    for idx, d in enumerate(diagrams):
        if not isinstance(d, dict):
            continue
        spec = d.get("diagram_spec")
        if not isinstance(spec, dict):
            continue
        r = validate_diagram_spec(spec)
        r["diagram_index"] = idx
        r["title"] = d.get("title", "")
        reports.append(r)
    return reports


if __name__ == "__main__":
    # Self-test with a known-good spec and a known-bad spec
    GOOD = {
        "swimlanes": [
            {"label": "Acteur A", "col": 0},
            {"label": "Acteur B", "col": 1},
        ],
        "nodes": [
            {"id": "start", "label": "Debut", "shape": "oval", "col": 0, "row": 0,
             "w_frac": 0.45, "h_frac": 0.42},
            {"id": "s1", "label": "Faire\nune action", "shape": "rect", "col": 0, "row": 1},
            {"id": "dec", "label": "OK ?", "shape": "diamond", "col": 1, "row": 1,
             "w_frac": 0.6, "h_frac": 0.65},
            {"id": "end", "label": "Fin", "shape": "oval", "col": 1, "row": 2,
             "w_frac": 0.45, "h_frac": 0.42},
        ],
        "edges": [
            {"src": "start", "dst": "s1"},
            {"src": "s1", "dst": "dec", "exit_dir": "right", "enter_dir": "left"},
            {"src": "dec", "dst": "end", "label": "Oui"},
            {"src": "dec", "dst": "s1", "label": "Non", "exit_dir": "left", "enter_dir": "right",
             "via": [[-0.7, 1.0], [-0.7, 1.0]]},
        ],
    }
    BAD = {
        "nodes": [
            {"id": "n1", "label": "Verification de la conformite du dossier achat",
             "shape": "rect", "col": 0, "row": 0, "w_frac": 0.95, "auto_size": False},
            {"id": "n2", "label": "OK ?", "shape": "diamond", "col": 1, "row": 0},
            {"id": "n3", "label": "Suite", "shape": "rect", "col": 0, "row": 1},
        ],
        "edges": [
            {"src": "n1", "dst": "n2"},          # R4: cross-lane sans exit_dir
            {"src": "n2", "dst": "n3"},          # R6: diamond sans label
            {"src": "n3", "dst": "n1"},          # R3: loop-back sans via
            {"src": "n2", "dst": "missing"},     # R10: dst inexistant
        ],
    }
    print("=== GOOD ===")
    print(format_report(validate_diagram_spec(GOOD)))
    print("\n=== BAD ===")
    print(format_report(validate_diagram_spec(BAD)))
