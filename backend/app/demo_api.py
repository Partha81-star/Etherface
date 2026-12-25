"""Self-service demo enrollment and expiry housekeeping.

When DEMO_MODE is on, visitors can enroll their own face with a short-lived
DEMO- member ID and immediately try the sign-in flow. Demo members (and their
templates) are erased automatically when they expire.
"""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .access_api import (
    SlidingWindowLimiter,
    client_ip,
    compatible_members,
    encode_single_face,
    erase_member,
    read_image,
)
from .config import get_settings
from .database import SessionLocal, get_session
from .errors import AppError
from .face_service import face_model_version, find_best_match, serialize_encoding, template_fingerprint
from .ledger_service import append_event, commit_with_event, ledger_lock
from .models import AccessSession, Member
from .schemas import DemoEnrollmentResponse


logger = logging.getLogger(__name__)
router = APIRouter()
settings = get_settings()
demo_limiter = SlidingWindowLimiter(limit=6, window_seconds=600)
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"


def new_demo_code() -> str:
    return "DEMO-" + "".join(secrets.choice(CODE_ALPHABET) for _ in range(5))


@router.post("/api/demo/enroll", response_model=DemoEnrollmentResponse, status_code=201)
async def demo_enroll(
    request: Request,
    display_name: str = Form(...),
    consent_confirmed: bool = Form(...),
    image: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
) -> DemoEnrollmentResponse:
    if not settings.demo_mode:
        raise AppError("Self-service demo enrollment is disabled.", "DEMO_DISABLED", 404)
    if not consent_confirmed:
        raise AppError("Please agree to the demo terms first.", "CONSENT_REQUIRED", 400)
    name = " ".join(display_name.split())
    if len(name) < 2 or len(name) > 60:
        raise AppError("Enter a display name between 2 and 60 characters.", "INVALID_FULL_NAME", 422)
    if demo_limiter.hit(client_ip(request)):
        raise AppError(
            "Too many demo enrollments from this network. Try again in a few minutes.",
            "RATE_LIMITED",
            429,
        )
    demo_count = await session.scalar(select(func.count(Member.id)).where(Member.is_demo.is_(True)))
    if int(demo_count or 0) >= settings.demo_member_limit:
        raise AppError(
            "The demo is at capacity right now. Please try again later.", "DEMO_AT_CAPACITY", 503
        )

    payload = await read_image(image)
    face = await encode_single_face(payload, require_frontal=True)
    duplicate = find_best_match(
        face.encoding, await compatible_members(session, face), provider=face.provider
    )
    replaced = False
    if duplicate is not None:
        existing, _ = duplicate
        if not existing.is_demo:
            raise AppError(
                "This face is already enrolled with a full member account.",
                "FACE_ALREADY_ENROLLED",
                409,
            )
        # A returning visitor: retire the previous demo ID and issue a fresh one.
        old_code = existing.member_code
        await erase_member(session, existing)
        async with ledger_lock:
            await append_event(session, "member.erased", {"member_code": old_code, "reason": "demo_replaced"})
            await session.commit()
        replaced = True

    encoded = serialize_encoding(face.encoding)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=settings.demo_member_ttl_hours)
    for _attempt in range(5):
        code = new_demo_code()
        member = Member(
            member_code=code,
            full_name=name,
            email=f"{code.lower()}@demo.invalid",
            department="Demo visitor",
            face_encoding=encoded,
            face_provider=face.provider,
            encoding_version=face_model_version(face.provider),
            is_demo=True,
            expires_at=expires_at,
        )
        session.add(member)
        try:
            await commit_with_event(
                session,
                "member.enrolled",
                {
                    "member_code": code,
                    "provider": face.provider,
                    "template": template_fingerprint(encoded),
                    "source": "demo",
                },
            )
        except IntegrityError:
            await session.rollback()
            continue
        return DemoEnrollmentResponse(
            member_code=code,
            display_name=name,
            expires_at=expires_at,
            replaced_previous=replaced,
        )
    raise AppError("Could not allocate a demo ID. Please try again.", "DEMO_CODE_COLLISION", 500)


async def purge_expired(session: AsyncSession) -> int:
    """Erase expired demo members and prune old sessions. Returns members erased."""
    now = datetime.now(timezone.utc)
    expired = list(
        (
            await session.scalars(
                select(Member).where(Member.is_demo.is_(True), Member.expires_at <= now)
            )
        ).all()
    )
    for member in expired:
        code = member.member_code
        await erase_member(session, member)
        async with ledger_lock:
            await append_event(session, "member.erased", {"member_code": code, "reason": "demo_expired"})
            await session.commit()
    await session.execute(
        delete(AccessSession).where(AccessSession.expires_at < now - timedelta(days=7))
    )
    await session.commit()
    return len(expired)


async def run_housekeeping() -> None:
    async with SessionLocal() as session:
        erased = await purge_expired(session)
        if erased:
            logger.info("Erased %d expired demo member(s)", erased)
