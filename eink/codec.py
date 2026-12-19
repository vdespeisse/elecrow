"""Frame compression for the 'Z' command: PackBits, optionally on the XOR delta vs the last frame."""
import zlib

FLAG_PARTIAL = 1
FLAG_DELTA = 2


def packbits(data: bytes) -> bytes:
    """Classic PackBits: n<128 -> n+1 literals; n>=128 -> next byte repeated n-126 times (2..129)."""
    out = bytearray()
    n = len(data)
    i = 0
    lit_start = 0
    while i < n:
        # measure run at i
        j = i + 1
        while j < n and j - i < 129 and data[j] == data[i]:
            j += 1
        run = j - i
        if run >= 3 or (run == 2 and i == lit_start):
            _flush_literals(out, data, lit_start, i)
            out.append(run + 126)
            out.append(data[i])
            i = j
            lit_start = i
        else:
            i += 1
    _flush_literals(out, data, lit_start, n)
    return bytes(out)


def _flush_literals(out, data, start, end):
    while start < end:
        k = min(128, end - start)
        out.append(k - 1)
        out += data[start:start + k]
        start += k


def unpackbits(data: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(data):
        c = data[i]
        i += 1
        if c < 128:
            out += data[i:i + c + 1]
            i += c + 1
        else:
            out += bytes([data[i]]) * (c - 126)
            i += 1
    return bytes(out)


def xor(a: bytes, b: bytes) -> bytes:
    return (int.from_bytes(a, "big") ^ int.from_bytes(b, "big")).to_bytes(len(a), "big")


def encode_z(frame: bytes, partial: bool, prev: bytes = None):
    """Smallest 'Z' payload for frame (delta against prev if given and smaller)."""
    crc = zlib.crc32(frame).to_bytes(4, "little")
    flags = FLAG_PARTIAL if partial else 0
    best = bytes([flags]) + packbits(frame) + crc
    if prev is not None:
        delta = bytes([flags | FLAG_DELTA]) + packbits(xor(frame, prev)) + crc
        if len(delta) < len(best):
            best = delta
    return best
