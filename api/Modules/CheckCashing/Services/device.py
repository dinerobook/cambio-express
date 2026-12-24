"""Check cashing — the one activated computer (owner, 2026-11-09).

Check cashing runs on one computer per store, inside the DineroBook
Check Desk Windows app. The app holds a key in the computer's security
chip that cannot be copied out; activating stores its public half.
From then on the app signs a fresh challenge every few minutes, and
the answer is a short-lived proof in an httpOnly cookie
(``db_check_device_<store id>``, scoped to the check cashing API).
Every check cashing route refuses a request without it, so neither a
password nor a copied browser is enough to cash checks from elsewhere.

A computer activated in a plain browser before the app existed has no
public key: its cookie is a random key whose sha256 is stored. It
keeps working until another computer takes over.

Activating another computer switches the old one off, once every
``MOVE_EVERY``. Rules: ``INVARIANTS.md`` ("One computer").
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import jwt
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import load_der_public_key
from sqlalchemy.orm import Session

from api.Core.Clock import utc_now, utc_timestamp
from api.Modules.Auth.Services.jwt_issuer import JWT_ALGORITHM, _secret
from api.Modules.CheckCashing.Models import CheckDevice
from api.Modules.CheckCashing.Services import CheckCashingConflictError

COOKIE_PREFIX = "db_check_device_"
COOKIE_PATH = "/api/v2/check-cashing"
# How long one signature opens check cashing. The page signs again
# well before (frontend/src/api/checkCashing.ts PROVE_EVERY_MS).
PROOF_TTL = timedelta(minutes=15)
CHALLENGE_TTL = timedelta(minutes=2)
# What the app puts in front of the challenge it signs
# (desktop/windows/CheckDesk.Core/DeviceBridge.cs Purpose).
SIGN_PURPOSE = "dinerobook-check-desk:v1:"
# A store moves check cashing to another computer once in this time
# (owner, 2026-12-23); sooner needs the platform's OK.
MOVE_EVERY = timedelta(days=30)
# ``last_seen_at`` is written at most this often (a read is not a write).
SEEN_EVERY = timedelta(minutes=10)
# Phones and tablets announce themselves with "Mobi" / "Android" /
# "iPad"; check cashing is desktop only.
MOBILE_MARKERS = ("mobi", "android", "iphone", "ipad")


def cookie_name(store_id: int) -> str:
    return f"{COOKIE_PREFIX}{store_id}"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def looks_mobile(user_agent: str) -> bool:
    ua = (user_agent or "").lower()
    return any(m in ua for m in MOBILE_MARKERS)


def active_device(db: Session, store_id: int) -> CheckDevice | None:
    return (
        db.query(CheckDevice)
        .filter(CheckDevice.store_id == store_id, CheckDevice.revoked_at.is_(None))
        .order_by(CheckDevice.id.desc())
        .first()
    )


@dataclass
class DeviceState:
    # this: the request comes from the activated computer;
    # other: another computer is activated; none: nothing activated.
    state: str
    device: CheckDevice | None


def device_state(db: Session, store_id: int, cookie: str | None) -> DeviceState:
    device = active_device(db, store_id)
    if device is None:
        return DeviceState("none", None)
    if cookie and (
        _claims(cookie, "check-device-proof", store_id).get("device") == device.id
        if device.public_key
        else secrets.compare_digest(device.token_hash, _hash(cookie))
    ):
        return DeviceState("this", device)
    return DeviceState("other", device)


# ── The computer's own key ─────────────────────────────────────


def _token(audience: str, store_id: int, ttl: timedelta, **claims: Any) -> str:
    return jwt.encode(
        {
            "aud": audience, "store_id": store_id,
            "exp": utc_timestamp(utc_now() + ttl), **claims,
        },
        _secret(), algorithm=JWT_ALGORITHM,
    )


def _claims(token: str, audience: str, store_id: int) -> dict[str, Any]:
    """What a token of ours says; empty when it is not one, is for
    another store or purpose, or is too old."""
    try:
        claims: dict[str, Any] = jwt.decode(
            token, _secret(), algorithms=[JWT_ALGORITHM], audience=audience,
            options={"require": ["exp", "aud"]},
        )
    except jwt.PyJWTError:
        return {}
    return claims if claims.get("store_id") == store_id else {}


def new_challenge(store_id: int) -> str:
    """Something only just made for the computer to sign, so an old
    signature is worth nothing."""
    return _token(
        "check-device-challenge", store_id, CHALLENGE_TTL,
        nonce=secrets.token_urlsafe(16),
    )


def new_proof(device: CheckDevice) -> str:
    return _token(
        "check-device-proof", device.store_id, PROOF_TTL, device=device.id,
    )


def signed_here(
    store_id: int, *, public_key: str, challenge: str, signature: str,
) -> bool:
    """The caller holds the private half of ``public_key``: it signed
    this store's fresh challenge with it."""
    if not _claims(challenge, "check-device-challenge", store_id):
        return False
    try:
        key = load_der_public_key(base64.b64decode(public_key, validate=True))
        if not isinstance(key, ec.EllipticCurvePublicKey):
            return False
        key.verify(
            base64.b64decode(signature, validate=True),
            (SIGN_PURPOSE + challenge).encode(), ec.ECDSA(hashes.SHA256()),
        )
    except (InvalidSignature, UnsupportedAlgorithm, ValueError, binascii.Error):
        return False
    return True


