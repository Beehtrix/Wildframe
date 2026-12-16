#!/usr/bin/env python3
"""Generate docs/ENV_REFERENCE.md from every service's ``Settings`` class.

Static (AST) extraction only: no service dependencies are imported, so it runs
anywhere, including the contract-test job.

Usage:
    python scripts/gen_env_reference.py            # rewrite docs/ENV_REFERENCE.md
    python scripts/gen_env_reference.py --check    # exit 1 if the file is stale

For each ``services/*/app/core/settings.py`` it records every field of the
``Settings`` class plus the fields inherited from ``ComplianceSettingsMixin``
(``packages/sdk/wildframe_compliance``): name, type, default, description and
whether the setting is required in production.

* Secret-like settings (name matches SECRET/PASSWORD/TOKEN/..., or a URL default
  that embeds credentials) never print their default; a non-empty default is
  shown as ``<required>``.
* Description comes from ``Field(description=...)``, else the comment block
  directly above the field, else a trailing comment.
* "Required in production" is true when the field has no default, or a
  validator raises ``ValueError("<NAME> must be ...")`` / ``"<NAME> is
  required"`` for it (those validators only run when ENVIRONMENT is not
  development/test).
"""

from __future__ import annotations

import ast
import re
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUTPUT = REPO / "docs" / "ENV_REFERENCE.md"
MIXIN_PATH = REPO / "packages/sdk/wildframe_compliance/wildframe_compliance/settings.py"

SECRET_NAME = re.compile(
    r"(SECRET|PASSWORD|PASSWD|TOKEN|PRIVATE_KEY|API_KEY|ENCRYPTION_KEY|SIGNING|CREDENTIAL)",
    re.IGNORECASE,
)
SECRET_EXCLUDE = re.compile(r"(TOPIC|PUBLIC_KEY|EXPIRATION|_TTL|ENABLED)", re.IGNORECASE)
URL_WITH_CREDENTIALS = re.compile(r"://[^/@\s:]+:[^/@\s]+@")
REQUIRED_MESSAGE = re.compile(r"\b([A-Z][A-Z0-9_]{2,}) (?:must be|is required)")
NO_DEFAULT = object()


@dataclass
class Field:
    name: str
    type: str
    default: object  # source text, or NO_DEFAULT
    description: str
    required_in_prod: bool
    secret: bool


def _service_settings_files() -> list[Path]:
    return sorted(REPO.glob("services/*/app/core/settings.py"))


def service_name(path: Path) -> str:
    return path.parts[-4]


def _is_secret(name: str, type_src: str, default_src: str | None) -> bool:
    if default_src and URL_WITH_CREDENTIALS.search(default_src):
        return True
    if "str" not in type_src:
        return False
    return bool(SECRET_NAME.search(name)) and not SECRET_EXCLUDE.search(name)


def _field_call_parts(call: ast.Call) -> tuple[object, str | None]:
    default: object = NO_DEFAULT
    description = None
    if call.args:
        default = ast.unparse(call.args[0])
    for kw in call.keywords:
        if kw.arg == "default":
            default = ast.unparse(kw.value)
        elif kw.arg == "default_factory":
            factory = ast.unparse(kw.value)
            default = {"list": "[]", "dict": "{}", "set": "set()"}.get(factory, f"{factory}()")
        elif kw.arg == "description" and isinstance(kw.value, ast.Constant):
            description = str(kw.value.value)
    return default, description


def _comment_above(lines: list[str], lineno: int) -> str:
    """Contiguous ``#`` lines immediately above ``lineno`` (1-based)."""
    out: list[str] = []
    i = lineno - 2
    while i >= 0 and lines[i].strip().startswith("#"):
        out.append(lines[i].strip().lstrip("#").strip())
        i -= 1
    return " ".join(reversed(out)).strip()


def _trailing_comment(line: str) -> str:
    if "#" not in line:
        return ""
    # Good enough for settings files: no '#' inside string defaults here.
    return line.split("#", 1)[1].strip()


def _class_fields(tree: ast.Module, source: str, class_name: str) -> tuple[list[Field], set[str]]:
    lines = source.splitlines()
    cls = next(
        (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == class_name),
        None,
    )
    if cls is None:
        return [], set()
    fields: list[Field] = []
    required_by_validator: set[str] = set()
    for node in ast.walk(cls):
        if isinstance(node, ast.Raise) and node.exc is not None:
            text = " ".join(
                c.value
                for c in ast.walk(node.exc)
                if isinstance(c, ast.Constant) and isinstance(c.value, str)
            )
            for match in REQUIRED_MESSAGE.finditer(text):
                required_by_validator.add(match.group(1))
    for node in cls.body:
        if not (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)):
            continue
        name = node.target.id
        if name.startswith("_") or name == "model_config":
            continue
        type_src = ast.unparse(node.annotation)
        if type_src.startswith("ClassVar"):
            continue
        default: object = NO_DEFAULT
        description = ""
        if node.value is not None:
            if (
                isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Name)
                and node.value.func.id == "Field"
            ):
                default, desc = _field_call_parts(node.value)
                description = desc or ""
            else:
                default = ast.unparse(node.value)
        if not description:
            description = _comment_above(lines, node.lineno)
        if not description:
            description = _trailing_comment(lines[node.lineno - 1])
        default_src = None if default is NO_DEFAULT else str(default)
        fields.append(
            Field(
                name=name,
                type=type_src,
                default=default,
                description=description,
                required_in_prod=default is NO_DEFAULT,
                secret=_is_secret(name, type_src, default_src),
            )
        )
    return fields, required_by_validator


