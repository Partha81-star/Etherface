from __future__ import annotations

import asyncio
import re
import secrets
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .auth_service import (
    as_utc,
    create_access_session,
    get_access_session,
    revoke_access_session,
    verify_password,
)
from .config import get_settings
from .database import get_session
from .errors import AppError
from .face_service import (
    FRONTAL_YAW_LIMIT,
    FaceNotFoundError,
    FaceQualityError,
    FaceResult,
    FaceServiceError,
    MultipleFacesFoundError,
    active_provider,
    encode_face_with_box,
    evaluate_head_turn,
    face_model_version,
    find_best_match,
    match_threshold,
    serialize_encoding,
    similarity_from_distance,
    template_fingerprint,
)
from .ledger_service import commit_with_event
from .models import AccessSession, AuthenticationAttempt, Member
from .schemas import (
    AdminLoginRequest,
    AdminOverviewResponse,
    AdminProfileResponse,
    AdminSessionResponse,
    AuthenticationAttemptResponse,
    CurrentMemberResponse,
    DailyActivity,
    FaceAuthenticationResponse,
    LivenessChallengeRequest,
    LivenessChallengeResponse,
    MemberActivityResponse,
    MemberListResponse,
    MemberResponse,
    MemberStatusUpdate,
    MessageResponse,
    PublicSummaryResponse,
)


router = APIRouter()
bearer = HTTPBearer(auto_error=False)
settings = get_settings()
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_TURN_FRAMES = 3
MEMBER_CODE_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9_-]{2,39}$")
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class SlidingWindowLimiter:
    def __init__(self, limit: int, window_seconds: int) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self.events: dict[str, deque[float]] = defaultdict(deque)

    def _prune(self, key: str) -> deque[float]:
        now = time.monotonic()
        events = self.events[key]
        while events and now - events[0] > self.window_seconds:
            events.popleft()
        if not events:
            self.events.pop(key, None)
            return deque()
        return events

    def blocked(self, key: str) -> bool:
        return len(self._prune(key)) >= self.limit

    def record_failure(self, key: str) -> None:
        self.events[key].append(time.monotonic())

    def hit(self, key: str) -> bool:
        """Record an event and report whether the key is now over the limit."""
        if self.blocked(key):
            return True
        self.record_failure(key)
        return False

    def clear(self, key: str) -> None:
        self.events.pop(key, None)

    def reset(self) -> None:
        self.events.clear()


admin_limiter = SlidingWindowLimiter(limit=5, window_seconds=60)
face_limiter = SlidingWindowLimiter(limit=10, window_seconds=60)
ip_face_limiter = SlidingWindowLimiter(limit=40, window_seconds=60)
challenge_limiter = SlidingWindowLimiter(limit=30, window_seconds=60)


@dataclass
class Challenge:
    member_code: str
    direction: str
    expires_at: datetime


class ChallengeStore:
    """Short-lived, single-use liveness challenges kept in process memory."""

    def __init__(self, ttl_seconds: int = 120, max_items: int = 5000) -> None:
        self.ttl = timedelta(seconds=ttl_seconds)
        self.max_items = max_items
        self.items: dict[str, Challenge] = {}

    def _purge(self) -> None:
        now = datetime.now(timezone.utc)
        for key in [key for key, item in self.items.items() if item.expires_at <= now]:
            self.items.pop(key, None)
        while len(self.items) >= self.max_items:
            self.items.pop(next(iter(self.items)))

    def issue(self, member_code: str) -> tuple[str, Challenge]:
        self._purge()
        challenge_id = secrets.token_urlsafe(18)
        challenge = Challenge(
            member_code=member_code,
            direction=secrets.choice(["left", "right"]),
            expires_at=datetime.now(timezone.utc) + self.ttl,
        )
        self.items[challenge_id] = challenge
        return challenge_id, challenge

    def consume(self, challenge_id: str, member_code: str) -> Challenge | None:
        challenge = self.items.pop(challenge_id, None)
        if challenge is None or challenge.member_code != member_code:
            return None
        if challenge.expires_at <= datetime.now(timezone.utc):
            return None
        return challenge


