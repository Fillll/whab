"""Read-only artwork references issued by one fixed-budget household router."""

from collections import OrderedDict
from functools import lru_cache
from hashlib import blake2s
from secrets import token_bytes
from threading import Lock

from fastapi import HTTPException, Response


class HouseholdLogos:
    """Keep provider arguments server-side. Normal image loads need no ledger query."""

    def __init__(self, service, plugins):
        self.service = service
        self.plugins = plugins
        self._salt = token_bytes(32)
        self._references = OrderedDict()
        self._lock = Lock()

        # A save can land between rendering and scrolling a lazy image into view.
        # Recheck only the relevant month (or accounts) once per changed revision.
        @lru_cache(maxsize=4)
        def current_logos(revision, month):
            if month is None:
                return {plugins.bank_logo(row.get("institution", ""), website=row.get("bankWebsite"))
                        for row in service.accounts("personal")}
            return {(row["source"], row["merchantLogo"])
                    for row in service.transactions("personal", month) if row.get("merchantLogo")}

        self._current_logos = current_logos

    def register(self, revision, kind, provider, key, month):
        # Keep deferred links independent when the same merchant appears in several months.
        identity = f"{kind}/{provider}/{key}/{month or ''}".encode()
        token = blake2s(identity, key=self._salt, digest_size=16).hexdigest()
        with self._lock:
            self._references[token] = revision, kind, provider, key, month
            self._references.move_to_end(token)
            if len(self._references) > 4096:
                self._references.popitem(last=False)
        return token

    def image(self, token: str):
        with self._lock:
            reference = self._references.get(token)
        # A removed association cannot authorize a fetch, even from the logo cache.
        if reference is None:
            raise HTTPException(404, "Artwork unavailable")
        revision, kind, provider, key, month = reference
        current = self.service.revision
        if revision != current and (provider, key) not in self._current_logos(current, month):
            raise HTTPException(404, "Artwork unavailable")
        fetch = self.plugins.logo_image if kind == "bank" else self.plugins.merchant_logo_image
        image = fetch(provider, key)
        if image is None:
            raise HTTPException(404, "Artwork unavailable")
        return Response(image.data, media_type=image.media_type)