def _case_sensitive(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "case_sensitive" for t in node.targets
        ):
            return isinstance(node.value, ast.Constant) and node.value.value is True
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "case_sensitive":
                    return isinstance(kw.value, ast.Constant) and kw.value.value is True
    return False


def mixin_fields(service_dir: Path) -> list[Field]:
    # A service-local ``wildframe_compliance`` package shadows the shared one
    # when the service runs from its own directory (creators-service ships a
    # stub), so it wins when present.
    local = service_dir / "wildframe_compliance" / "settings.py"
    source = (local if local.exists() else MIXIN_PATH).read_text()
    fields, _ = _class_fields(ast.parse(source), source, "ComplianceSettingsMixin")
    return fields


def collect_service(path: Path) -> tuple[list[Field], bool]:
    source = path.read_text()
    tree = ast.parse(source)
    own, validated = _class_fields(tree, source, "Settings")
    by_name = {f.name: f for f in own}
    merged = list(own)
    uses_mixin = any(
        isinstance(n, ast.ClassDef)
        and n.name == "Settings"
        and any(isinstance(b, ast.Name) and b.id == "ComplianceSettingsMixin" for b in n.bases)
        for n in tree.body
    )
    if uses_mixin:
        merged += [f for f in mixin_fields(path.parents[2]) if f.name not in by_name]
    for f in merged:
        if f.name in validated:
            f.required_in_prod = True
    return merged, _case_sensitive(tree)


def collect_all() -> dict[str, tuple[list[Field], bool]]:
    return {service_name(p): collect_service(p) for p in _service_settings_files()}


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def _default_cell(field: Field) -> str:
    if field.default is NO_DEFAULT:
        return "`<required>`"
    default = str(field.default)
    if field.secret and default not in ("''", '""', "None", "[]", "{}"):
        return "`<required>`"
    return f"`{_cell(default)}`" if default else "`''`"


def render() -> str:
    out = [
        "# Environment variable reference",
        "",
        "<!-- GENERATED by scripts/gen_env_reference.py. Do not edit by hand. -->",
        "",
        "Every setting of every service's `Settings` class",
        "(`services/*/app/core/settings.py`), plus the fields inherited from",
        "`ComplianceSettingsMixin` (`packages/sdk/wildframe_compliance`).",
        "Regenerate with `python scripts/gen_env_reference.py`; CI-style check with",
        "`python scripts/gen_env_reference.py --check`. The contract test",
        "`tests/contract/test_env_reference_complete.py` fails if a field is missing here.",
        "",
        "How to read the tables:",
        "",
        "- **Name** is the environment variable (no prefix). Services marked",
        "  case-sensitive only read the exact spelling shown; the others match",
        "  case-insensitively. Lower-case `compliance_*` fields come from the shared mixin.",
        "- **Default** `<required>` means either the field has no default, or it is a",
        "  secret-like setting whose default is a development placeholder; secret",
        "  defaults are never printed.",
        "- **Required in prod** is `yes` when the field has no default or a startup",
        "  validator rejects the service when it is unset while `ENVIRONMENT` is not",
        "  `development`/`test` (in development, several fields get safe local defaults).",
        "  Derived statically from the validators' error messages; read the service's",
        "  `settings.py` for the exact rule.",
        "- **Description** is the `Field(description=...)` or the comment next to the field;",
        "  `-` means the code documents nothing.",
        "- Auth-service JWT signing: see the RS256/JWKS rotation procedure in",
        "  [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md#rotating-jwt-signing-keys-rs256--jwks).",
        "  `JWT_SECRET_KEY` and `JWT_PREVIOUS_SECRETS` are legacy HS256 fields.",
        "",
    ]
    data = collect_all()
    out.append("Services: " + ", ".join(f"[{s}](#{s})" for s in data) + ".")
    out.append("")
    for service, (fields, case_sensitive) in data.items():
        out.append(f"## {service}")
        out.append("")
        out.append(
            f"Source: `services/{service}/app/core/settings.py` "
            f"({len(fields)} settings, {'case-sensitive' if case_sensitive else 'case-insensitive'})."
        )
        out.append("")
        out.append("| Name | Type | Default | Required in prod | Description |")
        out.append("|---|---|---|---|---|")
        for f in fields:
            out.append(
                f"| `{f.name}` | `{_cell(f.type)}` | {_default_cell(f)} | "
                f"{'yes' if f.required_in_prod else 'no'} | {_cell(f.description) or '-'} |"
            )
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def main(argv: list[str]) -> int:
    text = render()
    if "--check" in argv:
        if not OUTPUT.exists() or OUTPUT.read_text() != text:
            print(
                "docs/ENV_REFERENCE.md is stale: run python scripts/gen_env_reference.py",
                file=sys.stderr,
            )
            return 1
        return 0
    OUTPUT.write_text(text)
    print(f"wrote {OUTPUT.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
