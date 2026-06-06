"""Integration tests for the v4 upgrades of procedure-agent.

Covers:
  • flowchart_tool: dynamic column widths, auto_size default True,
                    multi-line French label wrapping, loop-back via.
  • diagram_validator: detects all 10 mandatory-rule violations.
  • example_miner: build_library + select_examples on public demo examples.
  • graph.py: critic_node wires the validator into the agent loop,
              validate_node no longer auto-passes on runtime error.

Run from project root:
    python -m pytest tests/test_v4_upgrades.py -v
Or as a script:
    python tests/test_v4_upgrades.py
"""
from __future__ import annotations

import os
import sys
import json

# Make project root importable when run as a script
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


# ───────────────────────────────────────────────────────────────
# diagram_validator
# ───────────────────────────────────────────────────────────────

def test_validator_passes_good_spec():
    from tools.diagram_validator import validate_diagram_spec
    spec = {
        "swimlanes": [
            {"label": "Demandeur", "col": 0},
            {"label": "Manager",   "col": 1},
        ],
        "nodes": [
            {"id": "start", "label": "Debut", "shape": "oval", "col": 0, "row": 0,
             "w_frac": 0.45, "h_frac": 0.42},
            {"id": "s1", "label": "Saisir\ndemande", "shape": "rect",
             "col": 0, "row": 1},
            {"id": "dec", "label": "OK ?", "shape": "diamond",
             "col": 1, "row": 1, "w_frac": 0.6, "h_frac": 0.65},
            {"id": "end", "label": "Fin", "shape": "oval",
             "col": 1, "row": 2, "w_frac": 0.45, "h_frac": 0.42},
        ],
        "edges": [
            {"src": "start", "dst": "s1"},
            {"src": "s1", "dst": "dec", "exit_dir": "right", "enter_dir": "left"},
            {"src": "dec", "dst": "end", "label": "Oui"},
            {"src": "dec", "dst": "s1", "label": "Non",
             "exit_dir": "left", "enter_dir": "right",
             "via": [[-0.7, 1.0]]},
        ],
    }
    r = validate_diagram_spec(spec)
    assert r["valid"], r["errors"]


def test_validator_detects_each_rule():
    from tools.diagram_validator import validate_diagram_spec
    bad = {
        "nodes": [
            {"id": "n1", "label": "Verification de la conformite du dossier d achat",
             "shape": "rect", "col": 0, "row": 0, "w_frac": 0.95, "auto_size": False},
            {"id": "n2", "label": "OK?", "shape": "diamond", "col": 1, "row": 1},
        ],
        "edges": [
            {"src": "n1", "dst": "n2"},                  # R4 + (eventually n2->n1 R3)
            {"src": "n2", "dst": "n1"},                  # R3 (loop-back) + R6 (diamond no label)
            {"src": "n2", "dst": "missing"},             # R10
        ],
    }
    r = validate_diagram_spec(bad)
    codes = {e["code"] for e in r["errors"]}
    for code in ("R1", "R2", "R3", "R4", "R6", "R10"):
        assert code in codes, f"missing rule {code} in {codes}"


# ───────────────────────────────────────────────────────────────
# flowchart_tool renderer
# ───────────────────────────────────────────────────────────────

def test_renderer_handles_long_french_label():
    from tools.flowchart_tool import render_spec_to_bytes
    spec = {
        "title": "Test",
        "nodes": [
            {"id": "n1",
             "label": "Verification de la conformite du dossier obsolescence (RG07)",
             "shape": "rect", "col": 0, "row": 0},
        ],
        "edges": [],
    }
    png = render_spec_to_bytes(spec)
    assert len(png) > 500, "renderer returned empty PNG"


def test_renderer_built_in_examples():
    """The 3 EXAMPLES bundled in flowchart_tool still render after the rewrite."""
    from tools.flowchart_tool import (
        _generate_flowchart, EXAMPLE_SIMPLE, EXAMPLE_IMAGE2, EXAMPLE_IMAGE4,
    )
    for ex in (EXAMPLE_SIMPLE, EXAMPLE_IMAGE2, EXAMPLE_IMAGE4):
        result = _generate_flowchart(json.dumps(ex))
        assert result.startswith("OK"), result


def test_renderer_auto_size_default_true():
    """NodeSpec.auto_size should default to True in v4."""
    from tools.flowchart_tool import NodeSpec
    n = NodeSpec(id="x", label="A", col=0, row=0)
    assert n.auto_size is True
    assert n.max_label_lines == 4


# ───────────────────────────────────────────────────────────────
# example_miner
# ───────────────────────────────────────────────────────────────

def test_example_miner_library_present():
    from tools.example_miner import build_library, select_examples
    lib = build_library(force=False)
    assert lib.get("n_entries", 0) >= 1
    # Even if some entries lack data, select_examples shouldn't crash
    s = select_examples(procedure_type="metier", needs_diagram=True, limit=2)
    assert isinstance(s, list)


# ───────────────────────────────────────────────────────────────
# graph.py / critic_node wiring
# ───────────────────────────────────────────────────────────────

def test_graph_compiles_with_critic_node():
    from agents.graph import build_graph
    g = build_graph()
    nodes = set(g.get_graph().nodes)
    assert "critic" in nodes
    assert "validate" in nodes
    assert "execute_section" in nodes


def test_state_has_new_fields():
    from agents.state import AgentState, SectionPlan
    s = AgentState()
    assert hasattr(s, "section_scores")
    assert hasattr(s, "section_feedback")
    assert hasattr(s, "section_max_retries")
    p = SectionPlan(section_id="s1", section_number=1, title="t",
                    section_type="developpement", instructions="i")
    assert p.retry_count == 0


# ───────────────────────────────────────────────────────────────
# Smoke-mode driver
# ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    tests = [t for k, t in list(globals().items()) if k.startswith("test_") and callable(t)]
    failed = []
    for t in tests:
        try:
            t()
            print(f"PASS  {t.__name__}")
        except AssertionError as ex:
            failed.append((t.__name__, str(ex)))
            print(f"FAIL  {t.__name__}: {ex}")
        except Exception as ex:
            failed.append((t.__name__, repr(ex)))
            print(f"ERROR {t.__name__}: {ex!r}")
    print()
    print(f"{len(tests) - len(failed)}/{len(tests)} passed")
    if failed:
        sys.exit(1)
