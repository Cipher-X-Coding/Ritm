"""Client voice notes: recognise the recording, and repack Chrome's WebM/Opus into Ogg/Opus for Telegram.

Browsers record in different boxes: Safari → MP4/AAC (.m4a), Firefox → Ogg/Opus, Chrome → WebM/Opus.
Telegram shows a real voice bubble only for Ogg/Opus, MP3 or M4A. WebM carries the very same Opus packets
as Ogg, so we only move them into an Ogg box — no re-encoding, no ffmpeg, no quality loss.
"""
import os
import struct

MIME = {"webm": "audio/webm", "ogg": "audio/ogg", "m4a": "audio/mp4", "mp3": "audio/mpeg", "wav": "audio/wav"}
TG_VOICE = ("ogg", "m4a", "mp3")          # what Telegram plays as a voice bubble as-is


class VoiceError(Exception):
    pass


def sniff(data):
    """The real format from the first bytes (never trust the browser's label)."""
    h = data[:16]
    if h[:4] == b"\x1aE\xdf\xa3":
        return "webm"
    if h[:4] == b"OggS":
        return "ogg"
    if h[4:8] == b"ftyp":
        return "m4a"
    if h[:3] == b"ID3" or (len(h) > 1 and h[0] == 0xFF and (h[1] & 0xE0) == 0xE0):
        return "mp3"
    if h[:4] == b"RIFF" and h[8:12] == b"WAVE":
        return "wav"
    return None


# ---------------------------------------------------------------- WebM (EBML) reading
_MASTERS = {0x18538067, 0x1F43B675, 0x1654AE6B, 0xAE, 0xA0}     # Segment, Cluster, Tracks, TrackEntry, BlockGroup


def _vint(b, i, keep_marker):
    if i >= len(b):
        raise VoiceError("truncated")
    first = b[i]
    n = 1
    mask = 0x80
    while n <= 8 and not first & mask:
        mask >>= 1
        n += 1
    if n > 8 or i + n > len(b):
        raise VoiceError("bad vint")
    v = first if keep_marker else first & (mask - 1)
    for k in range(1, n):
        v = (v << 8) | b[i + k]
    unknown = not keep_marker and v == (1 << (7 * n)) - 1
    return v, n, unknown


def _webm_opus(data):
    """(OpusHead bytes or None, [opus packets]) from a WebM file — first audio track only."""
    head, packets, track, codec = None, [], None, None
    i, n = 0, len(data)
    cur_track = {}
    while i < n:
        try:
            eid, a, _ = _vint(data, i, True)
            size, b, unknown = _vint(data, i + a, False)
        except VoiceError:
            break                                            # a recording cut short at the end is fine
        body = i + a + b
        if eid in _MASTERS:
            if eid == 0xAE:
                cur_track = {}
            i = body                                         # step inside (also for «unknown size» masters)
            continue
        if unknown:
            break
        end = min(body + size, n)
        val = data[body:end]
        if eid == 0xD7:                                      # TrackNumber
            cur_track["num"] = int.from_bytes(val, "big")
        elif eid == 0x86:                                    # CodecID
            cur_track["codec"] = val.decode("ascii", "replace")
        elif eid == 0x63A2:                                  # CodecPrivate (the OpusHead itself)
            cur_track["priv"] = val
        if cur_track.get("codec") == "A_OPUS" and track is None and "num" in cur_track:
            track, codec = cur_track["num"], "A_OPUS"
        if track is not None and cur_track.get("num") == track and cur_track.get("priv") and head is None:
            head = cur_track["priv"]
        if eid in (0xA3, 0xA1) and len(val) > 4:             # SimpleBlock / Block
            tn, tl, _ = _vint(val, 0, False)
            if track is None or tn == track:
                flags = val[tl + 2]
                if flags & 0x06:
                    raise VoiceError("laced blocks are not supported")
                packets.append(bytes(val[tl + 3:]))
        i = end
    if codec != "A_OPUS" and not packets:
        raise VoiceError("no Opus audio in this WebM")
    return head, packets


