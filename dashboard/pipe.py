"""Live figures from Anno 117's statistics pipe (exists only if the game was started with /pipe). Used only on request, with
--pipe: the live mod tells more, and any program can offer a pipe with this name.

Read-only: the pipe is opened for reading and nothing is ever written to it.
Whatever arrives is untrusted: bad frames are dropped, never raised.
"""
import base64
import ctypes
import json
import logging
import math
import msvcrt
import os
import struct
import threading
import time
from ctypes import wintypes
from datetime import datetime

PIPE_NAME = r"\\.\pipe\anno117"
VERSIONS = (2, 3)
MAX_FRAME = 1024 * 1024
MAX_GOODS = 500                 # the game has about 200
RETRY_SECONDS = 3.0

log = logging.getLogger("pipe")

# good, prod, cons, delta, prod_max, cons_max, buildings, maintenance, income, profit, summed and average productivity
_ENTRY = struct.Struct("<i5f2ifi2f")
_ENTRY_MIN = _ENTRY.size + 8  # plus the counts of its two maps


# ---------------------------------------------------------------- decoding

def decode(payload):
    """One frame without its length prefix -> message dict, or None if it is not usable."""
    if not payload or len(payload) > MAX_FRAME:
        return None
    try:
        kind = payload[0]
        if kind == 0:
            return {"type": "version", "version": _int(payload, 1)}
        if kind == 1:
            return {"type": "start", "name": _text(payload, 1)[0]}
        if kind == 2:
            return {"type": "end"}
        if kind == 3:
            return _island(payload)
        if kind in (4, 5):  # trade routes, item offers: not needed
            return {"type": "other"}
    except (struct.error, ValueError):  # struct.error: a field reaches past the end of the frame
        pass
    return None


