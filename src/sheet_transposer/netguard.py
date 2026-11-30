"""Network kill-switch: this program works offline, so Python code in it may not connect anywhere.

`install()` makes every connection attempt to another computer fail, and every name lookup
(DNS) too. It is called first thing when the program starts. It is a second line of defence
behind the design itself (the program contains no download code and the recognition models
are checked before use): even if a library wanted to fetch something, for example homr
downloading missing models, nothing would leave the computer.

Limits, stated plainly: this guards Python's `socket` module, which every Python library in the
program (homr and the web libraries it depends on) uses. Code compiled into libraries such as Qt or onnxruntime does
not go through it; none of them contacts the network in this program. Connections to the own
computer (loopback) stay allowed because they never leave it and Python itself uses them
(for example `socket.socketpair` on Windows).
"""

from __future__ import annotations

import ipaddress
import socket

MESSAGE = "network access is disabled: this program works offline"


class NetworkBlocked(OSError):
    """An attempt to reach another computer was stopped."""


def _is_own_computer(host: object) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "ignore")
    if not isinstance(host, str):
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.split("%", 1)[0]).is_loopback
    except ValueError:
        return False  # a name that needs a lookup, or an address we cannot read: not allowed


def _check_address(address: object) -> None:
    host = address[0] if isinstance(address, tuple) and address else address
    if not _is_own_computer(host):
        raise NetworkBlocked(MESSAGE)


def _internet_family(sock: socket.socket) -> bool:
    return sock.family in (socket.AF_INET, socket.AF_INET6)


def _guard_lookup(function):  # noqa: ANN001, ANN202
    def guarded(host, *args, **kwargs):  # noqa: ANN001, ANN202
        if not _is_own_computer(host):
            raise NetworkBlocked(MESSAGE)
        return function(host, *args, **kwargs)

    return guarded


def install() -> None:
    """Block connections to other computers and DNS lookups for the rest of the process."""
    connect, connect_ex, sendto = socket.socket.connect, socket.socket.connect_ex, socket.socket.sendto

    def guarded_connect(self, address):  # noqa: ANN001, ANN202
        if _internet_family(self):
            _check_address(address)
        return connect(self, address)

    def guarded_connect_ex(self, address):  # noqa: ANN001, ANN202
        if _internet_family(self):
            _check_address(address)
        return connect_ex(self, address)

    def guarded_sendto(self, data, *args):  # noqa: ANN001, ANN202
        if _internet_family(self):
            _check_address(args[-1])
        return sendto(self, data, *args)

    socket.socket.connect = guarded_connect
    socket.socket.connect_ex = guarded_connect_ex
    socket.socket.sendto = guarded_sendto
    socket.getaddrinfo = _guard_lookup(socket.getaddrinfo)
    socket.gethostbyname = _guard_lookup(socket.gethostbyname)
    socket.gethostbyname_ex = _guard_lookup(socket.gethostbyname_ex)
    socket.gethostbyaddr = _guard_lookup(socket.gethostbyaddr)
