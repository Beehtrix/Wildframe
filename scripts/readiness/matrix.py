#!/usr/bin/env python3
"""Generate docs/PRODUCTION_READINESS.md + docs/production_readiness.json.

The coverage matrix is introspected from the repo; nothing is hand-listed.
Static (AST / regex) only, so it runs in the stdlib-plus-PyYAML contract job.

    python scripts/readiness/matrix.py            # rewrite both files (adds new fix commits from git)
    python scripts/readiness/matrix.py --check    # exit 1 if either file is stale (no git needed)
    python scripts/readiness/matrix.py --refresh-issues   # snapshot closed bug issues (needs `gh`)

Marker grammar (one line, any comment leader ``#`` or ``//``) is documented in
docs/PRODUCTION_READINESS.md and rendered from MARKER_DOC below.
"""

# ruff: noqa: E501
from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
MD_PATH = REPO / "docs" / "PRODUCTION_READINESS.md"
JSON_PATH = REPO / "docs" / "production_readiness.json"
INVARIANTS_PATH = REPO / "docs" / "invariants.yaml"
EXEMPT_PATH = REPO / "docs" / "readiness_exempt.yaml"
BUG_ISSUES_PATH = REPO / "docs" / "bug_issues.json"
IMPOSSIBLE_PATH = REPO / "IMPOSSIBLE.md"

ROUTE_COLS = ["authn", "authz", "contract", "fuzz", "ratelimit"]
SERVICE_COLS = ["slo", "dashboard", "trace_id", "readiness", "alembic", "runbook"]
WEB_COLS = ["axe", "lighthouse", "journey"]
SECTIONS = ["routes", "services", "bugs", "invariants", "web", "supply", "compliance"]
SUPPLY_ROWS = ["sbom", "provenance", "digest_pins", "dependabot"]
COMPLIANCE_ROWS = ["dsar_export_e2e", "dsar_delete_e2e", "retention_jobs", "consent_audit"]
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}
SKIP_DIRS = {"node_modules", ".venv", "venv", "__pycache__", ".git", ".next", "dist", "build"}
SELF_FILES = {"tests/contract/test_production_readiness.py", "scripts/readiness/matrix.py"}

DIRECTIVE_RE = re.compile(
    r"^\s*(?:#|//|\*|/\*)\s*(covers|covers-invariant|covers-service|covers-compliance|covers-web|regression):\s*(.+?)\s*(?:\*/)?$",
    re.M,
)
HARNESS_IMPORT_RE = re.compile(r"readiness\.matrix|readiness import matrix")

MARKER_DOC = """\
Every marker is a single comment line in a test file (`#` for Python/shell, `//` for TS/JS).
Comments, not `pytest.mark`, because several service `pytest.ini` files use `--strict-markers`.
Place the line directly above the test (or at module top for a whole file). The generator only
checks that the line exists; the test below it must really do what the column says (AGENTS.md 19.1).

| Section | Marker line | Example |
|---|---|---|
| routes | `# covers: <service-dir> \\| <METHOD> <path> \\| <col>[,<col>]` | `# covers: auth-service \\| POST /api/v1/auth/login \\| authn,fuzz` |
| routes (harness) | `# covers: * \\| * \\| <col>` or `# covers: <service-dir> \\| * \\| <col>` | honoured only if the file imports `scripts.readiness.matrix` (it must iterate `routes()`) |
| services | `# covers-service: <service-dir> \\| trace_id` or `... \\| readiness` | `# covers-service: billing-service \\| trace_id` |
| bug history | `# regression: #<issue-or-PR> [<sha7+>]` | `# regression: #1234` |
| invariants | `# covers-invariant: <ID>` | `# covers-invariant: AUTH-001` |
| web | `// covers-web: <route> \\| <col>[,<col>]` (route `*` = every page) | `// covers-web: /login \\| axe,journey` |
| compliance | `# covers-compliance: <row-id>` | `# covers-compliance: dsar_export_e2e` |

Route columns: `authn` (hit unauthenticated), `authz` (hit as another user/role, IDOR), `contract`
(OpenAPI/schema drift), `fuzz`, `ratelimit` (rate-limit / error shape). `<path>` is the service-local
path shown in the table; `{param}` names are ignored when matching.

Not applicable cells: add an entry to `docs/readiness_exempt.yaml` (`section`, `row`, `column`, `reason`).
It counts as filled, shows as `n/a`, and an entry that matches no row fails the gate.
Cells filled automatically from files (alembic, runbook, readiness, supply chain, web goto/axe in
`apps/web/e2e-real`, lighthouserc) need no marker. Bug history is also filled by an `IMPOSSIBLE.md`
line that mentions the `#N` or the 7+ char sha.
"""


