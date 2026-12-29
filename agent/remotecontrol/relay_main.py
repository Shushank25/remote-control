"""Standalone entry point for the relay rendezvous server.

Unlike ``python -m remotecontrol relay``, this imports only the relay
(and, through it, ``protocol``/``crypto``), so it runs with just the
Python standard library and ``cryptography`` -- no ``av``/``numpy``.
That is what the Docker image uses.
"""

from __future__ import annotations

import argparse
import time

from .relay import RelayServer


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="relay_main", description="RemoteControl relay")
    parser.add_argument("--bind", default="0.0.0.0", help="address to listen on (default 0.0.0.0)")
    parser.add_argument("--port", type=int, default=47801, help="UDP port (default 47801)")
    args = parser.parse_args(argv)

    server = RelayServer(bind=args.bind, port=args.port)
    server.start()
    print(f"relay listening on {args.bind}:{args.port} (UDP)", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
