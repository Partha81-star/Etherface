"""Tamper-evident audit ledger.

Every security-relevant event (enrollment, status change, erasure, sign-in) is
appended as a record whose hash covers the previous record's hash. Editing or
deleting any historical row breaks every hash after it. The latest hash (the
"head") can be anchored on-chain so the database owner cannot rewrite history
without the mismatch being provable.

Ledger payloads contain member IDs and outcome codes only: no names, emails,
images or face templates. The ledger is append-only, so it must never hold data
that a member could later ask to have erased.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import ChainAnchor, LedgerEvent


GENESIS_HASH = "0x" + "0" * 64
ledger_lock = asyncio.Lock()


def canonical_payload(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def compute_event_hash(
    *, sequence: int, event_type: str, payload: str, prev_hash: str, created_at: datetime
) -> str:
    digest = hashlib.sha256()
    for part in (prev_hash, str(sequence), event_type, payload, _timestamp(created_at)):
        digest.update(part.encode("utf-8"))
        digest.update(b"\x1f")
    return "0x" + digest.hexdigest()


async def append_event(
    session: AsyncSession, event_type: str, payload: dict[str, Any]
) -> LedgerEvent:
    """Add an event to the current transaction. Hold ``ledger_lock`` until commit."""
    head = await session.scalar(
        select(LedgerEvent).order_by(LedgerEvent.sequence.desc()).limit(1)
    )
    sequence = 1 if head is None else head.sequence + 1
    prev_hash = GENESIS_HASH if head is None else head.event_hash
    created_at = datetime.now(timezone.utc)
    body = canonical_payload(payload)
    event = LedgerEvent(
        sequence=sequence,
        event_type=event_type,
        payload=body,
        prev_hash=prev_hash,
        event_hash=compute_event_hash(
            sequence=sequence,
            event_type=event_type,
            payload=body,
            prev_hash=prev_hash,
            created_at=created_at,
        ),
        created_at=created_at,
    )
    session.add(event)
    await session.flush()
    return event


async def commit_with_event(
    session: AsyncSession, event_type: str, payload: dict[str, Any]
) -> LedgerEvent:
    """Append an event and commit the surrounding transaction atomically."""
    async with ledger_lock:
        event = await append_event(session, event_type, payload)
        await session.commit()
        return event


@dataclass(frozen=True)
class IntegrityReport:
    valid: bool
    checked: int
    head_sequence: int | None
    head_hash: str | None
    first_invalid_sequence: int | None
    reason: str | None
    hashes: dict[int, str]


async def verify_ledger(session: AsyncSession) -> IntegrityReport:
    """Recompute every hash in order and report the first break, if any."""
    events = (
        await session.scalars(select(LedgerEvent).order_by(LedgerEvent.sequence.asc()))
    ).all()
    expected_prev = GENESIS_HASH
    hashes: dict[int, str] = {}
    for index, event in enumerate(events, start=1):
        if event.sequence != index:
            return IntegrityReport(False, index - 1, None, None, event.sequence, "A ledger record is missing.", hashes)
        if event.prev_hash != expected_prev:
            return IntegrityReport(False, index - 1, None, None, event.sequence, "The hash link to the previous record is broken.", hashes)
        recomputed = compute_event_hash(
            sequence=event.sequence,
            event_type=event.event_type,
            payload=event.payload,
            prev_hash=event.prev_hash,
            created_at=event.created_at,
        )
        if recomputed != event.event_hash:
            return IntegrityReport(False, index - 1, None, None, event.sequence, "A record's contents no longer match its hash.", hashes)
        hashes[event.sequence] = recomputed
        expected_prev = recomputed
    head = events[-1] if events else None
    return IntegrityReport(
        True,
        len(events),
        head.sequence if head else None,
        head.event_hash if head else None,
        None,
        None,
        hashes,
    )


async def ledger_count(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count(LedgerEvent.id))) or 0)


async def latest_anchor(session: AsyncSession) -> ChainAnchor | None:
    return await session.scalar(
        select(ChainAnchor).order_by(ChainAnchor.ledger_sequence.desc()).limit(1)
    )
