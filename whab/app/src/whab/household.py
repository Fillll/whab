"""One explicitly configured private TLS socket sharing the local owner's lifecycle."""

import asyncio
import ipaddress
import json
import os
import re
import socket
import ssl
import stat
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

import uvicorn
from cryptography import x509

from whab.tls import validate_tls
from whab.web.navigation import PAGES, name_slug

_PRIVATE = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_LABEL = re.compile("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")

_RESERVED = PAGES | {
    "home", "default", "my-budget", "demo", "demo-budget", "personal", "budget-name", "budgets",
    "admin", "api", "local", "remote", "plugin", "plugins", "settings", "static", "ui",
    "banks", "imports", "subscriptions",
}


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError
    return dict(pairs)


@dataclass(frozen=True)
class Household:
    hostname: str
    address: str
    port: int
    budget_id: str
    certificate: str
    private_key: str
    display_name: str | None = None

    def __post_init__(self):
        name = self.display_name
        if name is None:
            return
        if (
            type(name) is not str
            or len(name) > 64
            or not re.fullmatch(r"[A-Za-z0-9]+(?:[ -][A-Za-z0-9]+)*", name)
            or self.alias in _RESERVED
            or re.fullmatch(r"[0-9a-f]{32}", self.alias.replace("-", ""))
        ):
            raise ValueError("Invalid household display name.")

    @property
    def alias(self):
        return name_slug(self.display_name) if self.display_name is not None else None

    @property
    def authority(self):
        return self.hostname if self.port == 443 else f"{self.hostname}:{self.port}"

    @classmethod
    def load(cls, filename):
        try:
            path = Path(filename)
            info = path.lstat()
            if (
                not path.is_absolute()
                or not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
                or info.st_size > 16384
            ):
                raise ValueError
            fields = json.loads(path.read_bytes(), object_pairs_hook=_unique)
            value = cls(**fields)
            if any(type(v) is not str for k, v in fields.items() if k != "port"):
                raise ValueError
            labels = value.hostname.split(".")
            if (
                len(labels) < 2
                or len(value.hostname) > 253
                or labels[-1] == "localhost"
                or not labels[-1].isalpha()
                or not all(_LABEL.fullmatch(lab) for lab in labels)
                or not any(ipaddress.IPv4Address(value.address) in n for n in _PRIVATE)
                or type(value.port) is not int
                or not 1 <= value.port <= 65535
                or (value.budget_id != "default" and str(UUID(value.budget_id)) != value.budget_id)
                or not all(Path(p).is_absolute() for p in (value.certificate, value.private_key))
            ):
                raise ValueError
            validate_tls(value.certificate, value.private_key)
            cert = x509.load_pem_x509_certificates(Path(value.certificate).read_bytes())[0]
            names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            if value.hostname not in names.get_values_for_type(x509.DNSName):
                raise ValueError
            return value
        except OSError, ValueError, TypeError, x509.ExtensionNotFound:
            raise ValueError("Invalid private household configuration or TLS identity.") from None

    def check_name(self, connection, name, context):
        if name != self.hostname:
            return ssl.ALERT_DESCRIPTION_UNRECOGNIZED_NAME
        return None

    def listen(self):
        listener = socket.socket()
        try:
            listener.bind((self.address, self.port))
            return listener
        except BaseException:
            listener.close()
            raise


class _Secondary(uvicorn.Server):
    # Only the existing loopback owner installs process signal handlers.
    def capture_signals(self):
        return nullcontext()


class HouseholdServer(uvicorn.Server):
    """Start after local readiness and drain before shutting down the single lifespan."""

    def __init__(self, primary, policy, app, listener):
        super().__init__(primary)
        from whab.web.household import HouseholdAccess

        self.listener = listener
        config = uvicorn.Config(
            HouseholdAccess(app, policy),
            lifespan="off",
            ws="none",
            access_log=False,
            log_level="warning",
            proxy_headers=False,
            forwarded_allow_ips="",
            ssl_certfile=policy.certificate,
            ssl_keyfile=policy.private_key,
            ssl_version=ssl.PROTOCOL_TLS_SERVER,
            timeout_graceful_shutdown=60,
        )
        config.load()
        config.ssl.minimum_version = ssl.TLSVersion.TLSv1_2
        config.ssl.sni_callback = policy.check_name
        self.secondary = _Secondary(config)

    async def main_loop(self):
        task = asyncio.create_task(self.secondary.serve(sockets=[self.listener]))

        def stop_owner(_):
            self.should_exit = True

        task.add_done_callback(stop_owner)
        try:
            await super().main_loop()
        finally:
            self.secondary.should_exit = True
            await task
