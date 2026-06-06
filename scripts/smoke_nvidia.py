"""Smoke test for the configured NVIDIA chat model.

Usage:
    python scripts/smoke_nvidia.py

Requires NVIDIA_API_KEY in the environment.
"""

import os
import sys

from langchain_core.messages import HumanMessage

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from agents.graph import get_llm


def main() -> None:
    llm = get_llm()
    response = llm.invoke([
        HumanMessage(content=(
            "Reponds en une phrase courte : pret pour generer des procedures "
            "d'entreprise generiques."
        ))
    ])
    print(response.content.strip())


if __name__ == "__main__":
    main()
