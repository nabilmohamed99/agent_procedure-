# Procedure DeepAgent

Procedure DeepAgent est une demo publique de generation de procedures
d'entreprise. L'application prend une description en langage naturel et produit
un document DOCX structure avec sections, roles, controles, indicateurs et
diagrammes de processus.

## Ce qui est inclus

- Pipeline multi-agents avec LangGraph.
- Backend Flask avec streaming Server-Sent Events.
- Generation DOCX avec `python-docx`.
- Generation de resumes executifs DOCX/PPTX.
- Prompts generiques, sans dependance a une organisation specifique.
- Provider LLM par defaut : NVIDIA AI Endpoints avec `z-ai/glm-5.1`.

## Configuration

Ne mettez jamais de cle API dans le code. Configurez-la dans l'environnement :

```powershell
$env:NVIDIA_API_KEY="votre-cle"
$env:NVIDIA_MODEL="z-ai/glm-5.1"
$env:LLM_TEMPERATURE="1"
$env:LLM_TOP_P="1"
$env:LLM_MAX_TOKENS="16384"
```

OpenAI-compatible est aussi possible :

```powershell
$env:LLM_PROVIDER="openai"
$env:OPENAI_API_KEY="votre-cle"
$env:OPENAI_BASE_URL="https://votre-endpoint-compatible/v1"
$env:OPENAI_MODEL="votre-modele"
```

## Installation

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Lancement

```powershell
python flask_app\server.py
```

Ouvrez ensuite l'URL affichee par Flask, generalement
`http://127.0.0.1:5000`.

## Test rapide du modele

```powershell
python scripts\smoke_nvidia.py
```

## Exemple de demande

```text
Genere une procedure de gestion des demandes d'achat pour une entreprise de
services. Le processus couvre la creation de la demande, la validation manager,
le controle budget, la consultation fournisseur, la reception et l'archivage.
Ajoute un diagramme swimlane, un RACI et des KPI.
```

## Hygiene pour repo public

- Les exemples inclus doivent etre fictifs ou anonymises.
- Les dossiers `output/` et `workspace/` sont des artefacts locaux.
- Les uploads utilisateurs ne doivent pas etre commites.
- Toute cle exposee doit etre revoquee et remplacee.
