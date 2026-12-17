import os
import sys
from pathlib import Path

# Make `import agent...` work when pytest runs from the repo root.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
# Deterministic tool behaviour for tests (no artificial latency).
os.environ.setdefault("AGENT_TOOL_LATENCY_S", "0")
