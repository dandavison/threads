"""Chrome's native messaging: JSON messages, each preceded by its length as a
32-bit integer in the machine's byte order."""

import json
import struct
from typing import BinaryIO


def read_message(stream: BinaryIO) -> object | None:
    """The next message, or None at the end of the stream."""
    header = stream.read(4)
    if not header:
        return None
    if len(header) != 4:
        raise EOFError("Truncated message length")
    (length,) = struct.unpack("=I", header)
    body = stream.read(length)
    if len(body) != length:
        raise EOFError("Truncated message")
    return json.loads(body)


def write_message(stream: BinaryIO, message: object) -> None:
    body = json.dumps(message).encode()
    stream.write(struct.pack("=I", len(body)))
    stream.write(body)
    stream.flush()
