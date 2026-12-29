"""Shared pytest setup."""
from __future__ import annotations

import pytest

from remotecontrol import crypto


@pytest.fixture(autouse=True)
def fast_pbkdf2_for_tests(request, monkeypatch):
    """Use fewer PBKDF2 rounds in tests.

    The real 600,000 rounds are on purpose: they make a key take about 2 s on
    a slow laptop, and every host and client setup derives one. Most tests do
    not test the KDF, so they use 1,000 rounds to keep the suite quick.
    test_security still checks the real PBKDF2_ROUNDS constant. A test marked
    real_kdf keeps the real rounds, for example when a host runs in a child
    process that does not see this patch.
    """
    if request.node.get_closest_marker("real_kdf"):
        return
    monkeypatch.setattr(crypto, "PBKDF2_ROUNDS", 1_000)
