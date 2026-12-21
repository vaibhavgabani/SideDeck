"""Marks an H.264 stream as 'frames are never reordered', so decoders show each one at once.

The Intel encoder leaves this out, and FydeOS's decoder then holds back about four frames.
"""


class _Bits:
    def __init__(self, data):
        self.b = "".join(f"{x:08b}" for x in data)
        self.i = 0

    def u(self, n):
        self.i += n
        return int(self.b[self.i - n:self.i], 2)

    def ue(self):
        z = 0
        while self.u(1) == 0:
            z += 1
        return (1 << z) - 1 + (self.u(z) if z else 0)


def _ue(v):
    b = f"{v + 1:b}"
    return "0" * (len(b) - 1) + b


def _hrd(r):
    n = r.ue() + 1
    r.u(8)
    for _ in range(n):
        r.ue(), r.ue(), r.u(1)
    r.u(20)


def _sps(nal):
    r = _Bits(nal[1:].replace(b"\0\0\3", b"\0\0"))
    profile = r.u(8)
    r.u(16)
    r.ue()
    if profile in (100, 110, 122, 244):
        if r.ue() == 3:
            r.u(1)
        r.ue(), r.ue(), r.u(1)
        if r.u(1):
            return nal                     # custom scaling lists: leave untouched
    r.ue()
    poc = r.ue()
    if poc == 0:
        r.ue()
    elif poc == 1:
        return nal
    refs = r.ue()
    r.u(1), r.ue(), r.ue()
    if not r.u(1):
        r.u(1)
    r.u(1)
    if r.u(1):
        [r.ue() for _ in range(4)]
    if r.u(1):
        if r.u(1) and r.u(8) == 255:
            r.u(32)
        if r.u(1):
            r.u(1)
        if r.u(1):
            r.u(4)
            if r.u(1):
                r.u(24)
        if r.u(1):
            r.ue(), r.ue()
        if r.u(1):
            r.u(65)
        nal_hrd = r.u(1)
        if nal_hrd:
            _hrd(r)
        vcl_hrd = r.u(1)
        if vcl_hrd:
            _hrd(r)
        if nal_hrd or vcl_hrd:
            r.u(1)
        r.u(1)
        out = r.b[:r.i]
    else:
        out = r.b[:r.i - 1] + "1" + "0" * 8   # add an otherwise empty VUI block
    out += "1" + "1" + _ue(0) + _ue(0) + _ue(10) + _ue(10) + _ue(0) + _ue(refs) + "1"
    out += "0" * (-len(out) % 8)
    raw, body, zeros = bytes(int(out[i:i + 8], 2) for i in range(0, len(out), 8)), bytearray(), 0
    for x in raw:
        if zeros >= 2 and x <= 3:
            body.append(3)
            zeros = 0
        body.append(x)
        zeros = zeros + 1 if x == 0 else 0
    return nal[:1] + bytes(body)


def no_reorder(frame):
    """Rewrite the SPS at the start of a key frame; anything unexpected is passed through."""
    start = 0
    while True:
        p = frame.find(b"\0\0\1", start, 512)
        if p < 0:
            return frame
        if frame[p + 3] & 31 == 7:
            end = frame.find(b"\0\0\1", p + 3)
            if end < 0:
                return frame
            if frame[end - 1] == 0:
                end -= 1
            try:
                return frame[:p + 3] + _sps(frame[p + 3:end]) + frame[end:]
            except (ValueError, IndexError):
                return frame
        start = p + 3