# ----------------------------------------------------------------------------- helpers
def _rel(p: Path) -> str:
    return p.relative_to(REPO).as_posix()


def _walk(root: Path, patterns: list[str]) -> list[Path]:
    out: set[Path] = set()
    for pat in patterns:
        for p in root.glob(pat):
            if p.is_file() and not (SKIP_DIRS & set(p.relative_to(REPO).parts)):
                out.add(p)
    return sorted(out)


def _read(p: Path) -> str:
    return p.read_text(errors="ignore")


def _norm_path(path: str) -> str:
    return re.sub(r"\{[^}]*\}|\$\{[^}]*\}|:[a-z_]+", "{}", path).rstrip("/") or "/"


def services() -> list[str]:
    return sorted(p.name for p in (REPO / "services").iterdir() if (p / "app").is_dir())


# ----------------------------------------------------------------------------- routes (AST)
def _const_str(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = _const_str(node.left), _const_str(node.right)
        return a + b if a is not None and b is not None else None
    return None


def _kw(call: ast.Call, name: str) -> ast.AST | None:
    return next((k.value for k in call.keywords if k.arg == name), None)


class _Module:
    def __init__(self, name: str, tree: ast.Module, is_pkg: bool) -> None:
        self.name = name
        self.routers: dict[str, str] = {}  # var -> prefix
        self.routes: list[tuple[str, str, str]] = []  # (var, METHOD, path)
        self.includes: list[tuple[str, ast.AST, str]] = []  # (receiver, child expr, prefix)
        self.imports: dict[str, tuple[str, str]] = {}  # local -> (module, orig)
        pkg = name if is_pkg else name.rpartition(".")[0]
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    parts = pkg.split(".")
                    parts = parts[: len(parts) - (node.level - 1)] if node.level > 1 else parts
                    base = ".".join(p for p in [*parts, base] if p)
                for a in node.names:
                    self.imports[a.asname or a.name] = (base, a.name)
            elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                fn = node.value.func
                if (getattr(fn, "id", None) or getattr(fn, "attr", None)) == "APIRouter":
                    for t in node.targets:
                        if isinstance(t, ast.Name):
                            self.routers[t.id] = _const_str(_kw(node.value, "prefix")) or ""
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for dec in node.decorator_list:
                    if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)):
                        continue
                    recv = dec.func.value
                    if not isinstance(recv, ast.Name):
                        continue
                    attr = dec.func.attr
                    path = _const_str(dec.args[0]) if dec.args else _const_str(_kw(dec, "path"))
                    if path is None:
                        continue
                    if attr in HTTP_METHODS:
                        self.routes.append((recv.id, attr.upper(), path))
                    elif attr == "api_route":
                        ms = _kw(dec, "methods")
                        if isinstance(ms, (ast.List, ast.Tuple, ast.Set)):
                            for m in ms.elts:
                                if isinstance(m, ast.Constant):
                                    self.routes.append((recv.id, str(m.value).upper(), path))
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "include_router"
                and isinstance(node.func.value, ast.Name)
                and node.args
            ):
                self.includes.append(
                    (node.func.value.id, node.args[0], _const_str(_kw(node, "prefix")) or "")
                )


def _load_service(svc: str) -> dict[str, _Module]:
    root = REPO / "services" / svc
    mods: dict[str, _Module] = {}
    for p in sorted((root / "app").rglob("*.py")):
        if "tests" in p.relative_to(root).parts or "test_" in p.name:
            continue
        rel = p.relative_to(root).with_suffix("")
        parts = list(rel.parts)
        is_pkg = parts[-1] == "__init__"
        if is_pkg:
            parts.pop()
        try:
            mods[".".join(parts)] = _Module(".".join(parts), ast.parse(_read(p)), is_pkg)
        except SyntaxError:
            continue
    return mods


