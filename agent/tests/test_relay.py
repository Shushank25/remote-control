"""Relay server tests: room rendezvous, auth binding and forwarding."""
from __future__ import annotations

import json
import socket
import time

from remotecontrol.crypto import derive_master_key, derive_relay_key, relay_room_auth
from remotecontrol.relay import (
    RELAY_RATE_LIMIT,
    RELAY_RATE_WINDOW_S,
    RelayClient,
    RelayServer,
)

from .helpers import wait_until

ROOM = "ROOM42"
KEY = derive_relay_key(derive_master_key("relay-test-code", b"host-id-1234"))
OTHER_KEY = derive_relay_key(derive_master_key("other-code", b"host-id-1234"))


def _udp_socket():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.settimeout(1.0)
    return s


def _no_datagram(sock, timeout_s=0.25):
    old = sock.gettimeout()
    sock.settimeout(timeout_s)
    try:
        try:
            sock.recvfrom(65535)
            return False
        except socket.timeout:
            return True
    finally:
        sock.settimeout(old)


def _recv_reply(sock, timeout_s=0.5):
    old = sock.gettimeout()
    sock.settimeout(timeout_s)
    try:
        try:
            data, _ = sock.recvfrom(65535)
            return json.loads(data)
        except socket.timeout:
            return None
    finally:
        sock.settimeout(old)


def test_register_join_exchange_addresses_and_forward():
    relay = RelayServer(bind="127.0.0.1", port=0)
    relay.start()
    addr = ("127.0.0.1", relay.address[1])
    host = RelayClient(addr, bind="127.0.0.1", relay_key=KEY)
    client = RelayClient(addr, bind="127.0.0.1", relay_key=KEY)
    try:
        host.register(ROOM)
        time.sleep(0.1)
        client.join(ROOM)
        client_peer = client.wait_peer(2.0)
        host_peer = host.wait_peer(2.0)
        assert client_peer == host.sock.getsockname()
        assert host_peer == client.sock.getsockname()

        # Forwarding: raw datagrams sent to the relay reach the paired peer.
        host.sock.sendto(b"video-frame-bytes", addr)
        data, src = client.sock.recvfrom(65535)
        assert data == b"video-frame-bytes" and src == addr

        client.sock.sendto(b"input-event", addr)
        data, src = host.sock.recvfrom(65535)
        assert data == b"input-event" and src == addr
        assert relay.forwarded >= 2
    finally:
        host.close()
        client.close()
        relay.stop()


def test_join_unknown_room_reports_error():
    relay = RelayServer(bind="127.0.0.1", port=0)
    relay.start()
    addr = ("127.0.0.1", relay.address[1])
    s = _udp_socket()
    try:
        msg = {"t": "join", "room": "MISSING", "auth": relay_room_auth(KEY, "MISSING")}
        s.sendto(json.dumps(msg).encode(), addr)
        data, _ = s.recvfrom(65535)
        assert b'"error"' in data
        assert relay.forwarded == 0
    finally:
        s.close()
        relay.stop()


def test_unauthenticated_control_messages_are_rejected():
    relay = RelayServer(bind="127.0.0.1", port=0)
    relay.start()
    addr = ("127.0.0.1", relay.address[1])
    s = _udp_socket()
    try:
        s.sendto(b'{"t":"reg","room":"OPEN"}', addr)
        time.sleep(0.1)
        assert "OPEN" not in relay.rooms

        s.sendto(b'{"t":"join","room":"OPEN"}', addr)
        data, _ = s.recvfrom(65535)
        assert b'"error"' in data
        assert relay.forwarded == 0
    finally:
        s.close()
        relay.stop()


