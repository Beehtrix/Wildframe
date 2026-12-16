"""Every database-backed service ships the same Alembic scaffold.

The Helm migration Job runs ``alembic upgrade head`` inside each service image
(#1137). That only works if the image carries alembic, ``alembic.ini`` and a
revision for every service the chart marks ``db``. These checks are static (no
database); the behavioural ones live in each service's ``tests/test_migrations.py``.
"""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
VALUES = yaml.safe_load((ROOT / "infrastructure/helm/wildframe/values.yaml").read_text())
DB_SERVICES = sorted(n for n, s in VALUES["services"].items() if s.get("db"))
SHARED = [
    "alembic.ini",
    "migrations/env.py",
    "migrations/script.py.mako",
    "tests/test_migrations.py",
]


def _svc(name: str) -> Path:
    return ROOT / "services" / name


def test_chart_db_services_are_the_expected_fourteen():
    assert len(DB_SERVICES) == 14, DB_SERVICES


def test_every_db_service_has_config_env_and_a_baseline():
    for name in DB_SERVICES:
        for rel in SHARED:
            assert (_svc(name) / rel).is_file(), f"{name}: missing {rel}"
        versions = list((_svc(name) / "migrations/versions").glob("0001_*.py"))
        assert len(versions) == 1, f"{name}: expected one 0001_ baseline, got {versions}"


def test_shared_files_are_identical_across_services():
    for rel in SHARED:
        bodies = {n: (_svc(n) / rel).read_text() for n in DB_SERVICES}
        reference = bodies[DB_SERVICES[0]]
        odd = [n for n, b in bodies.items() if b != reference]
        assert odd == [], f"{rel} differs in {odd}; these files are copies and must stay identical"


def test_alembic_is_pinned_in_requirements_and_pyproject():
    for name in DB_SERVICES:
        req = (_svc(name) / "requirements.txt").read_text()
        assert any(line.startswith("alembic==") for line in req.splitlines()), name
        assert "\nalembic = " in (_svc(name) / "pyproject.toml").read_text(), name
        assert 'name = "alembic"' in (_svc(name) / "poetry.lock").read_text(), name


def test_alembic_pin_is_one_version_everywhere():
    pins = {
        next(l for l in (_svc(n) / "requirements.txt").read_text().splitlines() if l.startswith("alembic=="))
        for n in DB_SERVICES
    }
    assert len(pins) == 1, pins


def test_helm_job_command_resolves_in_the_image():
    """#1137: the Job's command is alembic, run from /app where alembic.ini is copied."""
    assert VALUES["migration"]["command"][0] == "alembic"
    for name in DB_SERVICES:
        dockerfile = (_svc(name) / "Dockerfile").read_text()
        assert f"COPY services/{name} /app" in dockerfile, name
        assert "WORKDIR /app" in dockerfile, name
        ignore = _svc(name) / ".dockerignore"
        if ignore.exists():
            lines = [l.strip().rstrip("/") for l in ignore.read_text().splitlines()]
            assert "migrations" not in lines and "alembic.ini" not in lines, name
