"""
Canonical ADK entry point for agents-cli and ADK runtime.
Exports root_agent pointing to InsightsAnalyst.
"""
import sys
from pathlib import Path

_project_root = Path(__file__).resolve().parent.parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

try:
    from backend.agents.adk_assistant import assistants
except ImportError:
    from agents.adk_assistant import assistants

# Root agent referenced by agents-cli-manifest.yaml
root_agent = assistants.analyst
InsightsAnalyst = assistants.analyst

__all__ = ["root_agent", "InsightsAnalyst"]