def test_stranger_cannot_join_room_without_the_key():
    relay = RelayServer(bind="127.0.0.1", port=0)
    relay.start()
    addr = ("127.0.0.1", relay.address[1])
    host = RelayClient(addr, bind="127.0.0.1", relay_key=KEY)
    stranger = _udp_socket()
    client = RelayClient(addr, bind="127.0.0.1", relay_key=KEY)
    try:
        host.register(ROOM)
        time.sleep(0.1)

        # The stranger knows the room name but not the pairing key.
        msg = {"t": "join", "room": ROOM, "auth": relay_room_auth(OTHER_KEY, ROOM)}
        stranger.sendto(json.dumps(msg).encode(), addr)
        data, _ = stranger.recvfrom(65535)
        reply = json.loads(data)
        assert reply["t"] == "error"
        assert _no_datagram(host.sock)  # host was not told about a client
        assert relay.forwarded == 0

        # The real client with the pairing key can still join.
        client.join(ROOM)
        assert client.wait_peer(2.0) == host.sock.getsockname()
        assert host.wait_peer(2.0) == client.sock.getsockname()
    finally:
        host.close()
        client.close()
        stranger.close()
        relay.stop()


def test_stranger_cannot_claim_a_room():
    relay = RelayServer(bind="127.0.0.1", port=0)
    relay.start()
    addr = ("127.0.0.1", relay.address[1])
    host = RelayClient(addr, bind="127.0.0.1", relay_key=KEY)
    stranger = _udp_socket()
    client = RelayClient(addr, bind="127.0.0.1", relay_key=KEY)
    try:
        host.register(ROOM)
        time.sleep(0.1)
        host_addr = relay.rooms[ROOM].host_addr

        # A stranger sends reg for the same room with a bad proof.
        bad = {"t": "reg", "room": ROOM, "auth": relay_room_auth(OTHER_KEY, ROOM)}
        stranger.sendto(json.dumps(bad).encode(), addr)
        time.sleep(0.1)
        assert relay.rooms[ROOM].host_addr == host_addr
        assert relay.rooms[ROOM].host_addr != stranger.getsockname()

        # The real client still gets the real host address.
        client.join(ROOM)
        assert client.wait_peer(2.0) == host.sock.getsockname()

        # The stranger cannot inject data through the relay either.
        stranger.sendto(b"injected", addr)
        assert _no_datagram(client.sock)
        assert relay.forwarded == 0
    finally:
        host.close()
        client.close()
        stranger.close()
        relay.stop()


def test_stranger_cannot_inject_datagrams_between_paired_peers():
    relay = RelayServer(bind="127.0.0.1", port=0)
    relay.start()
    addr = ("127.0.0.1", relay.address[1])
    host = RelayClient(addr, bind="127.0.0.1", relay_key=KEY)
    client = RelayClient(addr, bind="127.0.0.1", relay_key=KEY)
    stranger = _udp_socket()
    try:
        host.register(ROOM)
        time.sleep(0.1)
        client.join(ROOM)
        client.wait_peer(2.0)
        host.wait_peer(2.0)

        stranger.sendto(b"fake-video-frame", addr)
        stranger.sendto(b'{"t":"join","room":"ROOM42","auth":"bad"}', addr)
        time.sleep(0.2)
        assert relay.forwarded == 0
        assert _no_datagram(host.sock)
        assert _no_datagram(client.sock)
    finally:
        host.close()
        client.close()
        stranger.close()
        relay.stop()


def test_client_ignores_forged_peer_reply_without_valid_auth():
    # A fake relay socket that sends peer notices to one RelayClient.
    fake_relay = _udp_socket()
    client = RelayClient(fake_relay.getsockname(), bind="127.0.0.1", relay_key=KEY)
    forged_host = ("127.0.0.1", 5555)
    try:
        client.join(ROOM)
        fake_relay.recvfrom(65535)  # the join request
        forged = {"t": "peer", "host": list(forged_host)}
        fake_relay.sendto(json.dumps(forged).encode(), client.sock.getsockname())
        assert client.wait_peer(0.4) is None

        ws = {"t": "peer", "host": list(forged_host), "auth": "wrong"}
        fake_relay.sendto(json.dumps(ws).encode(), client.sock.getsockname())
        assert client.wait_peer(0.4) is None

        good = {
            "t": "peer",
            "host": list(forged_host),
            "auth": relay_room_auth(KEY, ROOM),
        }
        fake_relay.sendto(json.dumps(good).encode(), client.sock.getsockname())
        assert client.wait_peer(1.0) == forged_host
    finally:
        client.close()
        fake_relay.close()