challenges = ChallengeStore()


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def needs_reenrollment(member: Member) -> bool:
    provider = active_provider()
    return (
        member.face_provider != provider
        or member.encoding_version != face_model_version(provider)
    )


def member_response(member: Member) -> MemberResponse:
    response = MemberResponse.model_validate(member)
    return response.model_copy(update={"needs_reenrollment": needs_reenrollment(member)})


async def read_image(image: UploadFile) -> bytes:
    if not image.content_type or not image.content_type.startswith("image/"):
        raise AppError("Upload a JPEG, PNG, or WebP image.", "INVALID_IMAGE_TYPE", 400)
    payload = await image.read(MAX_UPLOAD_BYTES + 1)
    if len(payload) > MAX_UPLOAD_BYTES:
        raise AppError("Image must be 10 MB or smaller.", "IMAGE_TOO_LARGE", 413)
    return payload


async def encode_single_face(
    payload: bytes, *, check_quality: bool = True, require_frontal: bool = False
) -> FaceResult:
    try:
        face = await asyncio.to_thread(
            encode_face_with_box, payload, require_single=True, check_quality=check_quality
        )
    except MultipleFacesFoundError as exc:
        raise AppError(str(exc), "MULTIPLE_FACES", 400) from exc
    except FaceNotFoundError as exc:
        raise AppError(str(exc), "FACE_NOT_FOUND", 400) from exc
    except FaceQualityError as exc:
        raise AppError(str(exc), exc.code, 400) from exc
    except FaceServiceError as exc:
        raise AppError(str(exc), "INVALID_FACE_IMAGE", 400) from exc
    if require_frontal and face.yaw is not None and abs(face.yaw) > FRONTAL_YAW_LIMIT:
        raise AppError(
            "Look straight at the camera so the whole face is visible.",
            "FACE_NOT_FRONTAL",
            400,
        )
    return face


async def compatible_members(session: AsyncSession, face: FaceResult) -> list[Member]:
    version = face_model_version(face.provider)
    return list(
        (
            await session.scalars(
                select(Member).where(
                    Member.face_provider == face.provider,
                    Member.encoding_version == version,
                )
            )
        ).all()
    )


async def erase_member(session: AsyncSession, member: Member) -> None:
    """Remove a member, their template and sessions; keep anonymised audit rows."""
    await session.execute(delete(AccessSession).where(AccessSession.member_id == member.id))
    await session.execute(
        update(AuthenticationAttempt)
        .where(AuthenticationAttempt.member_id == member.id)
        .values(member_id=None)
    )
    await session.delete(member)


async def access_from_credentials(
    credentials: HTTPAuthorizationCredentials | None,
    session: AsyncSession,
    *,
    role: str | None = None,
) -> AccessSession:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AppError("Sign in to continue.", "AUTHENTICATION_REQUIRED", 401)
    record = await get_access_session(session, credentials.credentials, role=role)
    if record is None:
        raise AppError("Your session is invalid or expired.", "SESSION_EXPIRED", 401)
    return record


async def require_admin(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    session: AsyncSession = Depends(get_session),
) -> AccessSession:
    return await access_from_credentials(credentials, session, role="admin")


async def require_member(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    session: AsyncSession = Depends(get_session),
) -> AccessSession:
    return await access_from_credentials(credentials, session, role="member")


async def require_any_session(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    session: AsyncSession = Depends(get_session),
) -> AccessSession:
    return await access_from_credentials(credentials, session)


def provider_label(provider: str) -> str:
    return {
        "opencv_sface": "OpenCV SFace",
        "face_recognition": "dlib ResNet",
        "mediapipe": "MediaPipe (demo grade)",
    }.get(provider, provider)


