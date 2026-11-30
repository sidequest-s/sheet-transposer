"""The network kill-switch: after install() no Python code in the process can open a connection."""

import socket
import sys

import pytest

from sheet_transposer import netguard


@pytest.fixture
def guarded(monkeypatch):
    """Install the guard for one test and put the original socket functions back afterwards."""
    for owner, name in (
        (socket.socket, "connect"),
        (socket.socket, "connect_ex"),
        (socket.socket, "sendto"),
        (socket, "create_connection"),
        (socket, "getaddrinfo"),
        (socket, "gethostbyname"),
        (socket, "gethostbyname_ex"),
        (socket, "gethostbyaddr"),
    ):
        monkeypatch.setattr(owner, name, getattr(owner, name))  # remembered, restored at the end
    netguard.install()


def test_connecting_to_a_host_is_refused(guarded):
    with pytest.raises(netguard.NetworkBlocked):
        socket.create_connection(("example.com", 80), timeout=1)


def test_connections_to_other_computers_are_refused_by_address(guarded):
    for address in ("8.8.8.8", "192.0.2.1", "10.0.0.5", "2001:4860:4860::8888"):
        family = socket.AF_INET6 if ":" in address else socket.AF_INET
        with socket.socket(family, socket.SOCK_STREAM) as sock:
            with pytest.raises(netguard.NetworkBlocked):
                sock.connect((address, 443))
            with pytest.raises(netguard.NetworkBlocked):
                sock.connect_ex((address, 443))


def test_the_own_computer_is_not_blocked_since_nothing_leaves_it(guarded):
    """Python itself uses loopback connections (socketpair on Windows); a closed port is a normal error."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        with pytest.raises(OSError) as error:
            sock.connect(("127.0.0.1", 9))  # nothing listens there
        assert not isinstance(error.value, netguard.NetworkBlocked)


def test_ipv6_and_udp_to_other_computers_are_refused(guarded):
    with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as sock:
        with pytest.raises(netguard.NetworkBlocked):
            sock.sendto(b"x", ("2001:4860:4860::8888", 9))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        with pytest.raises(netguard.NetworkBlocked):
            sock.sendto(b"x", ("8.8.8.8", 9))


def test_name_lookups_are_refused(guarded):
    for lookup in (
        lambda: socket.getaddrinfo("example.com", 80),
        lambda: socket.gethostbyname("example.com"),
        lambda: socket.gethostbyname_ex("example.com"),
        lambda: socket.gethostbyaddr("93.184.216.34"),
    ):
        with pytest.raises(netguard.NetworkBlocked):
            lookup()


def test_a_blocked_connection_is_an_oserror(guarded):
    """Libraries such as requests catch OSError and report a normal connection failure."""
    assert issubclass(netguard.NetworkBlocked, OSError)
    requests = pytest.importorskip("requests")
    with pytest.raises(requests.exceptions.ConnectionError):
        requests.get("https://example.com", timeout=2)


def test_local_pipes_between_threads_and_processes_still_work(guarded):
    first, second = socket.socketpair()
    with first, second:
        first.sendall(b"ok")
        assert second.recv(2) == b"ok"


def test_the_program_entry_installs_the_guard(monkeypatch):
    from sheet_transposer import __main__ as entry

    calls = []
    monkeypatch.setattr(netguard, "install", lambda: calls.append("guard"))
    monkeypatch.setattr("sheet_transposer.cli.main", lambda argv: calls.append("cli") or 0)
    monkeypatch.setattr(sys, "argv", ["sheet-transposer", "some.png"])
    assert entry.main() == 0
    assert calls == ["guard", "cli"]  # the guard is in place before anything else runs