def _island(data):
    session_id, island_id, area, session = struct.unpack_from("<3Bi", data, 1)
    if session_id > 63 or island_id > 127:  # would collide with the key of another island
        raise ValueError("island id")
    name, pos = _text(data, 8)
    t, count = struct.unpack_from("<qi", data, pos)
    pos += 12
    if t < 0 or not 0 <= count <= min(MAX_GOODS, (len(data) - pos) // _ENTRY_MIN):
        raise ValueError("time or entry count")
    goods = {}
    for _ in range(count):
        good, prod, cons, _, prod_max, cons_max, buildings, *_ = _ENTRY.unpack_from(data, pos)
        pos = _skip_map(data, _skip_map(data, pos + _ENTRY.size))  # workforce, buildings
        if good > 0:  # good 0 = buildings that produce nothing
            goods[good] = [_rate(prod), _rate(cons), _rate(prod_max), _rate(cons_max), max(buildings, 0)]
    return {"type": "island", "key": area << 13 | island_id << 6 | session_id,
            "session": session, "name": name, "t": t, "goods": goods}


def _int(data, pos):
    return struct.unpack_from("<i", data, pos)[0]


def _text(data, pos):
    """A length byte and that many bytes -> (text, position behind it)."""
    end = pos + 1 + struct.unpack_from("B", data, pos)[0]
    if end > len(data):
        raise ValueError("text length")
    return data[pos + 1:end].decode("utf-8", "replace"), end


def _skip_map(data, pos):
    """A pair count and that many (int32, int32) pairs -> position behind it."""
    count = _int(data, pos)
    end = pos + 4 + 8 * count
    if count < 0 or end > len(data):
        raise ValueError("map size")
    return end


def _rate(value):
    return value if math.isfinite(value) and value > 0 else 0.0


# ---------------------------------------------------------------- reading

def replay(path, on_message, speed=1.0, stop=None):
    """Feeds a recording (JSON lines) to on_message, `speed` times as fast as recorded; 0 = without waiting."""
    stop = stop or threading.Event()
    begin = first = None
    with open(path, encoding="utf-8") as lines:
        for line in lines:
            row = json.loads(line)
            if "frame" not in row:  # header line
                continue
            recorded = datetime.fromisoformat(row["time"])
            if first is None:
                begin, first = time.monotonic(), recorded
            due = begin + (recorded - first).total_seconds() / speed if speed else 0
            if stop.wait(max(0.0, due - time.monotonic())):
                return
            message = decode(base64.b64decode(row["frame"]))
            if message:
                on_message(message)


class PipeReader(threading.Thread):
    """Keeps a connection to the pipe and calls on_message(message) on its own thread.

    state: "off"     pipe missing (game not running or started without /pipe)
           "busy"    pipe exists but cannot be opened (another reader holds it)
           "on"      connected
           "version" connected, but the game speaks an unsupported protocol version

    source: None = the pipe; a recording's path or (path, speed) = replay (state stays "on" at its end).
    A read blocks until the game sends something. It needs no special ending: this is a daemon thread, so
    Windows cancels the read and closes the pipe when the process exits.
    """

    def __init__(self, on_message, source=None, pipe_name=PIPE_NAME, retry=RETRY_SECONDS):
        super().__init__(name="pipe", daemon=True)
        self.state = "off"
        self.on_message = on_message
        self.source = source
        self.pipe_name = pipe_name
        self.retry = retry
        self._version_ok = False
        self._quit = threading.Event()

    def stop(self):
        """No more reconnects. A blocked read ends with the next frame or with the process."""
        self._quit.set()

    def run(self):
        if self.source:
            path, speed = self.source if isinstance(self.source, (tuple, list)) else (self.source, 1.0)
            self._set_state("on")
            replay(path, self._message, speed, self._quit)
            return
        while not self._quit.is_set():
            self._connect()
            self._quit.wait(self.retry)

    def _connect(self):
        """One attempt; returns when it failed or when the connection has ended."""
        try:
            fd = _open_pipe(self.pipe_name)
        except OSError as error:
            missing = error.winerror == 2  # ERROR_FILE_NOT_FOUND; anything else: it exists but we cannot have it
            self._set_state("off" if missing else "busy", f"Windows error {error.winerror}")
            return
        self._version_ok = False
        self._set_state("on")
        reason = "closed by the game"
        try:
            while not self._quit.is_set():
                size = struct.unpack("<i", _read(fd, 4))[0]
                if not 0 <= size <= MAX_FRAME:  # no way to find the next frame: start over
                    reason = f"bad frame length {size}"
                    break
                self._message(decode(_read(fd, size)))
        except (EOFError, OSError) as error:
            reason = str(error) or reason
        finally:
            os.close(fd)
        self._set_state("off", reason)

    def _message(self, message):
        if message is None or self._quit.is_set():
            return
        if message["type"] == "version":
            self._version_ok = message["version"] in VERSIONS
            self._set_state("on" if self._version_ok else "version", f"protocol version {message['version']}")
        elif not self._version_ok:
            self._set_state("version", "no supported version announced")
            return
        try:
            self.on_message(message)
        except Exception:  # a bug in the consumer must not end the live figures
            log.exception("on_message failed")

    def _set_state(self, state, reason=""):
        if state != self.state:
            log.info("%s -> %s %s", self.state, state, reason)
            self.state = state


# ---------------------------------------------------------------- Windows

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateFileW.restype = wintypes.HANDLE
_kernel32.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                  wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
_INVALID_HANDLE = wintypes.HANDLE(-1).value
_GENERIC_READ = 0x80000000
_OPEN_EXISTING = 3
# The other end may identify us but not act with our rights (Windows' default would allow more).
_SECURITY_IDENTIFICATION = 0x00100000 | 0x00010000


def _open_pipe(name):
    """File descriptor for reading; OSError if the pipe is missing or taken. Never waits."""
    handle = _kernel32.CreateFileW(name, _GENERIC_READ, 0, None, _OPEN_EXISTING, _SECURITY_IDENTIFICATION, None)
    if handle == _INVALID_HANDLE:
        raise ctypes.WinError(ctypes.get_last_error())
    return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)


def _read(fd, size):
    """Exactly `size` bytes; EOFError if the pipe is closed before."""
    data = bytearray()
    while len(data) < size:
        chunk = os.read(fd, size - len(data))
        if not chunk:
            raise EOFError(f"closed inside a frame ({len(data)} of {size} bytes)" if data else "")
        data += chunk
    return bytes(data)