def _resolve(
    mods: dict[str, _Module], mod: str, expr: ast.AST, depth: int = 0
) -> tuple[str, str] | None:
    """Resolve an expression naming a router to (module, var)."""
    if depth > 8 or mod not in mods:
        return None
    m = mods[mod]
    if isinstance(expr, ast.Name):
        if expr.id in m.routers:
            return mod, expr.id
        if expr.id in m.imports:
            src, orig = m.imports[expr.id]
            return _resolve(mods, src, ast.Name(id=orig), depth + 1)
    elif isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
        if expr.value.id in m.imports:
            src, orig = m.imports[expr.value.id]
            target = f"{src}.{orig}" if f"{src}.{orig}" in mods else src
            return _resolve(mods, target, ast.Name(id=expr.attr), depth + 1)
    return None


def service_routes(svc: str) -> tuple[list[tuple[str, str]], int]:
    """(mounted (METHOD, path) list, number of unmounted route decorators)."""
    mods = _load_service(svc)
    found: set[tuple[str, str]] = set()
    used: set[tuple[str, str, str, str]] = set()

    def flatten(mod: str, var: str, pre: str, depth: int = 0) -> None:
        if depth > 8:
            return
        m = mods[mod]
        pfx = pre + m.routers.get(var, "")
        for rv, method, path in m.routes:
            if rv == var:
                found.add((method, pfx + path))
                used.add((mod, rv, method, path))
        for recv, child, q in m.includes:
            if recv == var:
                tgt = _resolve(mods, mod, child)
                if tgt:
                    flatten(tgt[0], tgt[1], pfx + q, depth + 1)

    for mod, m in mods.items():
        for method_route in m.routes:  # routes on the app object itself
            rv, method, path = method_route
            if rv not in m.routers:
                found.add((method, path))
                used.add((mod, rv, method, path))
        for recv, child, q in m.includes:
            if recv not in m.routers:  # app.include_router(...)
                tgt = _resolve(mods, mod, child)
                if tgt:
                    flatten(tgt[0], tgt[1], q)
    total = sum(1 for m in mods.values() for r in m.routes)
    return sorted(found, key=lambda t: (t[1], t[0])), total - len(used)


def routes() -> list[tuple[str, str, str]]:
    """Public helper for harnesses: every mounted (service-dir, METHOD, path)."""
    return [(s, m, p) for s in services() for m, p in service_routes(s)[0]]


# ----------------------------------------------------------------------------- scanning
def _test_files() -> list[Path]:
    py = _walk(REPO, ["**/tests/**/*.py", "**/test_*.py", "**/*_test.py", "tests/**/*.py"])
    js = _walk(
        REPO,
        [
            "apps/web/**/*.spec.ts",
            "apps/web/**/*.test.ts",
            "apps/web/**/*.test.tsx",
            "apps/web/e2e*/**/*.ts",
            "apps/web/**/lighthouserc*",
            "packages/**/*.test.ts",
        ],
    )
    return [p for p in sorted({*py, *js}) if _rel(p) not in SELF_FILES]


def _directives(files: list[Path]) -> list[tuple[str, str, str, bool]]:
    """(kind, args, file, is_harness_file)."""
    out = []
    for p in files:
        text = _read(p)
        harness = bool(HARNESS_IMPORT_RE.search(text))
        for kind, args in DIRECTIVE_RE.findall(text):
            out.append((kind, args, _rel(p), harness))
    return out


def _exemptions() -> dict[tuple[str, str, str], str]:
    if not EXEMPT_PATH.exists():
        return {}
    data = yaml.safe_load(_read(EXEMPT_PATH)) or {}
    return {(e["section"], e["row"], e["column"]): e["reason"] for e in data.get("exempt", [])}


def _cols(s: str) -> list[str]:
    return [c.strip() for c in s.split(",") if c.strip()]


