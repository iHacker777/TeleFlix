from __future__ import annotations

import pytest

from app.services.streamer import (
    RangeNotSatisfiableError,
    choose_request_size,
    parse_range_header,
)


def test_parse_range_absent_returns_full_file() -> None:
    r = parse_range_header(None, 1000)
    assert r.is_partial is False
    assert r.start == 0
    assert r.end == 999
    assert r.content_length == 1000


def test_parse_range_explicit_and_open_ended() -> None:
    r1 = parse_range_header("bytes=100-499", 1000)
    assert r1.is_partial is True
    assert (r1.start, r1.end, r1.content_length) == (100, 499, 400)
    assert r1.content_range_header == "bytes 100-499/1000"

    r2 = parse_range_header("bytes=500-", 1000)
    assert (r2.start, r2.end, r2.content_length) == (500, 999, 500)

    r3 = parse_range_header("bytes=800-5000", 1000)
    assert (r3.start, r3.end, r3.content_length) == (800, 999, 200)


def test_parse_range_suffix() -> None:
    r = parse_range_header("bytes=-250", 1000)
    assert r.is_partial is True
    assert (r.start, r.end, r.content_length) == (750, 999, 250)

    r_clamped = parse_range_header("bytes=-5000", 1000)
    assert (r_clamped.start, r_clamped.end, r_clamped.content_length) == (0, 999, 1000)


@pytest.mark.parametrize(
    "header,size",
    [
        ("bytes=1000-1200", 1000),
        ("bytes=500-200", 1000),
        ("bytes=-0", 1000),
        ("bytes=-", 1000),
        ("bytes=0-10", 0),
    ],
)
def test_parse_range_invalid_raises_416(header: str, size: int) -> None:
    with pytest.raises(RangeNotSatisfiableError):
        parse_range_header(header, size)


def test_choose_request_size_aligned() -> None:
    assert choose_request_size(2) == 16 * 1024
    assert choose_request_size(32 * 1024) == 64 * 1024
    assert choose_request_size(128 * 1024) == 256 * 1024
    assert choose_request_size(10 * 1024 * 1024) == 512 * 1024
    for n in (1, 1024, 50000, 5000000):
        assert choose_request_size(n) % 4096 == 0
