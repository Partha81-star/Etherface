from __future__ import annotations

import os
from pathlib import Path

import pytest


TEST_DATABASE = Path(__file__).resolve().parent / "test_face_verify.db"
if TEST_DATABASE.exists():
    TEST_DATABASE.unlink()
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{TEST_DATABASE.as_posix()}"
os.environ.setdefault("FACE_BACKEND", "face_recognition")
os.environ.setdefault("CHAIN_MODE", "embedded")
os.environ.setdefault("DEMO_MODE", "1")
os.environ.setdefault("LIVENESS_MODE", "optional")
os.environ.pop("ADMIN_PASSWORD", None)
os.environ.pop("ADMIN_PASSWORD_HASH", None)
os.environ["STATIC_DIR"] = str(Path(__file__).resolve().parent / "no-static")


@pytest.fixture(autouse=True)
def reset_rate_limits():
    from app import access_api, demo_api

    for limiter in (
        access_api.admin_limiter,
        access_api.face_limiter,
        access_api.ip_face_limiter,
        access_api.challenge_limiter,
        demo_api.demo_limiter,
    ):
        limiter.reset()
    yield
