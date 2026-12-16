"""Owner-issued invitations, verified WebAuthn ceremonies and revocable browser sessions."""

import hashlib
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

from whab.household_setup import Setups

TRUST_SECONDS = 30 * 24 * 3600
CHALLENGE_SECONDS = 120
_VERIFY = UserVerificationRequirement.REQUIRED


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@dataclass(frozen=True)
class Identity:
    user_id: str
    name: str
    budget_id: str
    role: str
    session_id: str = ""
    expires: int = 0
    label: str = ""

    @property
    def owner(self):
        return self.budget_id != "demo" and self.role == "owner"

    def permission(self, budget):
        if budget != self.budget_id:
            return None
        if budget == "demo":
            return "view"
        if self.owner:
            return "edit"
        return self.role if self.role in ("edit", "view") else None


class Accounts:
    """One household owner process. Pending invitations and challenges never survive restart."""

    def __init__(self, settings, policy):
        origin = "https://" + policy.authority
        # Legacy keys had no unambiguous single target. Never import or authorize
        # those credentials or sessions, even when their former grant list was short.
        namespace = digest(f"single-budget-v1|{settings.plaid_env}|{origin}|{policy.budget_id}")
        self.path = settings.home / "access" / f"{namespace}.sqlite3"
        self.startup_name = policy.display_name
        self.server = Fido2Server(
            PublicKeyCredentialRpEntity(id=policy.hostname, name="WHAB"),
            verify_origin=lambda actual: actual == origin,
            verify_top_origin=reject_cross_origin,
            timeout=CHALLENGE_SECONDS * 1000,
        )
        self.lock = RLock()
        self.setups = Setups(self.lock)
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
                id TEXT PRIMARY KEY, name TEXT NOT NULL, budget TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('view', 'edit', 'owner')),
                credential BLOB NOT NULL UNIQUE, counter INTEGER NOT NULL,
                CHECK(budget != 'demo' OR role = 'view'))""")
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
                    "budgetId": row["budget"],
                    "role": row["role"],
                    "sessions": row["devices"],
                }
                for row in db.execute(
                    """SELECT p.id, p.name, p.budget, p.role, COUNT(s.id) AS devices
                        FROM people p LEFT JOIN sessions s ON s.person=p.id AND s.expires>?
                        GROUP BY p.id ORDER BY p.name""",
                    (time.time(),),
                )
            ]

    @staticmethod
    def _identity(name, budget_id, role, budget_name, replace_id=None):
        user_id = replace_id or secrets.token_hex(24)
        # Put the budget first so even a truncated picker label is useful.
        budget = budget_name.encode()[:26].decode(errors="ignore")
        person = name.encode()[:16].decode(errors="ignore")
        label = f"{budget} · {person} · {role} {user_id[:6]}"
        return Identity(user_id, name, budget_id, role, label=label)

    def invite(self, name, budget_id, role, budget_name, *, replace_id=None):
        if not budget_id or role not in ("owner", "view", "edit") or (budget_id == "demo" and role != "view"):
            raise ValueError("Invalid budget permission")
        with self.lock, self._database() as db:
            self._prune()
            if len(self.invites) >= 64:
                raise ValueError("Too many pending invitations")
            if replace_id and not db.execute(
                "SELECT 1 FROM people WHERE id=? AND budget=? AND name=? AND role=?",
                (replace_id, budget_id, name, role),
            ).fetchone():
                raise ValueError("Recovery must match the existing budget key")
            identity = self._identity(name, budget_id, role, budget_name, replace_id)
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

    def confirm_setup(self, ref, secret, expected, remember):
        """Redeem once in the original browser. Never replace a credential."""
        with self.lock:
            self._room_for_challenge()
            grant = self.setups.redeem(ref, secret, expected)
            identity = self._identity(grant.name, grant.budget_id, grant.role, grant.budget)
            return self._register(identity, False, remember, ref=ref)

    def _room_for_challenge(self):
        self._prune()
        if len(self.challenges) >= 256:
            raise ValueError("Too many pending requests")

    def begin(self, code, remember):
        with self.lock:
            self._room_for_challenge()
            if code is not None:
                _, identity, replace = self.invites.pop(digest(code))
                return self._register(identity, replace, remember)
            options, state = self.server.authenticate_begin(user_verification=_VERIFY)
            return self._challenge(options, state, None, False, remember)

    def _register(self, identity, replace, remember, ref=None):
        options, state = self.server.register_begin(
            PublicKeyCredentialUserEntity(
                id=bytes.fromhex(identity.user_id),
                name=identity.label,
                display_name=identity.label,
            ),
            resident_key_requirement=ResidentKeyRequirement.REQUIRED,
            user_verification=_VERIFY,
        )
        return self._challenge(options, state, identity, replace, remember, ref=ref)

    def _challenge(self, options, state, identity, replace, remember, candidate=None, ref=None):
        nonce = secrets.token_urlsafe(32)
        self.challenges[digest(nonce)] = (
            time.monotonic() + CHALLENGE_SECONDS,
            identity,
            state,
            replace,
            remember,
            candidate,
            ref,
        )
        return {
            "create": identity is not None and candidate is None,
            "options": dict(options)["publicKey"],
        }, nonce

    def finish(self, nonce, data, *, previous=None, setup_secret=None):
        """Always require a signed assertion before granting access or replacing a key."""
        with self.lock:
            self._prune()
            _, identity, state, replace, remember, candidate, ref = self.challenges.pop(digest(nonce))
            if ref:
                if previous:
                    raise ValueError("Sign out before setup")
                self.setups.verify(ref, setup_secret)
            if identity and not candidate:
                response = RegistrationResponse.from_dict(data)
                candidate = self.server.register_complete(state, response).credential_data
                if candidate.credential_id != response.raw_id:
                    raise ValueError("Credential mismatch")
                options, state = self.server.authenticate_begin(
                    [candidate], user_verification=_VERIFY
                )
                return self._challenge(options, state, identity, replace, remember, candidate, ref)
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
                            identity.budget_id,
                            identity.role,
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
                if previous:
                    db.execute("DELETE FROM sessions WHERE id=?", (previous.session_id,))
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
                self.setups.discard(setup_secret)
                return {"signedIn": True, "remember": remember}, token

    def resolve(self, token):
        if not token or len(token) != 43 or not self.path.exists():
            return None
        with self.lock, self._database() as db:
            row = db.execute(
                """SELECT p.id, p.name, p.budget, p.role, s.id AS session_id, s.expires
                FROM people p JOIN sessions s ON s.person=p.id WHERE s.token_hash=? AND s.expires>?""",
                (digest(token), time.time()),
            ).fetchone()
            if row:
                return Identity(
                    row["id"],
                    row["name"],
                    row["budget"],
                    row["role"],
                    row["session_id"],
                    row["expires"],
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
