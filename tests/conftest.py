from __future__ import annotations

import pytest

from backend.app.core.config import settings


@pytest.fixture(autouse=True)
def _isolate_tests_from_local_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keeps unit tests deterministic regardless of live local PostgreSQL corpus contents."""
    monkeypatch.setattr(settings, "ENABLE_LOCAL_HYBRID_CORPUS", False)
