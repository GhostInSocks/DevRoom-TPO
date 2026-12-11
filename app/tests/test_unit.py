"""White-box unit tests: no database or Redis needed."""
import struct
from pathlib import Path

import pytest

from devroom.images import sniff, write_png
from devroom.security import hash_password, needs_rehash, safe_next, verify_password

FIX = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize("name, expected", [
    ("tiny.jpg", ("jpg", 36, 22)),
    ("tiny.webp", ("webp", 40, 18)),
    ("tiny_lossless.webp", ("webp", 40, 18)),
    ("tiny.gif", ("gif", 28, 30)),
])
def test_sniff_real_files(name, expected):
    # sizes cross-checked with ffprobe
    assert sniff((FIX / name).read_bytes()) == expected


def test_sniff_png_roundtrip():
    data = write_png(5, 7, [b"\x00\x10\x20" * 5] * 7)
    assert sniff(data) == ("png", 5, 7)


def test_sniff_webp_extended_header():
    data = b"RIFF" + struct.pack("<I", 30) + b"WEBP" + b"VP8X" + b"\x0a\x00\x00\x00" + b"\x00" * 4 \
        + (99).to_bytes(3, "little") + (49).to_bytes(3, "little")
    assert sniff(data) == ("webp", 100, 50)


@pytest.mark.parametrize("data", [
    b"", b"hello world", b"<?php echo 1; ?>", b"\x89PNG\r\n\x1a\n" + b"\x00" * 3,  # truncated
    b"GIF89a\x00\x00\x00\x00",                                                       # 0x0
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + struct.pack(">II", 50_000, 50_000),     # absurd size
])
def test_sniff_rejects_non_images(data):
    assert sniff(data) is None


@pytest.mark.parametrize("target, expected", [
    ("/boards", "/boards"),
    ("/pin/3?x=1", "/pin/3?x=1"),
    ("//evil.com", "/"),
    ("https://evil.com", "/"),
    ("/\\evil.com", "/"),
    (None, "/"),
    ("", "/"),
])
def test_safe_next(target, expected):
    assert safe_next(target) == expected


def test_argon2id_hash_and_verify():
    h = hash_password("correct-horse-1")
    assert h.startswith("$argon2id$")
    assert h != hash_password("correct-horse-1")  # random salt every time
    assert verify_password(h, "correct-horse-1")
    assert not verify_password(h, "wrong")
    assert not verify_password(None, "devroom-dummy-password")  # unknown user never logs in
    assert not needs_rehash(h)
