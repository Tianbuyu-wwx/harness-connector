"""Entry point for CLI, MCP, queue worker and restricted child adapters."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from connector.main import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