@router.get("/api/public/summary", response_model=PublicSummaryResponse)
async def public_summary(
    session: AsyncSession = Depends(get_session),
) -> PublicSummaryResponse:
    active_members = await session.scalar(
        select(func.count(Member.id)).where(Member.is_active.is_(True))
    )
    return PublicSummaryResponse(
        active_members=int(active_members or 0),
        face_backend=provider_label(active_provider()),
        liveness_mode=settings.liveness_mode,
        demo_mode=settings.demo_mode,
        admin_demo_credentials=settings.admin_uses_default_password,
    )


@router.post("/api/admin/login", response_model=AdminSessionResponse)
async def admin_login(
    credentials: AdminLoginRequest,
    session: AsyncSession = Depends(get_session),
) -> AdminSessionResponse:
    email = credentials.email.strip().lower()
    limiter_key = email or "blank"
    if admin_limiter.blocked(limiter_key):
        raise AppError(
            "Too many sign-in attempts. Wait one minute and try again.",
            "RATE_LIMITED",
            429,
        )
    password_ok = await asyncio.to_thread(
        verify_password, credentials.password, settings.admin_password_hash
    )
    if not (email == settings.admin_email and password_ok):
        admin_limiter.record_failure(limiter_key)
        raise AppError("Email or password is incorrect.", "INVALID_CREDENTIALS", 401)

    admin_limiter.clear(limiter_key)
    token, record = await create_access_session(
        session,
        role="admin",
        subject=settings.admin_email,
        duration_minutes=settings.admin_session_minutes,
    )
    await session.commit()
    return AdminSessionResponse(
        access_token=token,
        expires_at=record.expires_at,
        admin_name=settings.admin_name,
        admin_email=settings.admin_email,
    )


@router.get("/api/admin/me", response_model=AdminProfileResponse)
async def admin_me(_: AccessSession = Depends(require_admin)) -> AdminProfileResponse:
    return AdminProfileResponse(name=settings.admin_name, email=settings.admin_email)


@router.post("/api/auth/logout", response_model=MessageResponse)
async def logout(
    access: AccessSession = Depends(require_any_session),
    session: AsyncSession = Depends(get_session),
) -> MessageResponse:
    await revoke_access_session(session, access)
    await session.commit()
    return MessageResponse(detail="Signed out successfully.")


@router.post("/api/admin/members", response_model=MemberResponse, status_code=201)
async def enroll_member(
    member_code: str = Form(...),
    full_name: str = Form(...),
    email: str = Form(...),
    department: str | None = Form(None),
    consent_confirmed: bool = Form(...),
    image: UploadFile = File(...),
    _: AccessSession = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> MemberResponse:
    code = member_code.strip().upper()
    name = " ".join(full_name.split())
    normalized_email = email.strip().lower()
    normalized_department = " ".join(department.split()) if department else None

    if not consent_confirmed:
        raise AppError(
            "Confirm the member's consent before enrollment.",
            "CONSENT_REQUIRED",
            400,
        )
    if not MEMBER_CODE_PATTERN.fullmatch(code):
        raise AppError(
            "Member ID must be 3–40 characters using letters, numbers, hyphens, or underscores.",
            "INVALID_MEMBER_CODE",
            422,
        )
    if code.startswith("DEMO-"):
        raise AppError("The DEMO- prefix is reserved for self-service demo IDs.", "INVALID_MEMBER_CODE", 422)
    if len(name) < 2 or len(name) > 160:
        raise AppError("Enter the member's full name.", "INVALID_FULL_NAME", 422)
    if not EMAIL_PATTERN.fullmatch(normalized_email):
        raise AppError("Enter a valid email address.", "INVALID_EMAIL", 422)
    if normalized_department and len(normalized_department) > 120:
        raise AppError("Department must be 120 characters or fewer.", "INVALID_DEPARTMENT", 422)

    existing_code = await session.scalar(
        select(Member.id).where(Member.member_code == code)
    )
    if existing_code is not None:
        raise AppError("That member ID is already in use.", "MEMBER_CODE_EXISTS", 409)
    existing_email = await session.scalar(
        select(Member.id).where(Member.email == normalized_email)
    )
    if existing_email is not None:
        raise AppError("That email address is already enrolled.", "EMAIL_EXISTS", 409)

    payload = await read_image(image)
    face = await encode_single_face(payload, require_frontal=True)
    duplicate = find_best_match(
        face.encoding, await compatible_members(session, face), provider=face.provider
    )
    if duplicate is not None:
        raise AppError(
            "This face is already enrolled to another member.",
            "FACE_ALREADY_ENROLLED",
            409,
        )

    encoded = serialize_encoding(face.encoding)
    member = Member(
        member_code=code,
        full_name=name,
        email=normalized_email,
        department=normalized_department,
        face_encoding=encoded,
        face_provider=face.provider,
        encoding_version=face_model_version(face.provider),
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
                "source": "admin",
            },
        )
    except IntegrityError as exc:
        await session.rollback()
        raise AppError(
            "A member with that ID or email already exists.",
            "MEMBER_ALREADY_EXISTS",
            409,
        ) from exc
    await session.refresh(member)
    return member_response(member)


