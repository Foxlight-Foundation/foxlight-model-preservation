"""File identities that the stores' JSON state files can keep exactly."""

from __future__ import annotations

import hashlib

_JSON_SAFE = 2**53


def fold(value: int) -> int:
    """Return ``value`` unchanged, or a stable 53-bit stand-in when it is larger.

    Windows file IDs and macOS network-share inodes can exceed what JSON keeps
    exactly. Two different values share a stand-in with odds of about 2**-53.
    """
    # A device number can be negative on macOS, where it has 32 bits.
    if value < _JSON_SAFE:
        return value
    # Windows installations have stored these values: the encoding must not change.
    digest = hashlib.blake2b(value.to_bytes(16, "big"), digest_size=8)
    return int.from_bytes(digest.digest(), "big") >> 11
