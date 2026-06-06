# Procedure DeepAgent - Demo publique

Ce document remplace l'ancienne documentation interne. Il ne contient aucune
cle API, aucun proxy prive et aucun exemple client reel.

## Objectif

Presenter un agent capable de generer des procedures professionnelles pour
n'importe quelle organisation a partir d'une consigne en langage naturel.

## Provider LLM

Par defaut, le projet utilise `langchain_nvidia_ai_endpoints.ChatNVIDIA` avec
le modele `z-ai/glm-5.1`.

Variables utiles :

```powershell
$env:NVIDIA_API_KEY="votre-cle"
$env:NVIDIA_MODEL="z-ai/glm-5.1"
$env:LLM_TEMPERATURE="1"
$env:LLM_TOP_P="1"
$env:LLM_MAX_TOKENS="16384"
```

## Format de sortie

L'agent produit un DOCX avec :

- page de garde et metadonnees ;
- sections adaptees au contexte ;
- roles et responsabilites ;
- developpement du processus ;
- controles, KPI et enregistrements ;
- diagrammes quand ils sont demandes.
