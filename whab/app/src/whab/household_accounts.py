"""Owner-issued invitations, verified WebAuthn ceremonies and revocable browser sessions."""

import hashlib
import json
import os
import secrets
import stat
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from threading import RLock

from fido2.server import Fido2Server, reject_cross_origin
from fido2.webauthn import (
    AttestedCredentialData,
    AuthenticationResponse,
    PublicKeyCredentialRpEntity,
    PublicKeyCredentialUserEntity,
    RegistrationResponse,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

TRUST_SECONDS = 30 * 24 * 3600
CHALLENGE_SECONDS = 120
_VERIFY = UserVerificationRequirement.REQUIRED


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@dataclass(frozen=True)
class Identity:
    user_id: str
    name: str
    owner: bool
    grants: dict
    session_id: str = ""

    def permission(self, budget):
        if self.owner:
            return "view" if budget == "demo" else "edit"
        return self.grants.get(budget) if budget != "demo" else None


class Accounts:
    """One household owner process. Pending invitations and challenges never survive restart."""

    def __init__(self, settings, policy):
        origin = "https://" + policy.authority
        namespace = digest(f"{settings.plaid_env}|{origin}|{policy.budget_id}")
        self.path = settings.home / "access" / f"{namespace}.sqlite3"
        self.server = Fido2Server(
            PublicKeyCredentialRpEntity(id=policy.hostname, name="WHAB"),
            verify_origin=lambda actual: actual == origin,
            verify_top_origin=reject_cross_origin,
            timeout=CHALLENGE_SECONDS * 1000,
        )
        self.lock = RLock()
        self.invites = {}
        self.challenges = {}

    @contextmanager
    def _database(self):
        # Other storage plugins can start without loading the SQLite driver.
        import sqlite3

        folder = self.path.parent
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = folder.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Private account directory unavailable")
        if not self.path.is_symlink() and not self.path.exists():
            self.path.touch(mode=0o600, exist_ok=False)
        info = self.path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Private account store unavailable")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("""CREATE TABLE IF NOT EXISTS people (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, owner INTEGER NOT NULL,
                grants TEXT NOT NULL, credential BLOB NOT NULL UNIQUE, counter INTEGER NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL,
                person TEXT REFERENCES people(id) ON DELETE CASCADE,
                created INTEGER NOT NULL, expires INTEGER NOT NULL)""")
            yield db

    def _prune(self):
        for pending in (self.invites, self.challenges):
            for key, value in list(pending.items()):
                if value[0] <= time.monotonic():
                    del pending[key]

    def people(self):
        with self.lock, self._database() as db:
            return [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "owner": bool(row["owner"]),
                    "grants": json.loads(row["grants"]),
                    "sessions": row["devices"],
                }
                for row in db.execute(
                    """SELECT p.id, p.name, p.owner, p.grants, COUNT(s.id) AS devices
                        FROM people p LEFT JOIN sessions s ON s.person=p.id AND s.expires>?
                        GROUP BY p.id ORDER BY p.name""",
                    (time.time(),),
                )
            ]

    def invite(self, name, owner, grants, *, replace_id=None):
        with self.lock, self._database() as db:
            self._prune()
            if len(self.invites) >= 64:
                raise ValueError("Too many pending invitations")
            if (
                replace_id
                and not db.execute("SELECT 1 FROM people WHERE id=?", (replace_id,)).fetchone()
            ):
                raise ValueError("Unknown account")
            identity = Identity(replace_id or secrets.token_hex(24), name, owner, grants)
            self._cancel(identity.user_id)
            code = secrets.token_urlsafe(24)
            self.invites[digest(code)] = (time.monotonic() + 600, identity, bool(replace_id))
            return code

    def _cancel(self, user_id):
        for pending in (self.invites, self.challenges):
            for key, (_, identity, *_) in list(pending.items()):
                if identity and identity.user_id == user_id:
                    del pending[key]

    def revoke(self, user_id, *, remove=False):
        with self.lock, self._database() as db:
            self._cancel(user_id)
            db.execute("DELETE FROM sessions WHERE person=?", (user_id,))
            if remove:
                db.execute("DELETE FROM people WHERE id=?", (user_id,))

    def begin(self, code, remember):
        with self.lock:
            self._prune()
            if len(self.challenges) >= 256:
                raise ValueError("Too many pending requests")
            identity = None
            replace = False
            if code is not None:
                _, identity, replace = self.invites.pop(digest(code))
                options, state = self.server.register_begin(
                    PublicKeyCredentialUserEntity(
                        id=bytes.fromhex(identity.user_id),
                        name=identity.name,
                        display_name=identity.name,
                    ),
                    resident_key_requirement=ResidentKeyRequirement.REQUIRED,
                    user_verification=_VERIFY,
                )
            else:
                options, state = self.server.authenticate_begin(user_verification=_VERIFY)
            return self._challenge(options, state, identity, replace, remember)

    def _challenge(self, options, state, identity, replace, remember, candidate=None):
        nonce = secrets.token_urlsafe(32)
        self.challenges[digest(nonce)] = (
            time.monotonic() + CHALLENGE_SECONDS,
            identity,
            state,
            replace,
            remember,
            candidate,
        )
        return {
            "create": identity is not None and candidate is None,
            "options": dict(options)["publicKey"],
        }, nonce

    def finish(self, nonce, data):
        """Always require a signed assertion before granting access or replacing a key."""
        with self.lock:
            self._prune()
            _, identity, state, replace, remember, candidate = self.challenges.pop(digest(nonce))
            if identity and not candidate:
                response = RegistrationResponse.from_dict(data)
                candidate = self.server.register_complete(state, response).credential_data
                if candidate.credential_id != response.raw_id:
                    raise ValueError("Credential mismatch")
                options, state = self.server.authenticate_begin(
                    [candidate], user_verification=_VERIFY
                )
                return self._challenge(options, state, identity, replace, remember, candidate)
            response = AuthenticationResponse.from_dict(data)
            handle = response.response.user_handle
            with self._database() as db:
                if identity:
                    if handle is not None and handle != bytes.fromhex(identity.user_id):
                        raise ValueError("Account mismatch")
                    credential = candidate
                    for row in db.execute("SELECT credential FROM people"):
                        if (
                            AttestedCredentialData(row["credential"]).credential_id
                            == response.raw_id
                        ):
                            raise ValueError("Already enrolled")
                else:
                    row = db.execute("SELECT * FROM people WHERE id=?", (handle.hex(),)).fetchone()
                    if not row:
                        raise ValueError("Unknown passkey")
                    credential = AttestedCredentialData(row["credential"])
                self.server.authenticate_complete(state, [credential], response)
                count = response.response.authenticator_data.counter
                if identity:
                    user_id = identity.user_id
                    if replace:
                        if not db.execute("DELETE FROM people WHERE id=?", (user_id,)).rowcount:
                            raise ValueError("Unknown account")
                    db.execute(
                        "INSERT INTO people VALUES(?,?,?,?,?,?)",
                        (
                            user_id,
                            identity.name,
                            identity.owner,
                            json.dumps(identity.grants),
                            bytes(candidate),
                            count,
                        ),
                    )
                else:
                    user_id = row["id"]
                    if (count or row["counter"]) and count <= row["counter"]:
                        raise ValueError("Stale assertion")
                    db.execute("UPDATE people SET counter=? WHERE id=?", (count, user_id))
                now = int(time.time())
                token = secrets.token_urlsafe(32)
                lifetime = TRUST_SECONDS if remember else 12 * 3600
                db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
                db.execute(
                    "INSERT INTO sessions VALUES(?,?,?,?,?)",
                    (
                        secrets.token_hex(16),
                        digest(token),
                        user_id,
                        now,
                        now + lifetime,
                    ),
                )
                return {"signedIn": True, "remember": remember}, token

    def resolve(self, token):
        if not token or len(token) != 43 or not self.path.exists():
            return None
        with self.lock, self._database() as db:
            row = db.execute(
                """SELECT p.id, p.name, p.owner, p.grants, s.id AS session_id
                FROM people p JOIN sessions s ON s.person=p.id WHERE s.token_hash=? AND s.expires>?""",
                (digest(token), time.time()),
            ).fetchone()
            if row:
                return Identity(
                    row["id"],
                    row["name"],
                    bool(row["owner"]),
                    json.loads(row["grants"]),
                    row["session_id"],
                )

    def sessions(self, identity):
        with self.lock, self._database() as db:
            return [
                {
                    "id": row["id"],
                    "current": row["id"] == identity.session_id,
                    "created": row["created"],
                    "expires": row["expires"],
                }
                for row in db.execute(
                    "SELECT * FROM sessions WHERE person=? AND expires>? ORDER BY created DESC",
                    (identity.user_id, time.time()),
                )
            ]

    def sign_out(self, identity, session_id):
        with self.lock, self._database() as db:
            db.execute(
                "DELETE FROM sessions WHERE person=? AND id=?", (identity.user_id, session_id)
            )
