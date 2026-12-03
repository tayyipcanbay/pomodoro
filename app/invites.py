"""Invite codes: 16 random characters (about 79 bits), shown once, stored as a SHA-256 hash."""

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models import Invite

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L
LENGTH = 16


def normalize(code: str) -> str:
    return "".join(ch for ch in (code or "").upper() if ch.isalnum())[:64]


def hash_code(code: str) -> str:
    return hashlib.sha256(normalize(code).encode()).hexdigest()


def new_code() -> str:
    raw = "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))
    return "-".join(raw[i:i + 4] for i in range(0, LENGTH, 4))


def create(db: Session, note: str, days: int, created_by: uuid.UUID | None, plan: str = "basic") -> tuple[str, Invite]:
    code = new_code()
    invite = Invite(
        code_hash=hash_code(code),
        note=note.strip()[:200],
        created_by=created_by,
        expires_at=datetime.now(timezone.utc) + timedelta(days=days),
        plan=plan,
    )
    db.add(invite)
    return code, invite


def redeem(db: Session, code: str) -> tuple[uuid.UUID, str] | None:
    """Mark the invite used and return (its id, its plan), in one atomic statement.
    Two people racing with the same code: only one UPDATE matches."""
    if len(normalize(code)) != LENGTH:
        return None
    now = datetime.now(timezone.utc)
    return db.execute(
        update(Invite)
        .where(Invite.code_hash == hash_code(code), Invite.used_at.is_(None), Invite.expires_at > now)
        .values(used_at=now)
        .returning(Invite.id, Invite.plan)
    ).first()
