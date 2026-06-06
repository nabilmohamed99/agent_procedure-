"""
Test : reproduction du flow problematique (image utilisateur 1) avec via
gauches qui creent le grand balayage. Le sanitizer doit clamp serre + rendu
compact comme les references Entreprise Demo.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tools.flowchart_tool import render_spec_to_bytes, validate_spec

# Spec qui imite ce que le LLM a genere dans l'image utilisateur
# (avec backward loops via la gauche du diagramme)
spec = {
    "title": "Processus d'Achat d'une Carte SIM",
    "swimlanes": [
        {"label": "Client",            "col": 0, "fill": "#F5F5F5"},
        {"label": "Agent Commercial",  "col": 1, "fill": "#F5F5F5"},
        {"label": "Système d'Info",    "col": 2, "fill": "#F5F5F5"},
        {"label": "Stock SIM",         "col": 3, "fill": "#F5F5F5"},
    ],
    "nodes": [
        {"id":"start","label":"Début","shape":"oval","col":0,"row":0,
         "w_frac":0.45,"h_frac":0.42},
        {"id":"exp","label":"Exprime besoin","shape":"rect","col":0,"row":1},
        {"id":"prop","label":"Propose offres","shape":"rect","col":1,"row":1},
        {"id":"choi","label":"Choisit offre","shape":"rect","col":0,"row":2},
        {"id":"verif","label":"Vérifie éligibilité\net identité","shape":"rect","col":1,"row":3},
        {"id":"si","label":"Interroge SI","shape":"rect","col":2,"row":3},
        {"id":"d_el","label":"Éligible ?","shape":"diamond","col":2,"row":4,"w_frac":0.6,"h_frac":0.65},
        {"id":"rej","label":"Notifie rejet\néligibilité","shape":"rect","col":1,"row":5},
        {"id":"fin_rej","label":"Fin","shape":"oval","col":0,"row":5,"w_frac":0.45,"h_frac":0.42},
        {"id":"stock","label":"Vérifie dispo stock","shape":"rect","col":3,"row":5},
        {"id":"d_st","label":"Stock dispo ?","shape":"diamond","col":3,"row":6,"w_frac":0.6,"h_frac":0.65},
        {"id":"ind","label":"Notifie stock\nindisponible","shape":"rect","col":1,"row":7},
        {"id":"fin_ind","label":"Fin","shape":"oval","col":0,"row":7,"w_frac":0.45,"h_frac":0.42},
        {"id":"prel","label":"Prélève SIM","shape":"rect","col":3,"row":7},
        {"id":"sel","label":"Sélectionne SIM\nphysique","shape":"rect","col":1,"row":8},
        {"id":"act","label":"Demande activation","shape":"rect","col":1,"row":9},
        {"id":"trait","label":"Traite activation","shape":"rect","col":2,"row":9},
        {"id":"d_ac","label":"Activée ?","shape":"diamond","col":2,"row":10,"w_frac":0.6,"h_frac":0.65},
        {"id":"ech","label":"Notifie échec","shape":"rect","col":1,"row":11},
        {"id":"conf","label":"Confirme activation","shape":"rect","col":2,"row":11},
        {"id":"rem","label":"Remet SIM activée","shape":"rect","col":1,"row":12},
        {"id":"pay","label":"Effectue paiement","shape":"rect","col":0,"row":13},
        {"id":"end","label":"Fin","shape":"oval","col":0,"row":14,"w_frac":0.45,"h_frac":0.42},
    ],
    "edges": [
        {"src":"start","dst":"exp"},
        {"src":"exp","dst":"prop","label":"Demande"},
        {"src":"prop","dst":"choi","label":"Choix"},
        {"src":"choi","dst":"verif","label":"Valide offre"},
        {"src":"verif","dst":"si","label":"Vérifier"},
        {"src":"si","dst":"d_el"},
        {"src":"d_el","dst":"rej","label":"Non","exit_dir":"left","enter_dir":"right"},
        {"src":"rej","dst":"fin_rej","exit_dir":"left","enter_dir":"right"},
        {"src":"d_el","dst":"stock","label":"Oui","exit_dir":"right","enter_dir":"top"},
        {"src":"stock","dst":"d_st"},
        {"src":"d_st","dst":"ind","label":"Non","exit_dir":"left","enter_dir":"right"},
        {"src":"ind","dst":"fin_ind","exit_dir":"left","enter_dir":"right"},
        {"src":"d_st","dst":"prel","label":"Oui"},
        {"src":"prel","dst":"sel","label":"SIM prélevée","exit_dir":"left","enter_dir":"right"},
        {"src":"sel","dst":"act"},
        {"src":"act","dst":"trait","label":"Activer"},
        {"src":"trait","dst":"d_ac"},
        {"src":"d_ac","dst":"ech","label":"Non","exit_dir":"left","enter_dir":"right"},
        {"src":"d_ac","dst":"conf","label":"Oui"},
        {"src":"conf","dst":"rem","label":"Confirme","exit_dir":"left","enter_dir":"right"},
        {"src":"rem","dst":"pay","label":"SIM activée","exit_dir":"left","enter_dir":"right"},
        {"src":"pay","dst":"end"},
    ],
    "outer_border": True,
}

warns = validate_spec(spec)
print(f"=== Validation warnings ({len(warns)}) ===")
for w in warns:
    print(f"  - {w.encode('ascii', errors='replace').decode('ascii')}")

png = render_spec_to_bytes(spec)
out = "tests/output_workflows/_test_orange_style.png"
os.makedirs(os.path.dirname(out), exist_ok=True)
with open(out, "wb") as f:
    f.write(png)
print(f"\nSaved: {out} ({len(png)} bytes)")
