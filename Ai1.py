"""WorkMate AI - desktop AI coworker.

Start the application:
    .venv\\Scripts\\python.exe Ai1.py        (or double-click run_workmate.bat)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    import PySide6  # noqa: F401
except ImportError:
    sys.stderr.write(
        "PySide6 is not installed for this Python interpreter.\n"
        "Run:  python -m pip install -r requirements.txt\n"
        "or start WorkMate with run_workmate.bat (uses the project's .venv).\n")
    sys.exit(1)

from workmate.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
