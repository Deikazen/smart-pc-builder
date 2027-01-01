from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

import pytest

_TEST_DIR = Path(tempfile.mkdtemp(prefix="spb-backend-test-"))
_DB_PATH = _TEST_DIR.joinpath("test.db").as_posix()
os.environ["DATABASE_URL"] = f"sqlite:///{_DB_PATH}"
os.environ["ADMIN_TOKEN"] = "test-admin-token"
os.environ["DEFAULT_CATALOG_VERSION"] = "demo-1"
os.environ["CORS_ORIGINS"] = "http://localhost:5173"

from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import default_fixture_path, seed_demo_catalog  # noqa: E402


def load_fixture() -> dict[str, Any]:
    with default_fixture_path().open("r", encoding="utf-8") as handle:
        return json.load(handle)


def demo_components() -> list[dict[str, Any]]:
    return load_fixture()["components"]["items"]


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    seed_demo_catalog()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def components() -> list[dict[str, Any]]:
    return demo_components()


@pytest.fixture()
def fixture_data() -> dict[str, Any]:
    return load_fixture()
