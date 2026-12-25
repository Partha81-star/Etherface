from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .access_api import require_admin
from .chain_service import (
    ChainServiceError,
    HashAlreadyRegisteredError,
    chain_info,
    explorer_url,
    get_chain_service,
)
from .database import get_session
from .errors import AppError
from .ledger_service import latest_anchor, ledger_count, verify_ledger
from .models import AccessSession, ChainAnchor, LedgerEvent
from .schemas import (
    AnchorVerification,
    ChainAnchorResponse,
    ChainStatus,
    LedgerEventResponse,
    LedgerIntegrity,
    LedgerResponse,
    LedgerVerificationResponse,
)


router = APIRouter()


def chain_status() -> ChainStatus:
    info = chain_info()
    return ChainStatus(**info.__dict__)


def integrity_model(report) -> LedgerIntegrity:
    return LedgerIntegrity(
        valid=report.valid,
        checked=report.checked,
        first_invalid_sequence=report.first_invalid_sequence,
        reason=report.reason,
    )


def anchor_response(anchor: ChainAnchor, status: str = "unknown") -> ChainAnchorResponse:
    return ChainAnchorResponse(
        ledger_sequence=anchor.ledger_sequence,
        head_hash=anchor.head_hash,
        tx_hash=anchor.tx_hash,
        block_number=anchor.block_number,
        chain_id=anchor.chain_id,
        network=anchor.network,
        contract_address=anchor.contract_address,
        anchored_at=anchor.anchored_at,
        explorer_url=explorer_url(anchor.tx_hash, anchor.chain_id),
        status=status,
    )


def _check_anchor(anchor: ChainAnchor, hashes: dict[int, str]) -> tuple[str, str]:
    """Compare an anchor against the recomputed ledger and the live chain."""
    local = hashes.get(anchor.ledger_sequence)
    if local is None:
        return "ledger_missing", "The anchored ledger record no longer verifies locally."
    if local != anchor.head_hash:
        return "mismatch", "The ledger was modified after this point was anchored."
    try:
        service = get_chain_service()
        same_chain = (
            service.chain_id == anchor.chain_id
            and service.contract_address.lower() == anchor.contract_address.lower()
        )
        if same_chain and service.mode == "embedded":
            # A restarted embedded EVM comes back with the same chain id and
            # contract address but none of its earlier transactions, so an old
            # anchor would otherwise look like it vanished from the chain.
            same_chain = service.has_transaction(anchor.tx_hash)
        if not same_chain:
            return (
                "unavailable",
                "Anchored on a different chain session than the one connected now "
                "(the embedded EVM resets on restart).",
            )
        record = service.verify_hash(bytes.fromhex(anchor.head_hash.removeprefix("0x")))
    except ChainServiceError as exc:
        return "unavailable", str(exc)
    if record is None:
        return "not_found", "The anchor transaction was not found on-chain."
    return "verified", "The ledger head matches the on-chain record."


@router.get("/api/admin/ledger", response_model=LedgerResponse)
async def get_ledger(
    limit: int = Query(40, ge=1, le=200),
    _: AccessSession = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> LedgerResponse:
    report = await verify_ledger(session)
    events = (
        await session.scalars(
            select(LedgerEvent).order_by(LedgerEvent.sequence.desc()).limit(limit)
        )
    ).all()
    anchors = (
        await session.scalars(
            select(ChainAnchor).order_by(ChainAnchor.ledger_sequence.desc()).limit(10)
        )
    ).all()
    last_anchor = anchors[0] if anchors else None
    anchored_through = last_anchor.ledger_sequence if last_anchor else 0
    total = await ledger_count(session)
    status = await asyncio.to_thread(chain_status)
    return LedgerResponse(
        total_events=total,
        head_sequence=report.head_sequence,
        head_hash=report.head_hash,
        integrity=integrity_model(report),
        unanchored_events=max(0, (report.head_sequence or 0) - anchored_through),
        events=[
            LedgerEventResponse(
                sequence=event.sequence,
                event_type=event.event_type,
                payload=json.loads(event.payload),
                prev_hash=event.prev_hash,
                event_hash=event.event_hash,
                created_at=event.created_at,
                anchored=event.sequence <= anchored_through,
            )
            for event in events
        ],
        anchors=[anchor_response(anchor) for anchor in anchors],
        chain=status,
    )


@router.post("/api/admin/ledger/anchor", response_model=ChainAnchorResponse, status_code=201)
async def anchor_ledger(
    _: AccessSession = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> ChainAnchorResponse:
    report = await verify_ledger(session)
    if not report.valid:
        raise AppError(
            "The ledger failed its integrity check, so it cannot be anchored.",
            "LEDGER_INVALID",
            409,
        )
    if report.head_sequence is None or report.head_hash is None:
        raise AppError("There are no ledger events to anchor yet.", "LEDGER_EMPTY", 409)
    previous = await latest_anchor(session)
    if previous is not None and previous.ledger_sequence >= report.head_sequence:
        raise AppError("The latest ledger head is already anchored.", "ALREADY_ANCHORED", 409)

    try:
        service = await asyncio.to_thread(get_chain_service)
        head = bytes.fromhex(report.head_hash.removeprefix("0x"))
        uri = f"etherface://ledger/{report.head_sequence}"
        receipt = await asyncio.to_thread(service.register_hash, head, uri)
        chain_id = await asyncio.to_thread(lambda: service.chain_id)
        network = await asyncio.to_thread(lambda: service.network_name)
        contract = await asyncio.to_thread(lambda: service.contract_address)
    except HashAlreadyRegisteredError as exc:
        raise AppError(str(exc), "HASH_ALREADY_REGISTERED", 409) from exc
    except ChainServiceError as exc:
        raise AppError(str(exc), "CHAIN_UNAVAILABLE", 503) from exc

    tx_hash = receipt["transactionHash"].hex()
    if not tx_hash.startswith("0x"):
        tx_hash = f"0x{tx_hash}"
    anchor = ChainAnchor(
        ledger_sequence=report.head_sequence,
        head_hash=report.head_hash,
        tx_hash=tx_hash,
        block_number=int(receipt["blockNumber"]),
        chain_id=chain_id,
        network=network,
        contract_address=contract,
    )
    session.add(anchor)
    await session.commit()
    await session.refresh(anchor)
    return anchor_response(anchor, status="verified")


@router.post("/api/admin/ledger/verify", response_model=LedgerVerificationResponse)
async def verify_ledger_and_anchors(
    _: AccessSession = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> LedgerVerificationResponse:
    report = await verify_ledger(session)
    anchors = (
        await session.scalars(
            select(ChainAnchor).order_by(ChainAnchor.ledger_sequence.desc()).limit(10)
        )
    ).all()
    results = []
    for anchor in anchors:
        status, detail = await asyncio.to_thread(_check_anchor, anchor, report.hashes)
        results.append(
            AnchorVerification(
                ledger_sequence=anchor.ledger_sequence,
                head_hash=anchor.head_hash,
                status=status,
                detail=detail,
            )
        )
    return LedgerVerificationResponse(
        integrity=integrity_model(report),
        anchors=results,
        verified_at=datetime.now(timezone.utc),
    )

