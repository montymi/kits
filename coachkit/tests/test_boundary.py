"""What coachkit may import: itself, the standard library, and for the reminder its push extra."""

import ast
import sys
from pathlib import Path

import coachkit

PACKAGE = Path(coachkit.__file__).parent
# What coachkit may import besides the standard library and itself: the push extra's needs.
ALLOWED = {"coachkit", "anyio", "httpx", "jwt", "cryptography"}


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    return found


def test_coachkit_imports_nothing_of_an_app():
    for path in sorted(PACKAGE.glob("*.py")):
        outside = _imports(path) - ALLOWED - set(sys.stdlib_module_names)
        assert outside == set(), f"coachkit/{path.name} imports {sorted(outside)}"


def test_the_core_needs_only_the_standard_library():
    """Everything but the push (push.py, reminder.py) runs on a bare Python."""
    for path in sorted(PACKAGE.glob("*.py")):
        if path.name in {"push.py", "reminder.py"}:
            continue
        outside = _imports(path) - {"coachkit"} - set(sys.stdlib_module_names)
        assert outside == set(), f"coachkit/{path.name} imports {sorted(outside)}"