@router.get("/api/admin/members", response_model=MemberListResponse)
async def list_members(
    search: str | None = Query(None, max_length=120),
    status: str = Query("all", pattern="^(all|active|inactive)$"),
    limit: int = Query(100, ge=1, le=250),
    offset: int = Query(0, ge=0),
    _: AccessSession = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> MemberListResponse:
    filters = []
    if status == "active":
        filters.append(Member.is_active.is_(True))
    elif status == "inactive":
        filters.append(Member.is_active.is_(False))
    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        filters.append(
            or_(
                func.lower(Member.member_code).like(term),
                func.lower(Member.full_name).like(term),
                func.lower(Member.email).like(term),
                func.lower(func.coalesce(Member.department, "")).like(term),
            )
        )

    count_query = select(func.count(Member.id))
    query = select(Member).order_by(Member.enrolled_at.desc()).limit(limit).offset(offset)
    if filters:
        count_query = count_query.where(*filters)
        query = query.where(*filters)
    total = await session.scalar(count_query)
    members = list((await session.scalars(query)).all())
    return MemberListResponse(
        items=[member_response(member) for member in members], total=int(total or 0)
    )


async def require_member_record(session: AsyncSession, member_id: int) -> Member:
    member = await session.get(Member, member_id)
    if member is None:
        raise AppError("Member not found.", "MEMBER_NOT_FOUND", 404)
    return member


@router.patch("/api/admin/members/{member_id}/status", response_model=MemberResponse)
async def update_member_status(
    member_id: int,
    change: MemberStatusUpdate,
    _: AccessSession = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> MemberResponse:
    member = await require_member_record(session, member_id)
    if member.is_active == change.is_active:
        return member_response(member)
    member.is_active = change.is_active
    member.updated_at = datetime.now(timezone.utc)
    if not change.is_active:
        await session.execute(
            update(AccessSession)
            .where(
                AccessSession.member_id == member.id,
                AccessSession.revoked_at.is_(None),
            )
            .values(revoked_at=datetime.now(timezone.utc))
        )
    await commit_with_event(
        session,
        "member.activated" if change.is_active else "member.deactivated",
        {"member_code": member.member_code},
    )
    await session.refresh(member)
    return member_response(member)


@router.post("/api/admin/members/{member_id}/face", response_model=MemberResponse)
async def reenroll_member_face(
    member_id: int,
    consent_confirmed: bool = Form(...),
    image: UploadFile = File(...),
    _: AccessSession = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> MemberResponse:
    member = await require_member_record(session, member_id)
    if not consent_confirmed:
        raise AppError("Confirm the member's consent before re-enrollment.", "CONSENT_REQUIRED", 400)
    payload = await read_image(image)
    face = await encode_single_face(payload, require_frontal=True)
    others = [item for item in await compatible_members(session, face) if item.id != member.id]
    if find_best_match(face.encoding, others, provider=face.provider) is not None:
        raise AppError(
            "This face is already enrolled to another member.",
            "FACE_ALREADY_ENROLLED",
            409,
        )
    encoded = serialize_encoding(face.encoding)
    member.face_encoding = encoded
    member.face_provider = face.provider
    member.encoding_version = face_model_version(face.provider)
    member.consent_confirmed_at = datetime.now(timezone.utc)
    member.updated_at = datetime.now(timezone.utc)
    await commit_with_event(
        session,
        "member.face_reenrolled",
        {
            "member_code": member.member_code,
            "provider": face.provider,
            "template": template_fingerprint(encoded),
        },
    )
    await session.refresh(member)
    return member_response(member)


@router.delete("/api/admin/members/{member_id}", response_model=MessageResponse)
async def delete_member(
    member_id: int,
    _: AccessSession = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> MessageResponse:
    member = await require_member_record(session, member_id)
    code = member.member_code
    await erase_member(session, member)
    await commit_with_event(session, "member.erased", {"member_code": code, "reason": "admin"})
    return MessageResponse(detail=f"{code} and their face template were permanently erased.")


def attempt_response(
    attempt: AuthenticationAttempt, member: Member | None
) -> AuthenticationAttemptResponse:
    return AuthenticationAttemptResponse(
        id=attempt.id,
        status=attempt.status,
        member_code=member.member_code if member else None,
        member_name=member.full_name if member else None,
        attempted_at=attempt.attempted_at,
        failure_code=attempt.failure_code,
        liveness=attempt.liveness,
        match_score=attempt.match_score,
    )


async def recent_attempts(
    session: AsyncSession, *, limit: int, status: str | None = None
) -> list[AuthenticationAttemptResponse]:
    query = (
        select(AuthenticationAttempt, Member)
        .outerjoin(Member, AuthenticationAttempt.member_id == Member.id)
        .order_by(AuthenticationAttempt.attempted_at.desc())
        .limit(limit)
    )
    if status:
        query = query.where(AuthenticationAttempt.status == status)
    rows = (await session.execute(query)).all()
    return [attempt_response(attempt, member) for attempt, member in rows]


async def daily_activity(session: AsyncSession, days: int = 7) -> list[DailyActivity]:
    today = datetime.now(timezone.utc).date()
    start = datetime.combine(today - timedelta(days=days - 1), datetime.min.time(), tzinfo=timezone.utc)
    rows = (
        await session.execute(
            select(AuthenticationAttempt.status, AuthenticationAttempt.attempted_at)
            .where(AuthenticationAttempt.attempted_at >= start)
            .limit(50_000)
        )
    ).all()
    buckets = {
        (today - timedelta(days=offset)).isoformat(): {"success": 0, "failed": 0}
        for offset in range(days - 1, -1, -1)
    }
    for status, attempted_at in rows:
        key = as_utc(attempted_at).date().isoformat()
        if key in buckets:
            buckets[key]["success" if status == "success" else "failed"] += 1
    return [DailyActivity(day=day, **counts) for day, counts in buckets.items()]


@router.get("/api/admin/overview", response_model=AdminOverviewResponse)
async def admin_overview(
    _: AccessSession = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> AdminOverviewResponse:
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    total = await session.scalar(select(func.count(Member.id)))
    active = await session.scalar(
        select(func.count(Member.id)).where(Member.is_active.is_(True))
    )
    demo = await session.scalar(select(func.count(Member.id)).where(Member.is_demo.is_(True)))
    attempts_today = await session.scalar(
        select(func.count(AuthenticationAttempt.id)).where(
            AuthenticationAttempt.attempted_at >= today
        )
    )
    successful_today = await session.scalar(
        select(func.count(AuthenticationAttempt.id)).where(
            AuthenticationAttempt.attempted_at >= today,
            AuthenticationAttempt.status == "success",
        )
    )
    liveness_today = await session.scalar(
        select(func.count(AuthenticationAttempt.id)).where(
            AuthenticationAttempt.attempted_at >= today,
            AuthenticationAttempt.status == "success",
            AuthenticationAttempt.liveness == "passed",
        )
    )
    provider = active_provider()
    stale = await session.scalar(
        select(func.count(Member.id)).where(
            or_(
                Member.face_provider != provider,
                Member.encoding_version != face_model_version(provider),
            )
        )
    )
    return AdminOverviewResponse(
        total_members=int(total or 0),
        active_members=int(active or 0),
        authentications_today=int(attempts_today or 0),
        successful_today=int(successful_today or 0),
        demo_members=int(demo or 0),
        liveness_verified_today=int(liveness_today or 0),
        needs_reenrollment=int(stale or 0),
        recent_attempts=await recent_attempts(session, limit=8),
        daily_activity=await daily_activity(session),
    )


@router.get(
    "/api/admin/authentication-attempts",
    response_model=list[AuthenticationAttemptResponse],
)
async def list_authentication_attempts(
    limit: int = Query(50, ge=1, le=250),
    status: str | None = Query(None, pattern="^(success|failed)$"),
    _: AccessSession = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> list[AuthenticationAttemptResponse]:
    return await recent_attempts(session, limit=limit, status=status)


async def record_failure(
    session: AsyncSession,
    *,
    failure_code: str,
    provider: str | None = None,
    member: Member | None = None,
    liveness: str | None = None,
    match_score: float | None = None,
) -> None:
    session.add(
        AuthenticationAttempt(
            member_id=member.id if member else None,
            status="failed",
            face_provider=provider,
            failure_code=failure_code,
            liveness=liveness,
            match_score=match_score,
        )
    )
    await commit_with_event(
        session,
        "auth.failed",
        {"member_code": member.member_code if member else None, "code": failure_code},
    )


@router.post("/api/auth/challenge", response_model=LivenessChallengeResponse)
async def liveness_challenge(
    body: LivenessChallengeRequest, request: Request
) -> LivenessChallengeResponse:
    if settings.liveness_mode == "off":
        raise AppError("Liveness checks are disabled on this server.", "LIVENESS_DISABLED", 400)
    if challenge_limiter.hit(client_ip(request)):
        raise AppError("Too many attempts. Wait one minute and try again.", "RATE_LIMITED", 429)
    # Issued for any member ID so the response never reveals whether it exists.
    challenge_id, challenge = challenges.issue(body.member_code.strip().upper())
    return LivenessChallengeResponse(
        challenge_id=challenge_id,
        direction=challenge.direction,
        expires_at=challenge.expires_at,
    )


async def evaluate_liveness(
    *,
    code: str,
    face: FaceResult,
    challenge_id: str | None,
    turn_images: list[UploadFile],
) -> tuple[str, str | None, str | None]:
    """Return (liveness, failure_code, failure_message)."""
    if settings.liveness_mode == "off":
        return "off", None, None
    if not challenge_id or not turn_images:
        if settings.liveness_mode == "required":
            return (
                "failed",
                "LIVENESS_REQUIRED",
                "A live camera check is required. Use the camera and follow the head-turn prompt.",
            )
        return "skipped", None, None

    challenge = challenges.consume(challenge_id, code)
    if challenge is None:
        return "failed", "LIVENESS_EXPIRED", "The head-turn check expired. Start the scan again."

    turns: list[FaceResult] = []
    for upload in turn_images[:MAX_TURN_FRAMES]:
        try:
            payload = await read_image(upload)
            turns.append(
                await asyncio.to_thread(
                    encode_face_with_box, payload, require_single=True, check_quality=False
                )
            )
        except (AppError, FaceServiceError):
            continue
    result = evaluate_head_turn(face, turns, challenge.direction)
    if result.passed:
        return "passed", None, None
    return "failed", result.code, result.message


@router.post("/api/auth/face", response_model=FaceAuthenticationResponse)
async def authenticate_face(
    request: Request,
    member_code: str = Form(...),
    image: UploadFile = File(...),
    challenge_id: str | None = Form(None),
    turn_images: list[UploadFile] | None = File(None),
    session: AsyncSession = Depends(get_session),
) -> FaceAuthenticationResponse:
    code = member_code.strip().upper()
    limiter_key = code or "blank"
    if face_limiter.blocked(limiter_key) or ip_face_limiter.hit(client_ip(request)):
        raise AppError(
            "Too many attempts. Wait one minute and try again.",
            "RATE_LIMITED",
            429,
        )
    payload = await read_image(image)
    member = await session.scalar(select(Member).where(Member.member_code == code))
    try:
        face = await encode_single_face(payload)
    except AppError as exc:
        await record_failure(session, failure_code=exc.code, member=member)
        raise

    distance = None
    if (
        member is not None
        and member.is_active
        and member.face_provider == face.provider
        and member.encoding_version == face_model_version(face.provider)
    ):
        stored_match = find_best_match(face.encoding, [member], provider=face.provider)
        if stored_match is not None:
            _, distance = stored_match

    if member is None or distance is None:
        face_limiter.record_failure(limiter_key)
        await record_failure(
            session, failure_code="FACE_AUTH_FAILED", provider=face.provider, member=member
        )
        raise AppError(
            "Authentication failed. Check your member ID and try a fresh face scan.",
            "FACE_AUTH_FAILED",
            401,
        )

    score = similarity_from_distance(distance, face.provider)
    liveness, failure_code, failure_message = await evaluate_liveness(
        code=code, face=face, challenge_id=challenge_id, turn_images=turn_images or []
    )
    if failure_code:
        face_limiter.record_failure(limiter_key)
        await record_failure(
            session,
            failure_code=failure_code,
            provider=face.provider,
            member=member,
            liveness="failed",
            match_score=score,
        )
        raise AppError(failure_message or "Liveness check failed.", failure_code, 401)

    face_limiter.clear(limiter_key)
    now = datetime.now(timezone.utc)
    member.last_authenticated_at = now
    member.successful_auth_count += 1
    session.add(
        AuthenticationAttempt(
            member_id=member.id,
            status="success",
            distance=distance,
            face_provider=face.provider,
            liveness=liveness,
            match_score=score,
        )
    )
    token, access = await create_access_session(
        session,
        role="member",
        subject=member.member_code,
        duration_minutes=settings.member_session_minutes,
        member_id=member.id,
    )
    await commit_with_event(
        session,
        "auth.success",
        {"member_code": member.member_code, "liveness": liveness, "provider": face.provider},
    )
    await session.refresh(member)
    return FaceAuthenticationResponse(
        access_token=token,
        expires_at=access.expires_at,
        member=member_response(member),
        authenticated_at=now,
        match_score=score,
        match_threshold=similarity_from_distance(match_threshold(face.provider), face.provider),
        liveness=liveness,
        assurance="high" if liveness == "passed" else "standard",
    )


async def active_member_for(session: AsyncSession, access: AccessSession) -> Member:
    member = await session.get(Member, access.member_id) if access.member_id else None
    if member is None or not member.is_active:
        await revoke_access_session(session, access)
        await session.commit()
        raise AppError("Your member access is no longer active.", "MEMBER_INACTIVE", 401)
    return member


@router.get("/api/auth/me", response_model=CurrentMemberResponse)
async def current_member(
    access: AccessSession = Depends(require_member),
    session: AsyncSession = Depends(get_session),
) -> CurrentMemberResponse:
    member = await active_member_for(session, access)
    return CurrentMemberResponse(
        member=member_response(member),
        session_expires_at=access.expires_at,
        session_started_at=access.created_at,
    )


@router.get("/api/auth/me/activity", response_model=MemberActivityResponse)
async def current_member_activity(
    access: AccessSession = Depends(require_member),
    session: AsyncSession = Depends(get_session),
) -> MemberActivityResponse:
    member = await active_member_for(session, access)
    attempts = (
        await session.scalars(
            select(AuthenticationAttempt)
            .where(AuthenticationAttempt.member_id == member.id)
            .order_by(AuthenticationAttempt.attempted_at.desc())
            .limit(8)
        )
    ).all()
    return MemberActivityResponse(items=[attempt_response(item, member) for item in attempts])