# ── Moving ─────────────────────────────────────────────────────


def move_blocked_until(
    db: Session, store_id: int, public_key: str | None = None,
) -> datetime | None:
    """When the store may move check cashing to the computer with
    ``public_key`` (None: some other computer); None = now. The first
    computer, the same computer again and leaving a plain browser for
    the app are not moves."""
    rows = (
        db.query(CheckDevice)
        .filter(CheckDevice.store_id == store_id, CheckDevice.public_key.isnot(None))
        .order_by(CheckDevice.id)
        .all()
    )
    if not rows or rows[-1].public_key == public_key or rows[-1].move_allowed_at:
        return None
    moves = [b.created_at for a, b in zip(rows, rows[1:]) if a.public_key != b.public_key]
    until: datetime | None = moves[-1] + MOVE_EVERY if moves else None
    return until if until is not None and until > utc_now() else None


def allow_move(db: Session, store_id: int) -> CheckDevice:
    """The platform lets a store move once more before its time is up."""
    if move_blocked_until(db, store_id) is None:
        raise CheckCashingConflictError("This store can already move check cashing.")
    row = last_device(db, store_id)
    assert row is not None  # a blocked move means there was one
    row.move_allowed_at = utc_now()
    db.flush()
    return row


def last_device(db: Session, store_id: int) -> CheckDevice | None:
    """The computer last activated, switched off or not."""
    return (
        db.query(CheckDevice)
        .filter(CheckDevice.store_id == store_id)
        .order_by(CheckDevice.id.desc())
        .first()
    )


def touch(db: Session, device: CheckDevice) -> bool:
    """Note that the computer was used; True when a write is due."""
    now = utc_now()
    if device.last_seen_at is None or now - device.last_seen_at >= SEEN_EVERY:
        device.last_seen_at = now
        return True
    return False


def activate(
    db: Session, store_id: int, *, name: str, user_id: int, user_agent: str,
    public_key: str,
) -> tuple[CheckDevice, CheckDevice | None]:
    """Make the computer holding ``public_key`` (the caller checked
    ``signed_here``) the store's check cashing computer. Returns the new
    row and the computer it replaced, if any."""
    if looks_mobile(user_agent):
        raise CheckCashingConflictError(
            "Check cashing works on a desktop computer only. Activate it on the store PC.",
        )
    until = move_blocked_until(db, store_id, public_key)
    if until is not None:
        raise CheckCashingConflictError(
            "Check cashing moved to another computer less than 30 days ago. "
            "Contact DineroBook support to move it again now.",
        )
    last = last_device(db, store_id)
    old = active_device(db, store_id)
    now = utc_now()
    if old is not None:
        old.revoked_at = now
        old.revoked_by = user_id
    row = CheckDevice(
        store_id=store_id, name=name.strip(), public_key=public_key,
        # Opens nothing: a computer with a public key proves itself with it.
        token_hash=_hash(secrets.token_urlsafe(32)),
        # Setting the same computer up again does not use up an allowed move.
        move_allowed_at=(
            last.move_allowed_at
            if last is not None and last.public_key == public_key else None
        ),
        created_by=user_id, created_at=now, last_seen_at=now,
    )
    db.add(row)
    db.flush()
    return row, old


def switch_off(db: Session, store_id: int, *, user_id: int) -> CheckDevice:
    """Switch check cashing off on the activated computer."""
    device = active_device(db, store_id)
    if device is None:
        raise CheckCashingConflictError("No computer is activated for check cashing.")
    device.revoked_at = utc_now()
    device.revoked_by = user_id
    db.flush()
    return device
