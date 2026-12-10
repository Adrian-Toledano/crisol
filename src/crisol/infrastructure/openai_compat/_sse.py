"""Server-Sent Events parsing: bytes in, `data` payloads out.

A network read can end anywhere, so the parser keeps what it has not yet
finished: the bytes of a half-received character, the text of a half-received
line, and the `data` lines of an event that has not ended yet.

The file is ordered constants, classes, then functions inside the class in
the order they are used.
"""

import codecs
import re

LINE_ENDING = re.compile(r"\r\n|\n|\r")


class SseParser:
    """
    Cuts a stream of bytes into the `data` payloads of SSE events.

    Follows the WHATWG rules for the fields that matter here: a payload ends
    at a blank line, `data:` lines of one event are joined with a newline,
    lines starting with a colon are comments, and other fields are ignored.
    An event that has no closing blank line is never returned.
    """

    def __init__(self) -> None:
        """
        Start with nothing buffered.

        :returns: Nothing.
        :rtype: None
        """
        self._decoder = codecs.getincrementaldecoder("utf-8")()
        self._text = ""
        self._skip_next_lf = False
        self._data_lines: list[str] = []

    def feed(self, data: bytes) -> list[str]:
        """
        Add one network read and return the events it completed.

        :param bytes data: The next bytes of the stream, cut anywhere.
        :returns: The payload of every event that ended, in order. Empty when
            the read finished no event.
        :rtype: list[str]
        :raises UnicodeDecodeError: If the bytes are not valid UTF-8.
        """
        self._text += self._decoder.decode(data)
        events: list[str] = []
        for line in self._take_complete_lines():
            payload = self._read_line(line)
            if payload is not None:
                events.append(payload)
        return events

    def _take_complete_lines(self) -> list[str]:
        """
        Remove and return every finished line from the buffered text.

        A line that ended with `\\r` may be the first half of `\\r\\n`, so
        the `\\n` that opens the next read is dropped instead of being read
        as an empty line.

        :returns: The finished lines, without their endings.
        :rtype: list[str]
        """
        text = self._text
        if not text:
            return []
        if self._skip_next_lf:
            text = text.removeprefix("\n")
        self._skip_next_lf = text.endswith("\r")
        *lines, rest = LINE_ENDING.split(text)
        self._text = rest
        return lines

    def _read_line(self, line: str) -> str | None:
        """
        Apply one line; return a payload when the line ends an event.

        :param str line: One line, without its ending.
        :returns: The joined `data` of the event when `line` is the blank
            line that ends it, otherwise None.
        :rtype: str | None
        """
        if line == "":
            return self._end_event()
        field, _, value = line.partition(":")
        if field == "data":
            self._data_lines.append(value.removeprefix(" "))
        return None

    def _end_event(self) -> str | None:
        """
        Finish the event being built, if it has any `data`.

        :returns: The `data` lines joined with a newline, or None when the
            event had none.
        :rtype: str | None
        """
        if not self._data_lines:
            return None
        payload = "\n".join(self._data_lines)
        self._data_lines = []
        return payload
