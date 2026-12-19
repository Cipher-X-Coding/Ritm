"""Width, height and length of an MP4/MOV, read from its own boxes (no ffmpeg). Telegram shows the video in the right
shape and with its length only when these are sent along with the file."""
import struct

_CONTAINERS = {b"moov", b"trak", b"mdia", b"minf", b"stbl", b"edts"}


def _boxes(buf, start, end):
    i = start
    while i + 8 <= end:
        size, typ = struct.unpack(">I4s", buf[i:i + 8])
        hdr = 8
        if size == 1:
            if i + 16 > end:
                return
            size = struct.unpack(">Q", buf[i + 8:i + 16])[0]
            hdr = 16
        elif size == 0:
            size = end - i
        if size < hdr or i + size > end:
            return
        yield typ, i + hdr, i + size
        i += size


def _moov(path, limit=64 * 1024 * 1024):
    """The moov box's bytes, wherever it sits in the file (start or end)."""
    with open(path, "rb") as f:
        f.seek(0, 2)
        total = f.tell()
        pos = 0
        while pos + 8 <= total:
            f.seek(pos)
            head = f.read(16)
            if len(head) < 8:
                return None
            size, typ = struct.unpack(">I4s", head[:8])
            hdr = 8
            if size == 1:
                size, hdr = struct.unpack(">Q", head[8:16])[0], 16
            elif size == 0:
                size = total - pos
            if size < hdr:
                return None
            if typ == b"moov":
                if size > limit:
                    return None
                f.seek(pos)
                return f.read(size)
            pos += size
    return None


def info(path):
    """{w, h, dur} (ints; 0 when unknown). Rotation from the track matrix is honoured (a phone's portrait clip)."""
    out = {"w": 0, "h": 0, "dur": 0}
    try:
        moov = _moov(path)
    except OSError:
        return out
    if not moov:
        return out
    try:
        _walk(moov, 8, len(moov), out)
    except (struct.error, ValueError):
        pass
    return out


def _walk(buf, start, end, out, in_video=None):
    for typ, s, e in _boxes(buf, start, end):
        if typ == b"mvhd":
            ver = buf[s]
            if ver == 1:
                scale, dur = struct.unpack(">IQ", buf[s + 20:s + 32])
            else:
                scale, dur = struct.unpack(">II", buf[s + 12:s + 20])
            if scale:
                out["dur"] = int(round(dur / scale))
        elif typ == b"trak":
            t = {}
            _walk(buf, s, e, t, in_video=True)
            if t.get("video") and t.get("w") and not out["w"]:
                out["w"], out["h"] = t["w"], t["h"]
        elif typ == b"tkhd" and in_video:
            ver = buf[s]
            base = s + (88 if ver == 1 else 76)       # tkhd: … matrix(36), then width(4) height(4)
            mat = struct.unpack(">9i", buf[base - 36:base])
            w, h = struct.unpack(">II", buf[base:base + 8])
            w, h = w >> 16, h >> 16
            a, b = mat[0], mat[1]
            if a == 0 and abs(b) == 0x10000:           # 90° / 270°: the picture stands up
                w, h = h, w
            out["w"], out["h"] = w, h
        elif typ == b"hdlr" and in_video and buf[s + 8:s + 12] == b"vide":    # MOV has a second hdlr (data) in minf
            out["video"] = True
        elif typ in _CONTAINERS:
            _walk(buf, s, e, out, in_video)
