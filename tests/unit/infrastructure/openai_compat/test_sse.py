"""Tests for SseParser, which cuts a byte stream into SSE `data` payloads.

A network read can end anywhere: between two events, inside a line, between
the `\\r` and `\\n` of a line ending, or inside a multi-byte character. The
parser must give the same events however the bytes are cut.

The file is ordered constants, functions, then tests.
"""

import pytest

from crisol.infrastructure.openai_compat._sse import SseParser

SAMPLE = "data: one\n\ndata: héllo ✓\n\n: keep-alive\n\ndata: three\n\n"
SAMPLE_EVENTS = ["one", "héllo ✓", "three"]
LINE_ENDINGS = ["\n", "\r\n", "\r"]


def feed_all(parser: SseParser, chunks: list[bytes]) -> list[str]:
    """
    Feed several reads to a parser and collect every event it returns.

    :param SseParser parser: The parser to feed.
    :param list[bytes] chunks: The reads, in order.
    :returns: All events produced, in order.
    :rtype: list[str]
    """
    events: list[str] = []
    for chunk in chunks:
        events.extend(parser.feed(chunk))
    return events


def encode(text: str, line_ending: str) -> bytes:
    """
    Encode SSE text with the given line ending.

    :param str text: Text written with "\\n" line endings.
    :param str line_ending: The ending to use instead: "\\n", "\\r\\n" or
        "\\r".
    :returns: The text as UTF-8 bytes.
    :rtype: bytes
    """
    return text.replace("\n", line_ending).encode()


def test_one_complete_event_is_returned() -> None:
    """
    A `data:` line followed by a blank line is one event.

    :returns: Nothing. Passes when the payload is returned without `data: `.
    :rtype: None
    """
    assert SseParser().feed(b"data: hello\n\n") == ["hello"]


def test_two_events_in_one_read_are_returned_in_order() -> None:
    """
    One read may hold several events.

    :returns: Nothing. Passes when both come back, first one first.
    :rtype: None
    """
    assert SseParser().feed(b"data: a\n\ndata: b\n\n") == ["a", "b"]


@pytest.mark.parametrize("line_ending", LINE_ENDINGS, ids=["lf", "crlf", "cr"])
def test_every_two_part_cut_gives_the_same_events(line_ending: str) -> None:
    """
    Cutting the stream in two at any byte position changes nothing.

    This covers a cut inside a line, between events, inside a multi-byte
    character and between the `\\r` and `\\n` of a line ending.

    :param str line_ending: The line ending used, from the parametrize table.
    :returns: Nothing. Passes when every cut position gives `SAMPLE_EVENTS`.
    :rtype: None
    """
    data = encode(SAMPLE, line_ending)
    for cut in range(len(data) + 1):
        events = feed_all(SseParser(), [data[:cut], data[cut:]])
        assert events == SAMPLE_EVENTS, cut


@pytest.mark.parametrize("line_ending", LINE_ENDINGS, ids=["lf", "crlf", "cr"])
def test_one_byte_at_a_time_gives_the_same_events(line_ending: str) -> None:
    """
    The worst case, a read of a single byte each time, still works.

    :param str line_ending: The line ending used, from the parametrize table.
    :returns: Nothing. Passes when the events equal `SAMPLE_EVENTS`.
    :rtype: None
    """
    data = encode(SAMPLE, line_ending)
    chunks = [data[i : i + 1] for i in range(len(data))]
    assert feed_all(SseParser(), chunks) == SAMPLE_EVENTS


@pytest.mark.parametrize("line_ending", LINE_ENDINGS, ids=["lf", "crlf", "cr"])
def test_a_cut_never_splits_a_multi_line_event(line_ending: str) -> None:
    """
    A cut between the `\\r` and `\\n` of `\\r\\n` is not a blank line.

    Read as a blank line it would end the event early and split one payload
    in two.

    :param str line_ending: The line ending used, from the parametrize table.
    :returns: Nothing. Passes when every cut gives the single joined payload.
    :rtype: None
    """
    data = encode("data: a\ndata: b\n\n", line_ending)
    for cut in range(len(data) + 1):
        events = feed_all(SseParser(), [data[:cut], data[cut:]])
        assert events == ["a\nb"], cut


def test_comment_lines_are_ignored() -> None:
    """
    A line that starts with a colon is a comment, often a keep-alive.

    :returns: Nothing. Passes when only the real event comes back.
    :rtype: None
    """
    events = SseParser().feed(b": ping\n\ndata: x\n\n")
    assert events == ["x"]


def test_several_data_lines_join_with_a_newline() -> None:
    """
    An event may spread its payload over several `data:` lines.

    :returns: Nothing. Passes when the lines are joined with "\\n".
    :rtype: None
    """
    assert SseParser().feed(b"data: a\ndata: b\n\n") == ["a\nb"]


def test_other_fields_are_ignored_but_data_still_arrives() -> None:
    """
    `event:`, `id:` and `retry:` lines do not change the payload.

    :returns: Nothing. Passes when only the data payload is returned.
    :rtype: None
    """
    raw = b"event: message\nid: 7\nretry: 100\ndata: x\n\n"
    assert SseParser().feed(raw) == ["x"]


def test_a_space_after_the_colon_is_optional() -> None:
    """
    `data:x` and `data: x` mean the same; only one leading space is removed.

    :returns: Nothing. Passes when both give "x" and a second space is kept.
    :rtype: None
    """
    assert SseParser().feed(b"data:x\n\ndata: x\n\n") == ["x", "x"]
    assert SseParser().feed(b"data:  x\n\n") == [" x"]


def test_an_event_that_never_ends_is_not_returned() -> None:
    """
    Without the closing blank line the event is incomplete, so it is held.

    :returns: Nothing. Passes when nothing is returned for a cut-off event.
    :rtype: None
    """
    assert SseParser().feed(b"data: partial\n") == []


def test_a_blank_line_without_data_gives_nothing() -> None:
    """
    Blank lines between events do not produce empty events.

    :returns: Nothing. Passes when only the real event is returned.
    :rtype: None
    """
    assert SseParser().feed(b"\n\n\ndata: x\n\n") == ["x"]


def test_an_empty_data_line_is_an_empty_event() -> None:
    """
    `data:` with no value is a real, empty payload.

    :returns: Nothing. Passes when an empty string is returned.
    :rtype: None
    """
    assert SseParser().feed(b"data:\n\n") == [""]
