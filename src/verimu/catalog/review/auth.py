"""Curator accounts and passwords for the simple LAN login (design §11.4).

Passwords are stored only as salted scrypt hashes (Python standard library).
"""

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass

from sqlalchemy import Connection, insert, select, update

from verimu.catalog.model.tables import curator

_N, _R, _P = 2**14, 8, 1
MIN_PASSWORD = 8
ROLES = ("curator", "adjudicator")


class AccountError(ValueError):
    """An account change was refused."""


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    b64 = lambda b: base64.b64encode(b).decode("ascii")  # noqa: E731
    return f"scrypt${_N}${_R}${_P}${b64(salt)}${b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        candidate = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt),
                                   n=int(n), r=int(r), p=int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(candidate, base64.b64decode(digest))


@dataclass(frozen=True)
class Curator:
    id: int
    name: str
    role: str
    active: bool


def _row(r) -> Curator:
    return Curator(r.id, r.name, r.role, r.active)


def _check_password(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise AccountError(f"A password needs at least {MIN_PASSWORD} characters.")


def add_curator(conn: Connection, name: str, password: str, role: str = "curator") -> Curator:
    name = name.strip()
    if not name:
        raise AccountError("A curator needs a name.")
    if role not in ROLES:
        raise AccountError(f"Role must be one of {', '.join(ROLES)}.")
    _check_password(password)
    if get_curator(conn, name) is not None:
        raise AccountError(f"A curator named {name!r} already exists.")
    row = conn.execute(insert(curator).values(name=name, password_hash=hash_password(password),
                                              role=role)
                       .returning(curator.c.id, curator.c.name, curator.c.role,
                                  curator.c.active)).one()
    return _row(row)


def get_curator(conn: Connection, name: str) -> Curator | None:
    row = conn.execute(select(curator).where(curator.c.name == name)).one_or_none()
    return None if row is None else _row(row)


def curator_by_id(conn: Connection, curator_id: int) -> Curator | None:
    row = conn.execute(select(curator).where(curator.c.id == curator_id)).one_or_none()
    return None if row is None else _row(row)


def list_curators(conn: Connection) -> list[Curator]:
    return [_row(r) for r in conn.execute(select(curator).order_by(curator.c.name))]


def set_password(conn: Connection, name: str, password: str) -> None:
    _check_password(password)
    if conn.execute(update(curator).where(curator.c.name == name)
                    .values(password_hash=hash_password(password))).rowcount != 1:
        raise AccountError(f"No curator named {name!r}.")


def set_active(conn: Connection, name: str, active: bool) -> None:
    if conn.execute(update(curator).where(curator.c.name == name)
                    .values(active=active)).rowcount != 1:
        raise AccountError(f"No curator named {name!r}.")


def authenticate(conn: Connection, name: str, password: str) -> Curator | None:
    """The curator, if the name and password match an active account."""
    row = conn.execute(select(curator).where(curator.c.name == name.strip())).one_or_none()
    if row is None:
        verify_password(password, _DUMMY_HASH)  # same work as a real check
        return None
    if not verify_password(password, row.password_hash) or not row.active:
        return None
    return _row(row)


_DUMMY_HASH = hash_password("not-a-real-account")
