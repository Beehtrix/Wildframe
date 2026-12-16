"""Services must take JWT exception types from ``wildframe_auth`` (issue #1303).

python-jose and PyJWT raise unrelated exception hierarchies. While services
``except jose.JWTError`` directly, swapping the verifier underneath (to PyJWT)
would make every ``except`` miss and turn a bad token into a 500. Routing every
import through ``wildframe_auth`` first makes the library swap a one-file change.

ALLOWED is empty: no non-test module imports ``jose`` any more.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JOSE_IMPORT = re.compile(r"^\s*(from\s+jose(\.\w+)*\s+import|import\s+jose)\b", re.M)

ALLOWED: set[str] = set()


def _production_modules():
    for base in ("services", "packages"):
        for path in (ROOT / base).rglob("*.py"):
            rel = path.relative_to(ROOT).as_posix()
            if "/tests/" in rel or "/.venv/" in rel or "/node_modules/" in rel:
                continue
            yield rel, path


def test_no_service_imports_jose_directly():
    offenders = sorted(
        rel
        for rel, path in _production_modules()
        if rel not in ALLOWED and JOSE_IMPORT.search(path.read_text(encoding="utf-8"))
    )
    assert not offenders, (
        "import JWTError/ExpiredSignatureError from wildframe_auth instead of jose: "
        f"{offenders}"
    )


def test_wildframe_auth_exports_the_exception_types_services_need():
    init = (ROOT / "packages/sdk/wildframe_auth/wildframe_auth/__init__.py").read_text()
    assert '"JWTError"' in init and '"ExpiredSignatureError"' in init
