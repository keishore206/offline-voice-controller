"""Hard offline guarantee for this process.

When enabled, every outgoing socket connection that is not to the local machine
is refused. Ollama on 127.0.0.1 keeps working; anything else (telemetry, model
hubs, cloud APIs) fails loudly instead of silently sending data away.
"""
from __future__ import annotations

import ipaddress
import os
import socket


class OfflineViolation(ConnectionRefusedError):
    pass


_LOCAL_NAMES = {"localhost", "localhost.localdomain", "ip6-localhost"}
_installed = False


def is_local_host(host: str) -> bool:
    if not host:
        return False
    host = host.strip("[]").lower()
    if host in _LOCAL_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False  # a DNS name other than localhost -> treat as external


def enforce_offline() -> None:
    global _installed
    if _installed:
        return
    # Libraries that would otherwise try to phone home for models / telemetry.
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def _check(sock: socket.socket, address) -> None:
        if sock.family in (socket.AF_INET, socket.AF_INET6) and isinstance(address, tuple):
            host = str(address[0])
            if not is_local_host(host):
                raise OfflineViolation(
                    f"Blocked outgoing connection to {host}: this assistant runs fully offline "
                    "(set privacy.block_network = false in config.toml to allow)."
                )

    def guarded_connect(self, address):
        _check(self, address)
        return original_connect(self, address)

    def guarded_connect_ex(self, address):
        _check(self, address)
        return original_connect_ex(self, address)

    socket.socket.connect = guarded_connect  # type: ignore[method-assign]
    socket.socket.connect_ex = guarded_connect_ex  # type: ignore[method-assign]
    _installed = True