# ---------------------------------------------------------------- Ogg writing
def _crc_table():
    t = []
    for i in range(256):
        r = i << 24
        for _ in range(8):
            r = ((r << 1) ^ 0x04C11DB7) if r & 0x80000000 else (r << 1)
        t.append(r & 0xFFFFFFFF)
    return t


_CRC = _crc_table()


def _crc(data):
    c = 0
    for x in data:
        c = ((c << 8) & 0xFFFFFFFF) ^ _CRC[((c >> 24) & 0xFF) ^ x]
    return c


def _page(serial, seq, granule, packets, flags=0):
    lacing = b""
    for p in packets:
        L = len(p)
        lacing += b"\xff" * (L // 255) + bytes([L % 255])
    hdr = struct.pack("<4sBBqIIIB", b"OggS", 0, flags, granule, serial, seq, 0, len(lacing)) + lacing
    body = b"".join(packets)
    crc = _crc(hdr + body)
    return hdr[:22] + struct.pack("<I", crc) + hdr[26:] + body


def opus_samples(p):
    """48 kHz samples in one Opus packet (RFC 6716 §3.1)."""
    if not p:
        return 0
    toc = p[0]
    cfg = toc >> 3
    if cfg < 12:
        ms10 = (10, 20, 40, 60)[cfg % 4] * 10
    elif cfg < 16:
        ms10 = (10, 20)[cfg % 2] * 10
    else:
        ms10 = (25, 50, 100, 200)[cfg % 4]
    c = toc & 3
    frames = 1 if c == 0 else 2 if c in (1, 2) else (p[1] & 0x3F if len(p) > 1 else 0)
    return ms10 * 48 * frames // 10


def webm_to_ogg(data, serial=None):
    """(ogg bytes, seconds). Raises VoiceError when it can't be done (then send the file as a document)."""
    head, packets = _webm_opus(data)
    packets = [p for p in packets if p]
    if not packets:
        raise VoiceError("empty recording")
    if not head or head[:8] != b"OpusHead":
        head = b"OpusHead" + struct.pack("<BBHIhB", 1, 1, 312, 48000, 0, 0)
    serial = serial if serial is not None else int.from_bytes(os.urandom(4), "little")
    vendor = b"ritm"
    tags = b"OpusTags" + struct.pack("<I", len(vendor)) + vendor + struct.pack("<I", 0)
    out = [_page(serial, 0, 0, [head], 0x02), _page(serial, 1, 0, [tags])]
    seq, gran, buf, segs, size = 2, 0, [], 0, 0
    for k, p in enumerate(packets):
        need = len(p) // 255 + 1
        if buf and (segs + need > 255 or size + len(p) > 4000):
            out.append(_page(serial, seq, gran, buf))
            seq, buf, segs, size = seq + 1, [], 0, 0
        buf.append(p)
        segs += need
        size += len(p)
        gran += opus_samples(p)
    out.append(_page(serial, seq, gran, buf, 0x04))
    pre = struct.unpack("<H", head[10:12])[0] if len(head) >= 12 else 312
    return b"".join(out), max(0.0, (gran - pre) / 48000)


def ogg_seconds(data):
    """Length of an Ogg/Opus file from its last page's granule position."""
    i = data.rfind(b"OggS")
    if i < 0 or len(data) < i + 14:
        return 0.0
    gran = struct.unpack("<q", data[i + 6:i + 14])[0]
    pre = 312
    j = data.find(b"OpusHead")
    if j >= 0 and len(data) >= j + 12:
        pre = struct.unpack("<H", data[j + 10:j + 12])[0]
    return max(0.0, (gran - pre) / 48000)


def for_telegram(data, ext):
    """(bytes, filename, as_voice) — the best way to hand this recording to Telegram."""
    if ext in TG_VOICE:
        return data, f"voice.{ext}", True
    if ext == "webm":
        try:
            ogg, _ = webm_to_ogg(data)
            return ogg, "voice.ogg", True
        except VoiceError:
            pass
    return data, f"voice.{ext}", False
