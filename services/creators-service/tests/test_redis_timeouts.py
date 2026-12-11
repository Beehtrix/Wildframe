"""Every redis from_url call must set socket timeouts (a hung Redis must not hang requests)."""

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
REQUIRED = {"socket_timeout", "socket_connect_timeout"}


def _from_url_calls():
    for path in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "from_url"
            ):
                yield path, node


def test_every_redis_from_url_sets_socket_timeouts():
    calls = list(_from_url_calls())
    missing = [
        f"{p.relative_to(APP)}:{n.lineno}"
        for p, n in calls
        if not REQUIRED <= {k.arg for k in n.keywords}
    ]
    assert not missing, f"redis from_url without socket timeouts: {missing}"


def test_settings_define_bounded_redis_timeouts():
    from app.core.settings import settings

    assert 0 < settings.REDIS_SOCKET_TIMEOUT <= 5
    assert 0 < settings.REDIS_SOCKET_CONNECT_TIMEOUT <= 5
