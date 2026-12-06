from __future__ import annotations

import atexit
import os
import shutil
import tempfile

import pytest

# Guarantee test runs NEVER touch the user's live D:\Soony\data (settings.json / soony.db)
_PYTEST_DATA_DIR = tempfile.mkdtemp(prefix="soony_pytest_data_")
os.environ["SOONY_DATA_DIR"] = _PYTEST_DATA_DIR
atexit.register(lambda: shutil.rmtree(_PYTEST_DATA_DIR, ignore_errors=True))


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "no_auto_auth: disable automatic X-Soony-Token injection on TestClient for auth tests",
    )


@pytest.fixture(autouse=True)
def _auto_inject_soony_testclient_token(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Injects real app.state.api_token on TestClient(app) unless explicitly overridden or marked no_auto_auth."""
    if request.node.get_closest_marker("no_auto_auth") is not None:
        return

    from fastapi.testclient import TestClient

    orig_init = TestClient.__init__

    def _patched_init(self, app, *args, **kwargs):
        orig_init(self, app, *args, **kwargs)
        token = str(getattr(getattr(app, "state", None), "api_token", "") or "").strip()
        if (
            token
            and "x-soony-token" not in self.headers
            and "authorization" not in self.headers
        ):
            self.headers["X-Soony-Token"] = token

    monkeypatch.setattr(TestClient, "__init__", _patched_init)