# ----------------------------------------------------------------------------- sections
def build_routes(dirs) -> dict:
    drift = _drift_covered()
    rows = []
    for svc in services():
        for method, path in service_routes(svc)[0]:
            cells: dict[str, str | None] = dict.fromkeys(ROUTE_COLS)
            norm = _norm_path(path)
            for kind, args, f, harness in dirs:
                if kind != "covers":
                    continue
                parts = [a.strip() for a in args.split("|")]
                if len(parts) != 3:
                    continue
                s, mp, cols = parts
                wild = s == "*" or mp == "*"
                if wild and not harness:
                    continue
                if s not in ("*", svc):
                    continue
                if mp != "*":
                    mm, _, pp = mp.partition(" ")
                    if mm.upper() != method or _norm_path(pp) != norm:
                        continue
                for c in _cols(cols):
                    if c in cells and cells[c] is None:
                        cells[c] = f
            if cells["contract"] is None and (svc, norm) in drift:
                cells["contract"] = "tests/contract/test_route_drift.py"
            rows.append({"id": f"{svc} {method} {path}", "cells": cells})
    return {"columns": ROUTE_COLS, "rows": rows}


def _drift_covered() -> set[tuple[str, str]]:
    """Routes whose gateway path is resolved by the frontend route-drift test."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "_drift", REPO / "tests/contract/test_route_drift.py"
    )
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_drift"] = mod
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    got: set[tuple[str, str]] = set()
    for key, src, path in mod.frontend_paths():
        d = mod.SERVICE_DIR_MAP.get(key)
        if d:
            got.add((d, _norm_path(path[len(key) + 1 :])))
    return got


def _health_fn_checks(svc: str) -> str | None:
    for p in sorted((REPO / "services" / svc / "app").rglob("*.py")):
        if "tests" in p.parts:
            continue
        try:
            tree = ast.parse(_read(p))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            ready = any(
                isinstance(d, ast.Call)
                and d.args
                and (_const_str(d.args[0]) or "")
                .rstrip("/")
                .endswith(("/ready", "/readyz", "/readiness"))
                for d in node.decorator_list
            )
            if not ready:
                continue
            for c in ast.walk(node):
                if isinstance(c, ast.Call):
                    name = str(getattr(c.func, "attr", None) or getattr(c.func, "id", ""))
                    if re.search(r"health|check|ping|execute|connect|ready|probe", name, re.I):
                        return _rel(p)
    return None


def build_services(dirs) -> dict:
    rules, rule_tests, dash = [], "", {}
    for f in _walk(
        REPO, ["infrastructure/prometheus/rules/*.yml", "infrastructure/prometheus/rules/*.yaml"]
    ):
        for g in (yaml.safe_load(_read(f)) or {}).get("groups", []):
            for r in g.get("rules", []):
                rules.append((_rel(f), r.get("alert") or r.get("record") or "", json.dumps(r)))
    for f in _walk(
        REPO, ["infrastructure/prometheus/tests/*.yml", "infrastructure/prometheus/tests/*.yaml"]
    ):
        rule_tests += _read(f)
    for f in _walk(REPO, ["infrastructure/grafana/**/*.json"]):
        dash[_rel(f)] = _read(f)
    rows = []
    for svc in services():
        root = REPO / "services" / svc
        cells: dict[str, str | None] = dict.fromkeys(SERVICE_COLS)
        for rf, name, text in rules:
            if re.search(r"slo|burn", name, re.I) and svc in text and name in rule_tests:
                cells["slo"] = f"{rf}#{name}"
                break
        cells["dashboard"] = next(
            (
                f
                for f, t in sorted(dash.items())
                if f'"{svc}"' in t or f'service="{svc}"' in t or svc in Path(f).name
            ),
            None,
        )
        cells["trace_id"] = (
            next(
                (_rel(p) for p in sorted((root / "tests").rglob("*.py")) if "trace_id" in _read(p)),
                None,
            )
            if (root / "tests").is_dir()
            else None
        )
        cells["readiness"] = _health_fn_checks(svc)
        has_ini = (root / "alembic.ini").exists()
        versions = [p for p in root.rglob("versions/*.py") if not SKIP_DIRS & set(p.parts)]
        cells["alembic"] = f"services/{svc}/alembic.ini" if has_ini and versions else None
        rb = REPO / "docs" / "runbooks"
        cells["runbook"] = (
            next(
                (
                    _rel(p)
                    for p in sorted(rb.glob("*.md"))
                    if svc in p.name or svc.replace("-service", "") == p.stem
                ),
                None,
            )
            if rb.is_dir()
            else None
        )
        for kind, args, f, _ in dirs:
            if kind == "covers-service":
                s, _, c = (a.strip() for a in args.partition("|"))
                if s == svc and c in ("trace_id", "readiness") and cells[c] is None:
                    cells[c] = f
        rows.append({"id": svc, "cells": cells})
    return {"columns": SERVICE_COLS, "rows": rows}


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout


def fix_commits() -> list[dict]:
    if _git("rev-parse", "--is-shallow-repository").strip() == "true":
        raise SystemExit(
            "shallow clone: run `git fetch --unshallow` before regenerating bug history"
        )
    out = []
    for rec in _git("log", "--format=%H%x1f%s%x1f%b%x1e").split("\x1e"):
        if not rec.strip():
            continue
        sha, subj, body = (rec.strip("\n").split("\x1f") + ["", ""])[:3]
        if re.match(r"fix", subj, re.I):
            refs = sorted(
                {f"#{n}" for n in re.findall(r"(?<![\w/])#(\d+)", subj + "\n" + body)},
                key=lambda r: int(r[1:]),
            )
            out.append({"sha": sha, "subject": subj, "refs": refs})
    return out


def build_bugs(dirs, previous: list[dict], refresh: bool) -> dict:
    items = {
        r["sha"]: {"sha": r["sha"], "subject": r["subject"], "refs": r["refs"], "kind": "commit"}
        for r in previous
        if r.get("kind") == "commit"
    }
    if refresh:
        for c in fix_commits():
            items.setdefault(c["sha"], {**c, "kind": "commit"})
    issues = json.loads(_read(BUG_ISSUES_PATH)) if BUG_ISSUES_PATH.exists() else []
    covered_refs = {r for i in items.values() for r in i["refs"]}
    for i in issues:
        if f"#{i['number']}" not in covered_refs:
            items[f"issue-{i['number']}"] = {
                "sha": f"issue-{i['number']}",
                "subject": i["title"],
                "refs": [f"#{i['number']}"],
                "kind": "issue",
            }
    tokens: dict[str, str] = {}
    for kind, args, f, _ in dirs:
        if kind == "regression":
            for t in re.findall(r"#\d+|\b[0-9a-f]{7,40}\b", args):
                tokens.setdefault(t, f)
    if IMPOSSIBLE_PATH.exists():
        for t in re.findall(r"#\d+|\b[0-9a-f]{7,40}\b", _read(IMPOSSIBLE_PATH)):
            tokens.setdefault(t, "IMPOSSIBLE.md")
    rows = []
    for key in sorted(items, key=lambda k: (items[k]["kind"], k)):
        it = items[key]
        ev = next((tokens[r] for r in it["refs"] if r in tokens), None)
        if ev is None and it["kind"] == "commit":
            ev = next(
                (
                    f
                    for t, f in sorted(tokens.items())
                    if not t.startswith("#") and it["sha"].startswith(t)
                ),
                None,
            )
        rows.append(
            {
                "id": it["sha"][:10] if it["kind"] == "commit" else it["sha"],
                "sha": it["sha"],
                "kind": it["kind"],
                "subject": it["subject"],
                "refs": it["refs"],
                "cells": {"regression": ev},
            }
        )
    return {"columns": ["regression"], "rows": rows}


def build_invariants(dirs) -> dict:
    data = yaml.safe_load(_read(INVARIANTS_PATH)) if INVARIANTS_PATH.exists() else {}
    cov = {a.strip(): f for k, a, f, _ in dirs if k == "covers-invariant"}
    imp = _read(IMPOSSIBLE_PATH) if IMPOSSIBLE_PATH.exists() else ""
    rows = []
    for inv in (data or {}).get("invariants", []):
        ev = cov.get(inv["id"]) or (
            "IMPOSSIBLE.md" if re.search(rf"\b{re.escape(inv['id'])}\b", imp) else None
        )
        rows.append(
            {
                "id": inv["id"],
                "area": inv.get("area", ""),
                "statement": inv["statement"],
                "cells": {"tested": ev},
            }
        )
    return {"columns": ["tested"], "rows": rows}


def web_pages() -> list[str]:
    base = REPO / "apps/web/src/app"
    out = []
    for p in sorted(base.rglob("page.tsx")):
        parts = [
            x
            for x in p.parent.relative_to(base).parts
            if not (x.startswith("(") and x.endswith(")"))
        ]
        out.append("/" + "/".join(parts))
    return out


def build_web(dirs) -> dict:
    web_tests = [p for p in _test_files() if _rel(p).startswith("apps/web/")]
    gotos: dict[str, list[tuple[str, str]]] = {}  # file -> [(literal route)]
    for p in web_tests:
        text = _read(p)
        gotos[_rel(p)] = [(m, text) for m in re.findall(r"goto\(\s*[`\"']([^`\"'?#]+)", text)]
    lh_urls: list[tuple[str, str]] = []
    for p in sorted((REPO / "apps/web").glob("**/lighthouserc*")) + sorted(
        REPO.glob("lighthouserc*")
    ):
        if SKIP_DIRS & set(p.parts):
            continue
        lh_urls += [
            (_rel(p), u) for u in re.findall(r"https?://[^/\"'\s]+(/[^\"'\s,\]]*)", _read(p))
        ]
    rows = []
    for route in web_pages():
        rx = re.compile("^" + re.sub(r"\\\[[^/]+?\\\]", "[^/]+", re.escape(route)) + "/?$")
        cells: dict[str, str | None] = dict.fromkeys(WEB_COLS)
        for f, hits in sorted(gotos.items()):
            if any(rx.match(re.sub(r"\$\{[^}]*\}", "x", h)) for h, _ in hits):
                text = hits[0][1]
                if "e2e-real" in f and cells["journey"] is None:
                    cells["journey"] = f
                if re.search(r"AxeBuilder|@axe-core|axe-playwright", text) and cells["axe"] is None:
                    cells["axe"] = f
        for f, u in lh_urls:
            if (
                rx.match(re.sub(r"\$\{[^}]*\}", "x", u).rstrip("/") or "/")
                and cells["lighthouse"] is None
            ):
                cells["lighthouse"] = f
        for kind, args, f, _ in dirs:
            if kind == "covers-web":
                r, _, cols = (a.strip() for a in args.partition("|"))
                if r == "*" or _norm_path(r) == _norm_path(route):
                    for c in _cols(cols):
                        if c in cells and cells[c] is None:
                            cells[c] = f
        rows.append({"id": route, "cells": cells})
    return {"columns": WEB_COLS, "rows": rows}


def _grep_files(globs: list[str], rx: str) -> str | None:
    pat = re.compile(rx, re.I)
    for p in _walk(REPO, globs):
        if pat.search(_read(p)):
            return _rel(p)
    return None


def build_supply(dirs) -> dict:
    wf = [".github/workflows/*.yml", ".github/workflows/*.yaml", "scripts/**/*.sh"]
    dockerfiles = _walk(REPO, ["services/*/Dockerfile*", "apps/*/Dockerfile*"])
    unpinned = []
    for p in dockerfiles:
        stages: set[str] = set()
        for line in _read(p).splitlines():
            m = re.match(r"\s*FROM\s+(\S+)(?:\s+AS\s+(\S+))?", line, re.I)
            if not m:
                continue
            if (
                m.group(1) not in stages
                and m.group(1) != "scratch"
                and "@sha256:" not in m.group(1)
            ):
                unpinned.append(f"{_rel(p)}: {line.strip()}")
            if m.group(2):
                stages.add(m.group(2))
    bad_actions = [
        ln
        for p in _walk(REPO, [".github/workflows/*.yml"])
        for ln in _read(p).splitlines()
        if re.match(r"\s*-?\s*uses:\s*[\w./-]+@", ln) and not re.search(r"@[0-9a-f]{40}\b", ln)
    ]
    dep: dict[str, list[str]] = {}
    dp = REPO / ".github/dependabot.yml"
    if dp.exists():
        for u in (yaml.safe_load(_read(dp)) or {}).get("updates", []):
            dep.setdefault(u["package-ecosystem"], []).extend(
                [u.get("directory", "")] + list(u.get("directories", []))
            )
    svc_dirs_covered = all(
        any(d in ("/", f"/services/{s}", "/services/*") for d in dep.get("docker", []))
        for s in services()
        if (REPO / "services" / s / "Dockerfile").exists()
    )
    cells = {
        "sbom": _grep_files(wf, r"\b(syft|cyclonedx|anchore/sbom-action|sbom)\b"),
        "provenance": _grep_files(
            wf, r"\b(cosign|attest-build-provenance|slsa-github-generator|sigstore)\b"
        ),
        "digest_pins": (
            "Dockerfiles+workflows" if dockerfiles and not unpinned and not bad_actions else None
        ),
        "dependabot": (
            ".github/dependabot.yml"
            if {"pip", "npm", "github-actions", "docker"} <= set(dep) and svc_dirs_covered
            else None
        ),
    }
    comp_marks = {a.strip(): f for k, a, f, _ in dirs if k == "covers-compliance"}
    e2e = [
        p
        for p in _test_files()
        if "e2e" in _rel(p).lower()
        and p.suffix == ".py"
        or "e2e" in _rel(p).lower()
        and p.suffix == ".ts"
    ]

    def e2e_has(*words: str) -> str | None:
        return next(
            (_rel(p) for p in e2e if all(re.search(w, _read(p), re.I) for w in words)), None
        )

    prod = [
        p
        for p in _walk(
            REPO, ["services/*/app/**/*.py", "scripts/**/*.py", "packages/sdk/*/**/*.py"]
        )
        if "tests" not in p.parts and "dlq" not in p.name
    ]
    tests = _test_files()

    def prod_and_test(name_rx: str, body_rx: list[str]) -> str | None:
        for p in prod:
            t = _read(p)
            if re.search(name_rx, p.name, re.I) and all(re.search(b, t, re.I) for b in body_rx):
                if any(p.stem in _read(q) for q in tests):
                    return _rel(p)
        return None

    comp = {
        "dsar_export_e2e": e2e_has(r"dsar", r"export"),
        "dsar_delete_e2e": e2e_has(r"dsar", r"delet|eras"),
        "retention_jobs": prod_and_test(r"retention", [r"def "]),
        "consent_audit": next(
            (
                _rel(p)
                for p in prod
                if re.search("consent", p.name, re.I)
                and re.search("audit", _read(p), re.I)
                and any(p.stem in _read(q) for q in tests)
            ),
            None,
        ),
    }
    for k in comp:
        comp[k] = comp[k] or comp_marks.get(k)

    def mk(ids: list[str], c: dict) -> dict:
        return {"columns": ["status"], "rows": [{"id": i, "cells": {"status": c[i]}} for i in ids]}

    return {"supply": mk(SUPPLY_ROWS, cells), "compliance": mk(COMPLIANCE_ROWS, comp)}


# ----------------------------------------------------------------------------- assemble
def generate(frozen: bool) -> dict:
    files = _test_files()
    dirs = _directives(files)
    previous: list[dict] = []
    if JSON_PATH.exists():
        previous = json.loads(_read(JSON_PATH))["sections"]["bugs"]["rows"]
    sup = build_supply(dirs)
    sections = {
        "routes": build_routes(dirs),
        "services": build_services(dirs),
        "bugs": build_bugs(dirs, previous, refresh=not frozen),
        "invariants": build_invariants(dirs),
        "web": build_web(dirs),
        "supply": sup["supply"],
        "compliance": sup["compliance"],
    }
    exempt = _exemptions()
    seen = set()
    for sec, data in sections.items():
        for row in data["rows"]:
            for col in data["columns"]:
                key = (sec, row["id"], col)
                if key in exempt and row["cells"][col] is None:
                    row["cells"][col] = f"n/a: {exempt[key]}"
                    seen.add(key)
                elif key in exempt:
                    seen.add(key)
    stale = sorted(set(exempt) - seen)
    if stale:
        raise SystemExit(f"readiness_exempt.yaml entries match no row/column: {stale}")
    summary = {}
    for sec, data in sections.items():
        for col in data["columns"]:
            filled = sum(1 for r in data["rows"] if r["cells"][col] is not None)
            summary[f"{sec}.{col}"] = {"filled": filled, "total": len(data["rows"])}
    empty = sum(v["total"] - v["filled"] for v in summary.values())
    return {"version": 1, "empty_total": empty, "summary": summary, "sections": sections}


def render_md(data: dict) -> str:
    L = [
        "# Production readiness matrix",
        "",
        "<!-- GENERATED by scripts/readiness/matrix.py. Do not edit; run `python scripts/readiness/matrix.py`. -->",
        "",
        f"Empty cells: **{data['empty_total']}** (goal 0; the CI ratchet in `tests/contract/test_production_readiness.py` "
        "fails if it ever goes up). Source of truth for Phase 2; machine-readable copy in `docs/production_readiness.json`.",
        "",
        "## Marker conventions",
        "",
        MARKER_DOC,
        "## Summary",
        "",
        "| Column | Filled | Total | Empty |",
        "|---|---:|---:|---:|",
    ]
    for k, v in data["summary"].items():
        L.append(f"| {k} | {v['filled']} | {v['total']} | {v['total'] - v['filled']} |")
    titles = {
        "routes": "Routes",
        "services": "Services",
        "bugs": "Bug history",
        "invariants": "Invariants",
        "web": "Web routes",
        "supply": "Supply chain",
        "compliance": "Compliance",
    }
    for sec in SECTIONS:
        d = data["sections"][sec]
        L += [
            "",
            f"## {titles[sec]}",
            "",
            "| Row | " + " | ".join(d["columns"]) + " |",
            "|---|" + "---|" * len(d["columns"]),
        ]
        for r in d["rows"]:
            label = r["id"]
            if sec == "bugs":
                label = f"`{r['id']}` {r['subject']}".replace("|", "\\|")
            elif sec == "invariants":
                label = f"`{r['id']}` {r['statement']}".replace("|", "\\|")
            else:
                label = f"`{label}`"
            cells = [
                "n/a" if (c or "").startswith("n/a") else ("✔" if c else "·")
                for c in (r["cells"][col] for col in d["columns"])
            ]
            L.append(f"| {label} | " + " | ".join(cells) + " |")
    return "\n".join(L) + "\n"


def refresh_issues() -> None:
    raw = subprocess.run(
        [
            "gh",
            "api",
            "--paginate",
            "repos/shobhit727/Wildframe/issues?labels=bug&state=closed&per_page=100",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    arr = [
        i
        for chunk in re.split(r"(?<=\])\s*(?=\[)", raw.strip())
        for i in json.loads(chunk)
        if "pull_request" not in i
    ]
    BUG_ISSUES_PATH.write_text(
        json.dumps(
            sorted(
                [{"number": i["number"], "title": i["title"]} for i in arr],
                key=lambda i: i["number"],
            ),
            indent=0,
        )
        + "\n"
    )


def main() -> int:
    if "--refresh-issues" in sys.argv:
        refresh_issues()
    check = "--check" in sys.argv
    data = generate(frozen=check)
    js, md = json.dumps(data, indent=1, ensure_ascii=False) + "\n", render_md(data)
    if check:
        ok = (
            JSON_PATH.exists()
            and _read(JSON_PATH) == js
            and MD_PATH.exists()
            and _read(MD_PATH) == md
        )
        if not ok:
            print("production readiness matrix is stale: run python scripts/readiness/matrix.py")
        return 0 if ok else 1
    JSON_PATH.write_text(js)
    MD_PATH.write_text(md)
    print(f"empty cells: {data['empty_total']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