class _Clock:
    def __init__(self, start=100.0):
        self.now = start

    def __call__(self):
        return self.now


def test_room_expires_after_the_ttl_without_keepalive():
    # #130: a room with no reg or join for RELAY_ROOM_TTL_S is dropped.
    clock = _Clock()
    relay = RelayServer(bind="127.0.0.1", port=0, monotonic=clock)
    relay.start()
    addr = ("127.0.0.1", relay.address[1])
    host = RelayClient(addr, bind="127.0.0.1", relay_key=KEY)
    s = _udp_socket()
    try:
        host.register(ROOM)
        assert wait_until(lambda: ROOM in relay.rooms, 2.0)

        # Keep-alive inside the TTL keeps the room.
        clock.now += 20.0
        host.register(ROOM)
        time.sleep(0.1)
        relay._expire_rooms()
        assert ROOM in relay.rooms

        # No reg or join for the TTL: the room goes away.
        clock.now += 30.0
        relay._expire_rooms()
        assert ROOM not in relay.rooms

        # A join for the expired room gets the same error as a missing room.
        msg = {"t": "join", "room": ROOM, "auth": relay_room_auth(KEY, ROOM)}
        s.sendto(json.dumps(msg).encode(), addr)
        reply = _recv_reply(s)
        assert reply is not None and reply["t"] == "error"
        assert relay.forwarded == 0
    finally:
        host.close()
        s.close()
        relay.stop()


def test_room_kept_alive_by_joins_does_not_expire():
    clock = _Clock()
    relay = RelayServer(bind="127.0.0.1", port=0, monotonic=clock)
    relay.start()
    addr = ("127.0.0.1", relay.address[1])
    host = RelayClient(addr, bind="127.0.0.1", relay_key=KEY)
    client = RelayClient(addr, bind="127.0.0.1", relay_key=KEY)
    try:
        host.register(ROOM)
        assert wait_until(lambda: ROOM in relay.rooms, 2.0)
        clock.now += 20.0
        client.join(ROOM)
        assert client.wait_peer(2.0) == host.sock.getsockname()
        clock.now += 20.0
        relay._expire_rooms()
        assert ROOM in relay.rooms  # the join refreshed last_seen
    finally:
        host.close()
        client.close()
        relay.stop()


def test_rate_limit_drops_reg_and_join_over_the_limit():
    # #130: too many reg/join messages from one address are dropped silently.
    clock = _Clock()
    relay = RelayServer(bind="127.0.0.1", port=0, monotonic=clock)
    relay.start()
    addr = ("127.0.0.1", relay.address[1])
    s = _udp_socket()
    try:
        join = {"t": "join", "room": "MISSING", "auth": "x"}
        data = json.dumps(join).encode()
        for _ in range(RELAY_RATE_LIMIT):
            s.sendto(data, addr)
            reply = _recv_reply(s)
            assert reply is not None and reply["t"] == "error"

        # Over the limit: no reply at all.
        s.sendto(data, addr)
        assert _no_datagram(s, 0.3)

        # A reg from the same address is also dropped.
        reg = {"t": "reg", "room": ROOM, "auth": relay_room_auth(KEY, ROOM)}
        s.sendto(json.dumps(reg).encode(), addr)
        time.sleep(0.1)
        assert ROOM not in relay.rooms

        # After the window passes the address is allowed again.
        clock.now += RELAY_RATE_WINDOW_S + 1.0
        s.sendto(json.dumps(reg).encode(), addr)
        assert wait_until(lambda: ROOM in relay.rooms, 2.0)
    finally:
        s.close()
        relay.stop()
