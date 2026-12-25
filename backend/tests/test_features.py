from __future__ import annotations

import asyncio
import ssl
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app import access_api, demo_api
from app.chain_service import reset_chain_service
from app.config import normalize_database_url
from app.database import SessionLocal, engine_options
from app.face_service import FaceResult, estimate_yaw, evaluate_head_turn
from app.ledger_service import compute_event_hash, verify_ledger
from app.main import app
from app.models import LedgerEvent, Member


def face(value: float, *, yaw: float | None = 0.0, seed: int | None = None) -> FaceResult:
    if seed is None:
        encoding = np.full(128, value, dtype=np.float32)
    else:
        encoding = np.random.default_rng(seed).normal(0, 0.09, 128).astype(np.float32)
    return FaceResult(
        encoding=encoding,
        box=(10, 110, 130, 10),
        provider="face_recognition",
        image_width=160,
        image_height=160,
        yaw=yaw,
    )


def admin_headers(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/admin/login",
        json={"email": "admin@faceverify.local", "password": "admin123"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def enroll(client: TestClient, headers: dict[str, str], code: str, email: str) -> dict:
    response = client.post(
        "/api/admin/members",
        headers=headers,
        data={
            "member_code": code,
            "full_name": f"Member {code}",
            "email": email,
            "department": "Testing",
            "consent_confirmed": "true",
        },
        files={"image": ("face.jpg", b"img", "image/jpeg")},
    )
    assert response.status_code == 201, response.text
    return response.json()


# --- timestamps ----------------------------------------------------------------


def test_timestamps_read_from_the_database_are_utc_aware(monkeypatch) -> None:
    """SQLite drops timezones; the API must still send explicit UTC offsets."""
    monkeypatch.setattr(
        access_api, "encode_face_with_box", lambda _payload, **_kwargs: face(0.0, seed=99)
    )
    with TestClient(app) as client:
        headers = admin_headers(client)
        enroll(client, headers, "TZ-CHECK-01", "tz@example.test")
        listed = client.get("/api/admin/members", headers=headers, params={"search": "TZ-CHECK-01"})
        stamp = listed.json()["items"][0]["enrolled_at"]
        parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        assert parsed.utcoffset() == timedelta(0), stamp
        assert abs(datetime.now(timezone.utc) - parsed) < timedelta(minutes=5)

    async def read_back() -> datetime:
        async with SessionLocal() as session:
            member = await session.scalar(select(Member).where(Member.member_code == "TZ-CHECK-01"))
            return member.enrolled_at

    assert asyncio.run(read_back()).tzinfo is not None


# --- configuration -------------------------------------------------------------


def test_database_urls_from_hosting_providers_are_normalized() -> None:
    assert normalize_database_url("postgres://u:p@host/db") == "postgresql+asyncpg://u:p@host/db"
    assert normalize_database_url("postgresql://u:p@host/db") == "postgresql+asyncpg://u:p@host/db"
    assert normalize_database_url("sqlite:///./x.db") == "sqlite+aiosqlite:///./x.db"

    url, options = engine_options(
        "postgresql+asyncpg://u:p@ep-cool.neon.tech/db?sslmode=require&channel_binding=require"
    )
    assert "sslmode" not in url and "channel_binding" not in url
    assert isinstance(options["connect_args"]["ssl"], ssl.SSLContext)
    assert options["pool_pre_ping"] is True

    local_url, local_options = engine_options("postgresql+asyncpg://u:p@localhost/db")
    assert "connect_args" not in local_options
    assert local_url.endswith("/db")


# --- liveness ------------------------------------------------------------------


def test_yaw_is_signed_in_image_coordinates() -> None:
    assert estimate_yaw((40, 50), (80, 50), (60, 70)) == 0
    assert estimate_yaw((40, 50), (80, 50), (70, 70)) == pytest.approx(0.25)
    assert estimate_yaw((80, 50), (40, 50), (50, 70)) == pytest.approx(-0.25)
    assert estimate_yaw((40, 50), (40.5, 50), (40, 70)) is None


def test_head_turn_evaluation() -> None:
    straight = face(0.02, yaw=0.01)
    assert evaluate_head_turn(straight, [face(0.02, yaw=0.25)], "left").passed
    assert evaluate_head_turn(straight, [face(0.02, yaw=-0.25)], "right").passed

    wrong = evaluate_head_turn(straight, [face(0.02, yaw=-0.25)], "left")
    assert not wrong.passed and wrong.code == "LIVENESS_WRONG_DIRECTION"

    still = evaluate_head_turn(straight, [face(0.02, yaw=0.03)], "left")
    assert not still.passed and still.code == "LIVENESS_NO_TURN"

    swapped = evaluate_head_turn(straight, [face(0.9, yaw=0.3)], "left")
    assert not swapped.passed and swapped.code == "LIVENESS_FACE_CHANGED"

    side_on = evaluate_head_turn(face(0.02, yaw=0.5), [face(0.02, yaw=0.8)], "left")
    assert not side_on.passed and side_on.code == "LIVENESS_NOT_FRONTAL"


def test_login_with_head_turn_challenge(monkeypatch) -> None:
    frames = {b"enroll": face(0.31), b"straight": face(0.31, yaw=0.0)}

    def fake_encode(payload, **_kwargs):
        if payload.startswith(b"turn:"):
            return face(0.31, yaw=float(payload.split(b":")[1]))
        return frames[payload]

    monkeypatch.setattr(access_api, "encode_face_with_box", fake_encode)
    with TestClient(app) as client:
        headers = admin_headers(client)
        client.post(
            "/api/admin/members",
            headers=headers,
            data={
                "member_code": "LIVE-001",
                "full_name": "Liveness Tester",
                "email": "live@example.test",
                "consent_confirmed": "true",
            },
            files={"image": ("face.jpg", b"enroll", "image/jpeg")},
        ).raise_for_status()

        def attempt(turn_yaw: float):
            challenge = client.post("/api/auth/challenge", json={"member_code": "live-001"})
            assert challenge.status_code == 200, challenge.text
            body = challenge.json()
            sign = 1 if body["direction"] == "left" else -1
            return client.post(
                "/api/auth/face",
                data={"member_code": "LIVE-001", "challenge_id": body["challenge_id"]},
                files=[
                    ("image", ("s.jpg", b"straight", "image/jpeg")),
                    ("turn_images", ("t.jpg", f"turn:{turn_yaw * sign}".encode(), "image/jpeg")),
                ],
            )

        passed = attempt(0.3)
        assert passed.status_code == 200, passed.text
        assert passed.json()["liveness"] == "passed"
        assert passed.json()["assurance"] == "high"

        wrong_way = attempt(-0.3)
        assert wrong_way.status_code == 401
        assert wrong_way.json()["code"] == "LIVENESS_WRONG_DIRECTION"

        single_photo = client.post(
            "/api/auth/face",
            data={"member_code": "LIVE-001"},
            files={"image": ("s.jpg", b"straight", "image/jpeg")},
        )
        assert single_photo.status_code == 200
        assert single_photo.json()["liveness"] == "skipped"

        member_headers = {"Authorization": f"Bearer {single_photo.json()['access_token']}"}
        activity = client.get("/api/auth/me/activity", headers=member_headers)
        assert activity.status_code == 200
        statuses = [item["status"] for item in activity.json()["items"]]
        assert statuses[:3] == ["success", "failed", "success"]


# --- ledger and blockchain anchoring --------------------------------------------


def test_ledger_detects_tampering_and_anchors_on_chain(monkeypatch) -> None:
    monkeypatch.setattr(
        access_api, "encode_face_with_box", lambda _payload, **_kwargs: face(0.0, seed=7)
    )
    with TestClient(app) as client:
        headers = admin_headers(client)
        member = enroll(client, headers, "LEDGER-01", "ledger@example.test")
        client.patch(
            f"/api/admin/members/{member['id']}/status", headers=headers, json={"is_active": False}
        ).raise_for_status()

        ledger = client.get("/api/admin/ledger", headers=headers)
        assert ledger.status_code == 200, ledger.text
        body = ledger.json()
        assert body["integrity"]["valid"] is True
        types = [event["event_type"] for event in body["events"]]
        assert "member.enrolled" in types and "member.deactivated" in types
        for event in body["events"]:
            assert "Member LEDGER-01" not in str(event["payload"])

        anchored = client.post("/api/admin/ledger/anchor", headers=headers)
        assert anchored.status_code == 201, anchored.text
        assert anchored.json()["head_hash"] == body["head_hash"]
        assert anchored.json()["network"].startswith("Embedded EVM")

        again = client.post("/api/admin/ledger/anchor", headers=headers)
        assert again.status_code == 409

        verified = client.post("/api/admin/ledger/verify", headers=headers).json()
        assert verified["integrity"]["valid"] is True
        assert verified["anchors"][0]["status"] == "verified"

        # Other tests share this database, so target this test's own event explicitly.
        async def tamper() -> tuple[int, str]:
            async with SessionLocal() as session:
                target = await session.scalar(
                    select(LedgerEvent)
                    .where(
                        LedgerEvent.event_type == "member.deactivated",
                        LedgerEvent.payload.contains("LEDGER-01"),
                    )
                    .order_by(LedgerEvent.sequence.desc())
                )
                original = target.payload
                await session.execute(
                    update(LedgerEvent)
                    .where(LedgerEvent.id == target.id)
                    .values(payload='{"member_code":"SOMEONE-ELSE"}')
                )
                await session.commit()
                return target.sequence, original

        tampered_sequence, original_payload = asyncio.run(tamper())
        broken = client.post("/api/admin/ledger/verify", headers=headers).json()
        assert broken["integrity"]["valid"] is False
        assert broken["integrity"]["first_invalid_sequence"] == tampered_sequence
        assert broken["anchors"][0]["status"] in {"mismatch", "ledger_missing"}

        async def restore() -> None:
            async with SessionLocal() as session:
                event = await session.scalar(
                    select(LedgerEvent).where(LedgerEvent.sequence == tampered_sequence)
                )
                event.payload = original_payload
                await session.commit()
                report = await verify_ledger(session)
                assert report.valid, report.reason

        asyncio.run(restore())
        restored = client.post("/api/admin/ledger/verify", headers=headers).json()
        assert restored["integrity"]["valid"] is True
        assert restored["anchors"][0]["status"] == "verified"


def test_anchor_from_an_earlier_embedded_chain_session_is_not_reported_missing(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        access_api, "encode_face_with_box", lambda _payload, **_kwargs: face(0.0, seed=8)
    )
    with TestClient(app) as client:
        headers = admin_headers(client)
        enroll(client, headers, "SESSION-01", "session@example.test")
        anchored = client.post("/api/admin/ledger/anchor", headers=headers)
        assert anchored.status_code == 201, anchored.text
        sequence = anchored.json()["ledger_sequence"]

        # A restarted app (or a woken free container) gets a fresh embedded EVM
        # with the same chain id and contract address but no earlier transactions.
        reset_chain_service()
        verified = client.post("/api/admin/ledger/verify", headers=headers).json()
        assert verified["integrity"]["valid"] is True
        result = next(a for a in verified["anchors"] if a["ledger_sequence"] == sequence)
        assert result["status"] == "unavailable", result
        assert "resets on restart" in result["detail"]


def test_event_hash_is_deterministic() -> None:
    created = datetime(2026, 1, 1, tzinfo=timezone.utc)
    first = compute_event_hash(sequence=1, event_type="x", payload="{}", prev_hash="0x0", created_at=created)
    naive = compute_event_hash(
        sequence=1, event_type="x", payload="{}", prev_hash="0x0", created_at=created.replace(tzinfo=None)
    )
    assert first == naive
    assert first != compute_event_hash(sequence=2, event_type="x", payload="{}", prev_hash="0x0", created_at=created)


# --- admin member management ------------------------------------------------------


def test_reenroll_and_erase_member(monkeypatch) -> None:
    current = {"face": face(0.0, seed=11)}
    monkeypatch.setattr(access_api, "encode_face_with_box", lambda _payload, **_kwargs: current["face"])
    with TestClient(app) as client:
        headers = admin_headers(client)
        member = enroll(client, headers, "ERASE-01", "erase@example.test")

        current["face"] = face(0.0, seed=12)
        reenrolled = client.post(
            f"/api/admin/members/{member['id']}/face",
            headers=headers,
            data={"consent_confirmed": "true"},
            files={"image": ("new.jpg", b"new", "image/jpeg")},
        )
        assert reenrolled.status_code == 200, reenrolled.text
        assert reenrolled.json()["needs_reenrollment"] is False

        login = client.post(
            "/api/auth/face",
            data={"member_code": "ERASE-01"},
            files={"image": ("s.jpg", b"x", "image/jpeg")},
        )
        assert login.status_code == 200
        token = login.json()["access_token"]

        erased = client.delete(f"/api/admin/members/{member['id']}", headers=headers)
        assert erased.status_code == 200, erased.text
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
        listing = client.get("/api/admin/members?search=ERASE-01", headers=headers).json()
        assert listing["total"] == 0

        overview = client.get("/api/admin/overview", headers=headers).json()
        assert len(overview["daily_activity"]) == 7
        assert any(attempt["member_code"] is None for attempt in overview["recent_attempts"])


# --- self-service demo -------------------------------------------------------------


def test_demo_enrollment_login_and_expiry(monkeypatch) -> None:
    monkeypatch.setattr(access_api, "encode_face_with_box", lambda _payload, **_kwargs: face(0.0, seed=21))
    with TestClient(app) as client:
        summary = client.get("/api/public/summary").json()
        assert summary["demo_mode"] is True
        assert summary["admin_demo_credentials"] is True

        created = client.post(
            "/api/demo/enroll",
            data={"display_name": "  Demo   Visitor ", "consent_confirmed": "true"},
            files={"image": ("me.jpg", b"me", "image/jpeg")},
        )
        assert created.status_code == 201, created.text
        code = created.json()["member_code"]
        assert code.startswith("DEMO-") and len(code) == 10
        assert created.json()["display_name"] == "Demo Visitor"

        again = client.post(
            "/api/demo/enroll",
            data={"display_name": "Demo Visitor", "consent_confirmed": "true"},
            files={"image": ("me.jpg", b"me", "image/jpeg")},
        )
        assert again.status_code == 201
        assert again.json()["replaced_previous"] is True
        new_code = again.json()["member_code"]
        assert new_code != code

        old_login = client.post(
            "/api/auth/face", data={"member_code": code}, files={"image": ("s.jpg", b"x", "image/jpeg")}
        )
        assert old_login.status_code == 401
        login = client.post(
            "/api/auth/face", data={"member_code": new_code}, files={"image": ("s.jpg", b"x", "image/jpeg")}
        )
        assert login.status_code == 200, login.text
        assert login.json()["member"]["is_demo"] is True

        reserved = client.post(
            "/api/admin/members",
            headers=admin_headers(client),
            data={
                "member_code": "DEMO-ABCDE",
                "full_name": "Reserved Prefix",
                "email": "reserved@example.test",
                "consent_confirmed": "true",
            },
            files={"image": ("f.jpg", b"f", "image/jpeg")},
        )
        assert reserved.status_code == 422

        async def expire_and_purge() -> int:
            async with SessionLocal() as session:
                await session.execute(
                    update(Member)
                    .where(Member.member_code == new_code)
                    .values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
                )
                await session.commit()
                return await demo_api.purge_expired(session)

        assert asyncio.run(expire_and_purge()) == 1
        gone = client.post(
            "/api/auth/face", data={"member_code": new_code}, files={"image": ("s.jpg", b"x", "image/jpeg")}
        )
        assert gone.status_code == 401


def test_system_status_reports_components() -> None:
    with TestClient(app) as client:
        status = client.get("/api/system/status")
        assert status.status_code == 200, status.text
        body = status.json()
        assert body["database"] in {"sqlite", "postgresql"}
        assert body["database_ok"] is True
        assert body["chain"]["mode"] == "embedded"
        assert body["liveness_mode"] == "optional"
        assert client.get("/health").json()["status"] == "ok"
