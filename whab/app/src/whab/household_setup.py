"""Short-lived approval for one browser. All operations share the Accounts lock."""

import hashlib
import secrets
import time
from dataclasses import dataclass

SETUP_SECONDS = 10 * 60
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _binding(secret):
    if not secret or len(secret) != 43:
        raise ValueError
    return hashlib.sha256(secret.encode()).digest()


@dataclass(frozen=True)
class Approval:
    name: str
    budget_id: str
    budget: str
    role: str

    def preview(self):
        return {"name": self.name, "budget": self.budget, "role": self.role}


@dataclass
class _Request:
    expires: float
    binding: bytes
    approval: Approval | None = None
    attempts: int = 0
    reviewed: bool = False
    redeemed: bool = False


class Setups:
    """Public references route approvals. A reference never authenticates a browser."""

    def __init__(self, lock):
        self.lock = lock
        self.pending = {}
        self.recent = []

    def _prune(self):
        now = time.monotonic()
        for ref, request in list(self.pending.items()):
            if request.expires <= now:
                del self.pending[ref]
        self.recent = [t for t in self.recent if t > now - 60]
        return now

    def request(self, previous):
        with self.lock:
            now = self._prune()
            if len(self.recent) >= 32:
                raise ValueError
            if previous and len(previous) == 43:
                self.discard(previous)
            if len(self.pending) >= 64:
                raise ValueError
            ref = "-".join("".join(secrets.choice(_ALPHABET) for _ in range(4)) for _ in range(3))
            if ref in self.pending:
                raise ValueError
            secret = secrets.token_urlsafe(32)
            self.pending[ref] = _Request(now + SETUP_SECONDS, _binding(secret))
            self.recent.append(now)
            return ref, secret

    def discard(self, secret):
        with self.lock:
            if secret and len(secret) == 43:
                binding = _binding(secret)
                for ref, request in list(self.pending.items()):
                    if secrets.compare_digest(request.binding, binding):
                        del self.pending[ref]

    def approve(self, ref, approval):
        with self.lock:
            self._prune()
            request = self.pending[ref]
            if request.approval or (approval.budget_id == "demo" and approval.role != "view"):
                raise ValueError
            request.approval = approval

    def _bound(self, ref, secret):
        self._prune()
        request = self.pending[ref]
        if not secrets.compare_digest(request.binding, _binding(secret)):
            raise ValueError
        return request

    def _attempt(self, ref, secret):
        request = self._bound(ref, secret)
        if request.redeemed:
            raise ValueError
        request.attempts += 1
        if request.attempts > 24:
            del self.pending[ref]
            raise ValueError
        return request

    def review(self, ref, secret):
        with self.lock:
            request = self._attempt(ref, secret)
            if request.approval:
                request.reviewed = True
                return request.approval.preview()

    def redeem(self, ref, secret, expected):
        with self.lock:
            request = self._attempt(ref, secret)
            if not request.reviewed or request.approval.preview() != expected:
                raise ValueError
            request.redeemed = True
            return request.approval

    def verify(self, ref, secret):
        with self.lock:
            if not self._bound(ref, secret).redeemed:
                raise ValueError

    def cancel(self, ref, secret):
        with self.lock:
            self._bound(ref, secret)
            del self.pending[ref]
