from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import AccessSession
from .passwords import PBKDF2_ITERATIONS, hash_password, verify_password  # noqa: F401


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


async def create_access_session(
    session: AsyncSession,
    *,
    role: str,
    subject: str,
    duration_minutes: int,
    member_id: int | None = None,
) -> tuple[str, AccessSession]:
    raw_token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    record = AccessSession(
        token_hash=token_digest(raw_token),
        role=role,
        member_id=member_id,
        subject=subject,
        created_at=now,
        expires_at=now + timedelta(minutes=duration_minutes),
    )
    session.add(record)
    await session.flush()
    return raw_token, record


async def get_access_session(
    session: AsyncSession, token: str, *, role: str | None = None
) -> AccessSession | None:
    record = await session.scalar(
        select(AccessSession).where(AccessSession.token_hash == token_digest(token))
    )
    if record is None or record.revoked_at is not None:
        return None
    if role is not None and record.role != role:
        return None
    if as_utc(record.expires_at) <= datetime.now(timezone.utc):
        return None
    return record


async def revoke_access_session(
    session: AsyncSession, record: AccessSession
) -> None:
    record.revoked_at = datetime.now(timezone.utc)
    await session.flush()


if __name__ == "__main__":
    import getpass

    print(hash_password(getpass.getpass("New admin password: ")))
