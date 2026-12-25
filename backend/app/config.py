from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv


BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_DIR = BACKEND_DIR.parent
load_dotenv(BACKEND_DIR / ".env")

APP_VERSION = "3.0.0"

# PBKDF2 hash of the local-only default password "admin123". Deployments must
# override it with ADMIN_PASSWORD or ADMIN_PASSWORD_HASH.
DEFAULT_ADMIN_PASSWORD_HASH = (
    "pbkdf2_sha256$310000$ZXRoZXJmYWNlLWxvY2FsLWFkbWluLXYx$"
    "d0x4RJEWVpe2mEmtsaDSlkqs-8oLnnfZV1hfwIQB8Dc"
)

LIVENESS_MODES = {"off", "optional", "required"}
CHAIN_MODES = {"auto", "rpc", "embedded", "off"}


def _flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def normalize_database_url(url: str) -> str:
    """Accept the URL formats hosting providers hand out and pick an async driver."""
    url = url.strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://"):]
    if url.startswith("sqlite:///"):
        url = "sqlite+aiosqlite:///" + url[len("sqlite:///"):]
    return url


def _default_static_dir() -> Path:
    configured = os.getenv("STATIC_DIR")
    if configured:
        return Path(configured)
    return PROJECT_DIR / "frontend" / "dist"


@dataclass(frozen=True)
class Settings:
    database_url: str
    rpc_url: str
    private_key: str | None
    contract_address: str | None
    chain_mode: str
    chain_network_name: str | None
    face_backend: str
    face_match_tolerance: float
    face_model_dir: Path
    frontend_origin: str
    chain_artifact_path: Path
    static_dir: Path
    admin_name: str
    admin_email: str
    admin_password_hash: str
    admin_uses_default_password: bool
    admin_session_minutes: int
    member_session_minutes: int
    demo_mode: bool
    demo_member_ttl_hours: int
    demo_member_limit: int
    liveness_mode: str


def _admin_password_hash() -> tuple[str, bool]:
    explicit_hash = (os.getenv("ADMIN_PASSWORD_HASH") or "").strip().strip("'\"")
    if explicit_hash:
        return explicit_hash, False
    plain = os.getenv("ADMIN_PASSWORD") or ""
    if plain:
        from .passwords import hash_password

        return hash_password(plain), False
    return DEFAULT_ADMIN_PASSWORD_HASH, True


@lru_cache
def get_settings() -> Settings:
    tolerance = float(os.getenv("FACE_MATCH_TOLERANCE", "0.6"))
    if not 0 < tolerance <= 2:
        raise ValueError("FACE_MATCH_TOLERANCE must be greater than 0 and at most 2")

    liveness_mode = os.getenv("LIVENESS_MODE", "optional").strip().lower()
    if liveness_mode not in LIVENESS_MODES:
        raise ValueError("LIVENESS_MODE must be off, optional, or required")

    chain_mode = os.getenv("CHAIN_MODE", "auto").strip().lower()
    if chain_mode not in CHAIN_MODES:
        raise ValueError("CHAIN_MODE must be auto, rpc, embedded, or off")

    password_hash, uses_default = _admin_password_hash()

    return Settings(
        # A host may pass an empty DATABASE_URL when the field is left blank;
        # fall back to the image's writable SQLite path instead of crashing.
        database_url=normalize_database_url(
            (os.getenv("DATABASE_URL") or "").strip()
            or (os.getenv("DEFAULT_DATABASE_URL") or "").strip()
            or "sqlite+aiosqlite:///./face_verify.db"
        ),
        rpc_url=os.getenv("RPC_URL", "http://127.0.0.1:8545"),
        private_key=os.getenv("PRIVATE_KEY") or None,
        contract_address=os.getenv("CONTRACT_ADDRESS") or None,
        chain_mode=chain_mode,
        chain_network_name=os.getenv("CHAIN_NETWORK_NAME") or None,
        face_backend=os.getenv("FACE_BACKEND", "auto").strip().lower(),
        face_match_tolerance=tolerance,
        face_model_dir=Path(
            os.getenv("FACE_MODEL_DIR", str(BACKEND_DIR / "models"))
        ),
        frontend_origin=os.getenv("FRONTEND_ORIGIN", "http://localhost:5173"),
        chain_artifact_path=Path(
            os.getenv(
                "CHAIN_ARTIFACT_PATH",
                str(BACKEND_DIR / "chain" / "deployed_address.json"),
            )
        ),
        static_dir=_default_static_dir(),
        admin_name=os.getenv("ADMIN_NAME", "Administrator").strip(),
        admin_email=os.getenv(
            "ADMIN_EMAIL", "admin@faceverify.local"
        ).strip().lower(),
        admin_password_hash=password_hash,
        admin_uses_default_password=uses_default,
        admin_session_minutes=int(os.getenv("ADMIN_SESSION_MINUTES", "480")),
        member_session_minutes=int(os.getenv("MEMBER_SESSION_MINUTES", "60")),
        demo_mode=_flag("DEMO_MODE", False),
        demo_member_ttl_hours=int(os.getenv("DEMO_MEMBER_TTL_HOURS", "24")),
        demo_member_limit=int(os.getenv("DEMO_MEMBER_LIMIT", "250")),
        liveness_mode=liveness_mode,
    )
