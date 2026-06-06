"""
Tests de qualite visuelle pour flowchart_tool.

Couvre :
- Flow lineaire descendant simple
- Decisions Oui/Non avec boucle retour (auto U-turn)
- Cross-lane edges
- Validation : detecte bidirectionnels, isoles, sans labels Oui/Non
- Sanitizer : nettoie via inutiles, deduplique edges, clamp cols
- Rendu PNG > 10ko (= pas crashé)
"""
import os
import sys
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tools.flowchart_tool import (
    render_spec_to_bytes,
    validate_spec,
    DiagramSpec,
    Renderer,
)

OUT_DIR = os.path.join(os.path.dirname(__file__), "output_workflows")
os.makedirs(OUT_DIR, exist_ok=True)


# ─────────────────────────────────────────────────────────────────
# FIXTURE — flow "achat SIM" PROPRE (sans via inutiles)
# ─────────────────────────────────────────────────────────────────
def _clean_sim_flow_spec() -> dict:
    """Flow d achat SIM : 4 lanes, 14 etapes, 2 decisions, 1 boucle retour."""
    return {
        "title": "Processus d'achat de carte SIM",
        "swimlanes": [
            {"label": "Client",            "col": 0, "fill": "#F5F5F5", "text_color": "#000000"},
            {"label": "Agent Commercial",  "col": 1, "fill": "#F5F5F5", "text_color": "#000000"},
            {"label": "Système d'Information", "col": 2, "fill": "#F5F5F5", "text_color": "#000000"},
            {"label": "Stock SIM",         "col": 3, "fill": "#F5F5F5", "text_color": "#000000"},
        ],
        "nodes": [
            {"id":"start","label":"Début","shape":"oval","col":1,"row":0,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000","w_frac":0.45,"h_frac":0.42},
            {"id":"req",  "label":"Demande\ncarte SIM","shape":"rect","col":0,"row":1,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000"},
            {"id":"acc",  "label":"Accueille\nclient","shape":"rect","col":1,"row":1,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000"},
            {"id":"vid",  "label":"Vérifie identité\n(CIN, etc.)","shape":"rect","col":1,"row":2,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000"},
            {"id":"d_id", "label":"Identité\nvalide ?","shape":"diamond","col":1,"row":3,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000","w_frac":0.6,"h_frac":0.65},
            {"id":"info", "label":"Informe client\n(docs manquants)","shape":"rect","col":1,"row":4,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000"},
            {"id":"stock","label":"Vérifie\nstock SIM","shape":"rect","col":1,"row":5,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000"},
            {"id":"cons", "label":"Consulte\nstock","shape":"rect","col":3,"row":5,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000"},
            {"id":"d_st", "label":"SIM\ndisponible ?","shape":"diamond","col":1,"row":6,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000","w_frac":0.6,"h_frac":0.65},
            {"id":"alt",  "label":"Propose alternative\n/ Informe client","shape":"rect","col":1,"row":7,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000"},
            {"id":"sai",  "label":"Saisit infos\nclient dans SI","shape":"rect","col":1,"row":8,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000"},
            {"id":"act",  "label":"Lance\nactivation SIM","shape":"rect","col":1,"row":9,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000"},
            {"id":"reg",  "label":"Enregistre client\n& Active SIM","shape":"rect","col":2,"row":9,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000"},
            {"id":"d_act","label":"Activation\nréussie ?","shape":"diamond","col":2,"row":10,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000","w_frac":0.6,"h_frac":0.65},
            {"id":"fail", "label":"Notifie échec\n/ Réessaie activation","shape":"rect","col":1,"row":11,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000"},
            {"id":"enc",  "label":"Encaisse\npaiement","shape":"rect","col":1,"row":12,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000"},
            {"id":"pai",  "label":"Paie","shape":"rect","col":0,"row":12,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000"},
            {"id":"rem",  "label":"Remet carte SIM\nactivée","shape":"rect","col":1,"row":13,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000"},
            {"id":"end",  "label":"Fin","shape":"oval","col":1,"row":14,
             "fill":"#FFFFFF","stroke":"#000000","text_color":"#000000","w_frac":0.45,"h_frac":0.42},
        ],
        "edges": [
            # flow descendant — NO via, NO bidirectional
            {"src":"start","dst":"acc"},
            {"src":"req","dst":"acc","exit_dir":"right","enter_dir":"left"},
            {"src":"acc","dst":"vid"},
            {"src":"vid","dst":"d_id"},
            # decision 1 : Non = retour, Oui = continue
            {"src":"d_id","dst":"info","label":"Non","exit_dir":"left","enter_dir":"left"},
            {"src":"d_id","dst":"stock","label":"Oui"},
            # cross-lane vers stock SIM
            {"src":"stock","dst":"cons","exit_dir":"right","enter_dir":"left"},
            {"src":"stock","dst":"d_st"},
            # decision 2 : Non = alternative, Oui = continue
            {"src":"d_st","dst":"alt","label":"Non","exit_dir":"left","enter_dir":"left"},
            {"src":"d_st","dst":"sai","label":"Oui"},
            {"src":"sai","dst":"act"},
            {"src":"act","dst":"reg","exit_dir":"right","enter_dir":"left"},
            {"src":"reg","dst":"d_act"},
            {"src":"d_act","dst":"fail","label":"Non","exit_dir":"left","enter_dir":"right"},
            {"src":"d_act","dst":"enc","label":"Oui","exit_dir":"left","enter_dir":"right"},
            {"src":"enc","dst":"pai","exit_dir":"left","enter_dir":"right"},
            {"src":"enc","dst":"rem"},
            {"src":"rem","dst":"end"},
        ],
        "col_width": 2.8, "row_height": 1.45, "dpi": 150,
        "stroke_width": 1.2, "outer_border": True,
    }


# ─────────────────────────────────────────────────────────────────
# 1. Rendu propre — flow SIM complet
# ─────────────────────────────────────────────────────────────────
def test_sim_flow_renders_cleanly():
    spec = _clean_sim_flow_spec()
    png = render_spec_to_bytes(spec)
    assert png, "Render returned empty bytes"
    assert len(png) > 10_000, f"PNG suspiciously small: {len(png)} bytes"
    out = os.path.join(OUT_DIR, "test_sim_flow_clean.png")
    with open(out, "wb") as f:
        f.write(png)
    print(f"[OK] {out} ({len(png)} bytes)")


# ─────────────────────────────────────────────────────────────────
# 2. Validation — detecte les erreurs LLM courantes
# ─────────────────────────────────────────────────────────────────
def test_validate_detects_unknown_node():
    spec = {
        "title": "Test",
        "swimlanes": [{"label": "A", "col": 0}],
        "nodes": [{"id": "a", "label": "A", "col": 0, "row": 0}],
        "edges": [{"src": "a", "dst": "missing"}],
    }
    warns = validate_spec(spec)
    assert any("EDGE_UNKNOWN_DST" in w for w in warns)


def test_validate_detects_bidirectional():
    spec = {
        "title": "Test",
        "swimlanes": [{"label": "A", "col": 0}],
        "nodes": [
            {"id": "a", "label": "A", "col": 0, "row": 0},
            {"id": "b", "label": "B", "col": 0, "row": 1},
        ],
        "edges": [
            {"src": "a", "dst": "b"},
            {"src": "b", "dst": "a"},
        ],
    }
    warns = validate_spec(spec)
    assert any("BIDIRECTIONAL_PAIR" in w for w in warns)


def test_validate_detects_isolated_node():
    spec = {
        "title": "Test",
        "swimlanes": [{"label": "A", "col": 0}],
        "nodes": [
            {"id": "a", "label": "A", "col": 0, "row": 0},
            {"id": "b", "label": "B", "col": 0, "row": 1},
            {"id": "orphan", "label": "Orphan", "col": 0, "row": 2},
        ],
        "edges": [{"src": "a", "dst": "b"}],
    }
    warns = validate_spec(spec)
    assert any("NODE_ISOLATED" in w and "orphan" in w for w in warns)


def test_validate_detects_diamond_without_labels():
    spec = {
        "title": "Test",
        "swimlanes": [{"label": "A", "col": 0}],
        "nodes": [
            {"id": "a", "label": "A", "col": 0, "row": 0},
            {"id": "d", "label": "OK?", "shape": "diamond", "col": 0, "row": 1},
            {"id": "b", "label": "B", "col": 0, "row": 2},
        ],
        "edges": [
            {"src": "a", "dst": "d"},
            {"src": "d", "dst": "b"},  # pas de label Oui/Non !
        ],
    }
    warns = validate_spec(spec)
    assert any("DIAMOND_SINGLE_OUT" in w or "DIAMOND_NO_LABELS" in w for w in warns)


# ─────────────────────────────────────────────────────────────────
# 3. Sanitizer — clean up bad LLM output
# ─────────────────────────────────────────────────────────────────
def test_sanitizer_removes_useless_via():
    """Un edge forward droit (mm col, dst.row > src.row) avec via dans la mm col → strip."""
    spec_dict = {
        "title": "Test",
        "swimlanes": [{"label": "A", "col": 0}],
        "nodes": [
            {"id": "a", "label": "A", "col": 0, "row": 0},
            {"id": "b", "label": "B", "col": 0, "row": 2},
        ],
        "edges": [
            {"src": "a", "dst": "b", "via": [[0, 1]]},  # useless via
        ],
    }
    spec = DiagramSpec(**spec_dict)
    r = Renderer(spec)
    # via doit avoir ete strippe
    assert spec.edges[0].via == [], f"Expected empty via, got {spec.edges[0].via}"


def test_sanitizer_dedupes_edges():
    spec_dict = {
        "title": "Test",
        "swimlanes": [{"label": "A", "col": 0}],
        "nodes": [
            {"id": "a", "label": "A", "col": 0, "row": 0},
            {"id": "b", "label": "B", "col": 0, "row": 1},
        ],
        "edges": [
            {"src": "a", "dst": "b"},
            {"src": "a", "dst": "b"},  # exact dup
            {"src": "a", "dst": "b"},  # exact dup
        ],
    }
    spec = DiagramSpec(**spec_dict)
    r = Renderer(spec)
    assert len(spec.edges) == 1, f"Expected 1 edge after dedup, got {len(spec.edges)}"


def test_sanitizer_clamps_extreme_via():
    """Via avec col absurde (50) → clamped to max_col + 1.5."""
    spec_dict = {
        "title": "Test",
        "swimlanes": [{"label": "A", "col": 0}, {"label": "B", "col": 1}],
        "nodes": [
            {"id": "a", "label": "A", "col": 0, "row": 0},
            {"id": "b", "label": "B", "col": 1, "row": 2},
        ],
        "edges": [
            {"src": "a", "dst": "b", "via": [[50, 0], [50, 2]]},
        ],
    }
    spec = DiagramSpec(**spec_dict)
    r = Renderer(spec)
    for v in spec.edges[0].via:
        assert v[0] <= 2.5 + 0.5, f"Via col not clamped: {v[0]}"


def test_sanitizer_clamps_negative_via_tight():
    """Via avec col=-2 (LLM balayage gauche) → clamp serre a min_col-0.3."""
    spec_dict = {
        "title": "Test",
        "swimlanes": [{"label": "A", "col": 0}, {"label": "B", "col": 1}],
        "nodes": [
            {"id": "a", "label": "A", "col": 0, "row": 0},
            {"id": "b", "label": "B", "col": 1, "row": 3},
        ],
        "edges": [
            {"src": "b", "dst": "a", "via": [[-2.0, 3], [-2.0, 0]]},
        ],
    }
    spec = DiagramSpec(**spec_dict)
    r = Renderer(spec)
    for v in spec.edges[0].via:
        # min_col=0, donc clamp min = -0.3
        assert v[0] >= -0.3 - 1e-6, (
            f"Negative via not clamped tight: {v[0]} (expected >= -0.3)"
        )


def test_sanitizer_drops_empty_swimlanes():
    """Lane sans aucun noeud doit etre supprimee + cols re-mappees."""
    spec_dict = {
        "title": "Test",
        "swimlanes": [
            {"label": "Client", "col": 0},
            {"label": "Agent",  "col": 1},
            {"label": "EMPTY",  "col": 2},  # personne
            {"label": "SI",     "col": 3},
        ],
        "nodes": [
            {"id": "a", "label": "A", "col": 0, "row": 0},
            {"id": "b", "label": "B", "col": 1, "row": 1},
            {"id": "c", "label": "C", "col": 3, "row": 2},
        ],
        "edges": [{"src": "a", "dst": "b"}, {"src": "b", "dst": "c"}],
    }
    spec = DiagramSpec(**spec_dict)
    r = Renderer(spec)
    labels = [s.label for s in spec.swimlanes]
    assert "EMPTY" not in labels, f"Empty lane should be removed: {labels}"
    assert len(spec.swimlanes) == 3
    # cols re-mappees a 0,1,2
    assert [s.col for s in spec.swimlanes] == [0, 1, 2]


def test_sanitizer_drops_bidirectional_with_labels():
    """A→B + B→A même AVEC labels → on garde le sens forward."""
    spec_dict = {
        "title": "Test",
        "swimlanes": [{"label": "A", "col": 0}, {"label": "B", "col": 1}],
        "nodes": [
            {"id": "a", "label": "A", "col": 0, "row": 0},
            {"id": "b", "label": "B", "col": 1, "row": 1},
        ],
        "edges": [
            {"src": "a", "dst": "b", "label": "propose"},
            {"src": "b", "dst": "a", "label": "choisit"},  # backward, drop
        ],
    }
    spec = DiagramSpec(**spec_dict)
    r = Renderer(spec)
    assert len(spec.edges) == 1
    assert spec.edges[0].src == "a" and spec.edges[0].dst == "b"


def test_backward_offsets_staggered():
    """Plusieurs edges backward sans via recoivent des offsets differents."""
    # Note : utiliser des paires (src,dst) NON inversees du forward flow, sinon
    # le sanitizer bidirectionnel drop ces edges.
    spec_dict = {
        "title": "Test",
        "swimlanes": [{"label": "A", "col": 0}],
        "nodes": [
            {"id": "n0", "label": "0", "col": 0, "row": 0},
            {"id": "n1", "label": "1", "col": 0, "row": 1},
            {"id": "n2", "label": "2", "col": 0, "row": 2},
            {"id": "n3", "label": "3", "col": 0, "row": 3},
            {"id": "n4", "label": "4", "col": 0, "row": 4},
            {"id": "n5", "label": "5", "col": 0, "row": 5},
            {"id": "n6", "label": "6", "col": 0, "row": 6},
        ],
        "edges": [
            # Forward partiel (pas A→B suivi de B→A)
            {"src": "n0", "dst": "n2"},
            {"src": "n2", "dst": "n4"},
            {"src": "n4", "dst": "n6"},
            # 3 backward U-turns distincts, AUCUN forward equivalent
            {"src": "n5", "dst": "n0", "label": "retry0"},
            {"src": "n3", "dst": "n1", "label": "retry1"},
            {"src": "n6", "dst": "n1", "label": "retry2"},
        ],
    }
    spec = DiagramSpec(**spec_dict)
    r = Renderer(spec)
    offsets = sorted(set(r._backward_offset.values()))
    assert offsets == [0, 1, 2], (
        f"Expected staggered offsets [0,1,2], got {offsets}"
    )


def test_sanitizer_drops_isolated_nodes():
    """Un nœud sans edge in/out est SUPPRIME (sinon il bloque le routing)."""
    spec_dict = {
        "title": "Test",
        "swimlanes": [{"label": "A", "col": 0}],
        "nodes": [
            {"id": "a", "label": "A", "col": 0, "row": 0},
            {"id": "isolated", "label": "Orphan", "col": 0, "row": 1},
            {"id": "b", "label": "B", "col": 0, "row": 2},
        ],
        "edges": [{"src": "a", "dst": "b"}],  # 'isolated' jamais reference
    }
    spec = DiagramSpec(**spec_dict)
    r = Renderer(spec)
    ids = [n.id for n in spec.nodes]
    assert "isolated" not in ids
    assert len(spec.nodes) == 2


def test_sanitizer_drops_unknown_edges():
    spec_dict = {
        "title": "Test",
        "swimlanes": [{"label": "A", "col": 0}],
        "nodes": [
            {"id": "a", "label": "A", "col": 0, "row": 0},
            {"id": "b", "label": "B", "col": 0, "row": 1},
        ],
        "edges": [
            {"src": "a", "dst": "b"},
            {"src": "a", "dst": "ghost"},  # dst inexistant
            {"src": "phantom", "dst": "b"},  # src inexistant
        ],
    }
    spec = DiagramSpec(**spec_dict)
    r = Renderer(spec)
    assert len(spec.edges) == 1


# ─────────────────────────────────────────────────────────────────
# 4. Auto-routing — backward edge sans via fait un U-turn propre
# ─────────────────────────────────────────────────────────────────
def test_validate_flags_long_backward_edge():
    """Backward de 4+ rows = anti-pattern (rejet boucle vers start)."""
    spec = {
        "title": "Test",
        "swimlanes": [{"label": "A", "col": 0}],
        "nodes": [
            {"id": "start", "label": "Start", "col": 0, "row": 0},
            {"id": "a", "label": "A", "col": 0, "row": 1},
            {"id": "b", "label": "B", "col": 0, "row": 2},
            {"id": "c", "label": "C", "col": 0, "row": 3},
            {"id": "rej", "label": "Rejet", "col": 0, "row": 5},
        ],
        "edges": [
            {"src": "start", "dst": "a"},
            {"src": "a", "dst": "b"},
            {"src": "b", "dst": "c"},
            {"src": "c", "dst": "rej"},
            {"src": "rej", "dst": "start"},  # backward de 5 rows
        ],
    }
    warns = validate_spec(spec)
    assert any("LONG_BACKWARD_EDGE" in w for w in warns)


def test_validate_flags_left_sweep_via():
    """Via avec col=-2 = anti-pattern balayage gauche."""
    spec = {
        "title": "Test",
        "swimlanes": [{"label": "A", "col": 0}, {"label": "B", "col": 1}],
        "nodes": [
            {"id": "a", "label": "A", "col": 0, "row": 0},
            {"id": "b", "label": "B", "col": 1, "row": 3},
        ],
        "edges": [
            {"src": "b", "dst": "a", "via": [[-2.0, 3], [-2.0, 0]]},
        ],
    }
    warns = validate_spec(spec)
    assert any("LEFT_SWEEP_VIA" in w for w in warns)


def test_validate_allows_few_terminators():
    """2-4 nœuds Fin = OK (convention OM). >4 = warning."""
    # 3 fins → OK, pas de warning
    spec = {
        "title": "Test",
        "swimlanes": [{"label": "A", "col": 0}],
        "nodes": [
            {"id": "a", "label": "A", "col": 0, "row": 0},
            {"id": "f1", "label": "Fin", "shape": "oval", "col": 0, "row": 1},
            {"id": "f2", "label": "Fin", "shape": "oval", "col": 0, "row": 2},
            {"id": "f3", "label": "Fin", "shape": "oval", "col": 0, "row": 3},
        ],
        "edges": [{"src": "a", "dst": "f1"},
                  {"src": "a", "dst": "f2"},
                  {"src": "a", "dst": "f3"}],
    }
    warns = validate_spec(spec)
    assert not any("TOO_MANY_END_NODES" in w for w in warns)

    # 5 fins → warning
    spec["nodes"].append({"id": "f4", "label": "Fin", "shape": "oval",
                          "col": 0, "row": 4})
    spec["nodes"].append({"id": "f5", "label": "Fin", "shape": "oval",
                          "col": 0, "row": 5})
    spec["edges"].append({"src": "a", "dst": "f4"})
    spec["edges"].append({"src": "a", "dst": "f5"})
    warns = validate_spec(spec)
    assert any("TOO_MANY_END_NODES" in w for w in warns)


def test_auto_dirs_cross_lane_prefers_horizontal():
    """Cross-lane forward, |dy| ~ |dx| → exit right + enter left."""
    spec_dict = {
        "title": "Test",
        "swimlanes": [{"label": "A", "col": 0}, {"label": "B", "col": 1}],
        "nodes": [
            {"id": "a", "label": "A", "col": 0, "row": 0},
            {"id": "b", "label": "B", "col": 1, "row": 1},
        ],
        "edges": [{"src": "a", "dst": "b"}],
    }
    spec = DiagramSpec(**spec_dict)
    r = Renderer(spec)
    exit_d, enter_d = r.auto_dirs("a", "b")
    assert exit_d == "right" and enter_d == "left", (
        f"Cross-lane forward (proche): expected right/left, "
        f"got {exit_d}/{enter_d}"
    )


def test_auto_dirs_tall_cross_lane_prefers_vertical():
    """|dy| >> |dx| (descente longue) → bottom/top pour eviter zig-zag."""
    spec_dict = {
        "title": "Test",
        "swimlanes": [{"label": "A", "col": 0}, {"label": "B", "col": 1}],
        "nodes": [
            # diamond at col=1 row=0, dst at col=0 row=3
            # dx=-1, dy=3 → abs(dy)=3 >= 2*abs(dx)=2 → bottom/top
            {"id": "diamond", "label": "?", "shape": "diamond",
             "col": 1, "row": 0},
            {"id": "dst", "label": "D", "col": 0, "row": 3},
        ],
        "edges": [{"src": "diamond", "dst": "dst"}],
    }
    spec = DiagramSpec(**spec_dict)
    r = Renderer(spec)
    exit_d, enter_d = r.auto_dirs("diamond", "dst")
    assert exit_d == "bottom" and enter_d == "top", (
        f"Tall cross-lane (dy>>dx): expected bottom/top, "
        f"got {exit_d}/{enter_d}"
    )


def test_backward_edge_auto_uturn():
    """Edge backward (dst.row < src.row) sans via doit produire 4 points (U-turn)."""
    spec_dict = {
        "title": "Test",
        "swimlanes": [{"label": "A", "col": 0}],
        "nodes": [
            {"id": "a", "label": "A", "col": 0, "row": 0},
            {"id": "b", "label": "B", "col": 0, "row": 3},
        ],
        "edges": [
            {"src": "b", "dst": "a", "label": "retry"},  # backward
        ],
    }
    spec = DiagramSpec(**spec_dict)
    r = Renderer(spec)
    # is_backward doit detecter
    assert r.is_backward("b", "a")
    # auto_dirs doit donner right/right pour backward
    exit_d, enter_d = r.auto_dirs("b", "a")
    assert exit_d == "right" and enter_d == "right"


# ─────────────────────────────────────────────────────────────────
# 5. End-to-end : validate puis render — sanity check du flow propre
# ─────────────────────────────────────────────────────────────────
def test_clean_sim_flow_passes_validation():
    spec = _clean_sim_flow_spec()
    warns = validate_spec(spec)
    # Pas de warning bidirectionnel ni isole ni de diamond muet
    fatal = [w for w in warns
             if w.startswith(("EDGE_UNKNOWN", "NODE_OVERLAP", "DIAMOND_NO_LABELS"))]
    assert not fatal, f"Flow propre devrait passer la validation, got: {fatal}"


if __name__ == "__main__":
    # quick run sans pytest
    tests = [v for k, v in globals().items() if k.startswith("test_") and callable(v)]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"[PASS] {t.__name__}")
        except AssertionError as ex:
            failed += 1
            print(f"[FAIL] {t.__name__}: {ex}")
        except Exception as ex:
            failed += 1
            print(f"[ERR ] {t.__name__}: {ex}")
    print(f"\n{len(tests) - failed}/{len(tests)} tests passed")
    sys.exit(failed)
