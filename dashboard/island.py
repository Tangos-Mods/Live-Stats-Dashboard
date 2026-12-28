"""Which island is the player looking at? Reads the island name from the game's top bar, and the game's log file.

Passive only: it copies the few pixels that show the name from the screen and reads the log. Nothing is sent to the game.
"""
import atexit
import base64
import calendar
import ctypes
import ctypes.wintypes as w
import logging
import os
import re
import subprocess
import threading
import time
import unicodedata
from pathlib import Path

from PIL import Image, ImageChops, ImageOps

from places import GAME_FILES

TITLE = "Anno 117: Pax Romana"  # window class and title are the same
EXES = {"anno117.exe", "anno117_plus.exe"}
LOG_DIR = GAME_FILES / "log"
STRIP = (80, 1, 478, 29)  # island name at 1920x1080: x from the middle of the window, y from its top
POLL_S = 0.5
OCR_TIMEOUT_S = 10
OCR_RETRY_S = 10

log = logging.getLogger(__name__)

# ---------------------------------------------------------------- Windows

# own library objects, so that these signatures do not leak into other modules
user32, gdi32, kernel32 = (ctypes.WinDLL(n, use_last_error=True) for n in ("user32", "gdi32", "kernel32"))
_SIGNATURES = {
    user32: {"FindWindowW": (w.HWND, w.LPCWSTR, w.LPCWSTR), "IsIconic": (w.BOOL, w.HWND), "GetDC": (w.HDC, w.HWND),
             "ReleaseDC": (ctypes.c_int, w.HWND, w.HDC), "GetClientRect": (w.BOOL, w.HWND, w.LPRECT),
             "ClientToScreen": (w.BOOL, w.HWND, w.LPPOINT), "WindowFromPoint": (w.HWND, w.POINT),
             "GetAncestor": (w.HWND, w.HWND, w.UINT), "GetWindowThreadProcessId": (w.DWORD, w.HWND, w.LPDWORD),
             "SetThreadDpiAwarenessContext": (w.HANDLE, w.HANDLE)},
    gdi32: {"CreateCompatibleDC": (w.HDC, w.HDC), "CreateCompatibleBitmap": (w.HBITMAP, w.HDC, ctypes.c_int, ctypes.c_int),
            "SelectObject": (w.HGDIOBJ, w.HDC, w.HGDIOBJ), "DeleteObject": (w.BOOL, w.HGDIOBJ), "DeleteDC": (w.BOOL, w.HDC),
            "BitBlt": (w.BOOL, w.HDC, *[ctypes.c_int] * 4, w.HDC, ctypes.c_int, ctypes.c_int, w.DWORD),
            "GetDIBits": (ctypes.c_int, w.HDC, w.HBITMAP, w.UINT, w.UINT, w.LPVOID, w.LPVOID, w.UINT)},
    kernel32: {"OpenProcess": (w.HANDLE, w.DWORD, w.BOOL, w.DWORD), "CloseHandle": (w.BOOL, w.HANDLE),
               "QueryFullProcessImageNameW": (w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, w.LPDWORD),
               "CreateToolhelp32Snapshot": (w.HANDLE, w.DWORD, w.DWORD), "GetSystemDirectoryW": (w.UINT, w.LPWSTR, w.UINT),
               "Process32FirstW": (w.BOOL, w.HANDLE, w.LPVOID), "Process32NextW": (w.BOOL, w.HANDLE, w.LPVOID)},
}
for _lib, _functions in _SIGNATURES.items():
    for _name, (_result, *_args) in _functions.items():
        getattr(_lib, _name).restype, getattr(_lib, _name).argtypes = _result, _args


class _ProcessEntry(ctypes.Structure):
    _fields_ = [("dwSize", w.DWORD), ("cntUsage", w.DWORD), ("pid", w.DWORD), ("heap", ctypes.c_size_t),
                ("module", w.DWORD), ("threads", w.DWORD), ("parent", w.DWORD), ("priority", w.LONG),
                ("flags", w.DWORD), ("name", w.WCHAR * 260)]


def _process_path(hwnd):
    pid = w.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    process = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return ""
    name, size = ctypes.create_unicode_buffer(1024), w.DWORD(1024)
    kernel32.QueryFullProcessImageNameW(process, 0, name, ctypes.byref(size))
    kernel32.CloseHandle(process)
    return name.value


def _find_window():
    hwnd = user32.FindWindowW(TITLE, TITLE)
    return hwnd if hwnd and _process_path(hwnd).rsplit("\\", 1)[-1].lower() in EXES else None


def anno_program():
    """Path of the running game once it has a window, else None."""
    hwnd = _find_window()
    return hwnd and _process_path(hwnd) or None


def anno_running():
    """True while the game's process exists. With a window this costs microseconds, else one process snapshot."""
    if _find_window():
        return True
    snapshot = kernel32.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    entry = _ProcessEntry(dwSize=ctypes.sizeof(_ProcessEntry))
    try:
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            if entry.name.lower() in EXES:
                return True
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        return False
    finally:
        kernel32.CloseHandle(snapshot)


def _grab(x, y, width, height):
    """Grey image of exactly this part of the screen (nothing else is copied)."""
    screen = user32.GetDC(None)
    memory = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateCompatibleBitmap(screen, width, height)
    pixels = ctypes.create_string_buffer(width * height * 4)
    header = (ctypes.c_uint32 * 10)(40, width, -height & 0xFFFFFFFF, 1 | 32 << 16)  # BITMAPINFOHEADER, top-down, 32 bit
    try:
        old = gdi32.SelectObject(memory, bitmap)
        ok = gdi32.BitBlt(memory, 0, 0, width, height, screen, x, y, 0x00CC0020)  # SRCCOPY
        gdi32.SelectObject(memory, old)
        if not ok or not gdi32.GetDIBits(memory, bitmap, 0, height, pixels, header, 0):
            return None
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory)
        user32.ReleaseDC(None, screen)
    return Image.frombuffer("RGB", (width, height), pixels, "raw", "BGRX", 0, 1).convert("L")


def strip_box(width, height):
    """Where the island name is in a game window of this size (left, top, right, bottom)."""
    scale = min(width / 1920, height / 1080)
    x0, y0, x1, y1 = STRIP
    return tuple(round(v) for v in (width / 2 + x0 * scale, y0 * scale, width / 2 + x1 * scale, y1 * scale))


def capture_strip():
    """The strip with the island name, or None if the game is missing, minimised or covered there."""
    user32.SetThreadDpiAwarenessContext(-4)  # real pixels, this thread only
    hwnd = _find_window()
    if not hwnd or user32.IsIconic(hwnd):
        return None
    rect, origin = w.RECT(), w.POINT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)) or not user32.ClientToScreen(hwnd, ctypes.byref(origin)):
        return None
    if rect.right < 640 or rect.bottom < 360:
        return None
    x0, y0, x1, y1 = strip_box(rect.right, rect.bottom)
    x0, x1, y0, y1 = x0 + origin.x, x1 + origin.x, y0 + origin.y, y1 + origin.y
    for x in (x0, (x0 + x1) // 2, x1 - 1):
        if user32.GetAncestor(user32.WindowFromPoint(w.POINT(x, (y0 + y1) // 2)), 2) != hwnd:  # GA_ROOT
            return None
    return _grab(x0, y0, x1 - x0, y1 - y0)


def _changed(a, b):
    """Did the text change? The bar behind it is opaque and still, so normally not a single pixel differs."""
    return a is None or a.size != b.size or sum(ImageChops.difference(a, b).histogram()[16:]) > 8


# ---------------------------------------------------------------- OCR

def _prepare(strip):
    """Large dark letters on white: what the Windows OCR reads best."""
    scale = 112 / strip.height
    image = strip.resize((round(strip.width * scale), 112), Image.LANCZOS)
    return ImageOps.expand(ImageOps.invert(ImageOps.autocontrast(image)), 20, fill=255)


class Ocr:
    """One hidden PowerShell child running ocr.ps1, started when first needed and again if it died."""

    def __init__(self):
        self.process = None
        self._retry_at = 0
        self._closed = False
        atexit.register(self.close)

    def _start(self):
        flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
        system = ctypes.create_unicode_buffer(260)
        kernel32.GetSystemDirectoryW(system, len(system))   # the bare name would be searched for in other folders as well
        self.process = subprocess.Popen(
            [system.value + r"\WindowsPowerShell\v1.0\powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-File", str(Path(__file__).with_name("ocr.ps1"))],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=flags)
        self._answer()  # "ready"

    def _answer(self):
        watchdog = threading.Timer(OCR_TIMEOUT_S, self.process.kill)
        watchdog.daemon = True
        watchdog.start()
        try:
            line = self.process.stdout.readline().decode("utf-8", "replace").strip()
        finally:
            watchdog.cancel()
        if not line.startswith("="):
            raise OSError(line[1:] or "OCR child ended")
        return line[1:]

    def read(self, strip):
        """Text in the strip, or None if the OCR is not available at the moment."""
        if self._closed or time.monotonic() < self._retry_at:
            return None
        try:
            if self.process is None:
                self._start()
            image = _prepare(strip)
            self.process.stdin.write(b"%d %d %s\n" % (*image.size, base64.b64encode(image.tobytes())))
            self.process.stdin.flush()
            return self._answer()
        except (OSError, ValueError, AttributeError) as error:  # the last two: closed by another thread
            if not self._closed:
                log.warning("OCR: %s", error)
            self._kill()
            self._retry_at = time.monotonic() + OCR_RETRY_S
            return None

    def _kill(self):
        process, self.process = self.process, None
        if process:
            process.kill()
            process.wait(5)
            for stream in (process.stdin, process.stdout):
                try:
                    stream.close()
                except OSError:
                    pass

    def close(self):
        self._closed = True
        self._kill()


# ---------------------------------------------------------------- matching

_LOOKALIKES = str.maketrans("0156892lj|!", "oisobgziiii")


def _fold(text):
    """Lower case, no accents, letters the OCR mixes up made equal. `_` stays (the pipe sends it for ä, ', ...)."""
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(c for c in text if not unicodedata.combining(c)).translate(_LOOKALIKES)
    return text.replace("rn", "m").replace("vv", "w")


def _distance(text, name):
    """Edit distance; a `_` in the name may stand for any one character or none."""
    row = list(range(len(text) + 1))
    for c in name:
        wild = c == "_"
        previous, row = row, [row[0] + (not wild)]
        for i, t in enumerate(text):
            row.append(min(previous[i] + (not wild and c != t), previous[i + 1] + (not wild), row[i] + 1))
    return row[-1]


def match(text, islands):
    """(key, exact) of the island whose name was read, or (None, False).

    The name may be any run of words in the text; other words of three or more letters count against it, shorter
    ones are remains of icons. A fuzzy match may differ by a quarter of the longest word of the name (many names
    share their beginning: "Sepat der ...") and must beat every other island by two letters.
    """
    words = re.findall(r"[^\W_]+", _fold(text))
    if not words or len(words) > 12:
        return None, False
    results = []
    for island in islands:
        parts = re.findall(r"\w+", re.sub("['’‘`´]", "_", _fold(island["name"])))  # apostrophes get lost or read as t
        name = "".join(parts)
        if not name.strip("_"):
            continue
        limit = 0 if re.search(r"\d", island["name"]) else max(map(len, parts)) // 4
        best = 99
        for i in range(len(words)):
            for j in range(i + 1, len(words) + 1):
                run = "".join(words[i:j])
                extra = sum(len(x) for x in words[:i] + words[j:] if len(x) > 2)
                if extra + abs(len(run) - len(name)) < min(best, limit + 2 + name.count("_")):
                    best = min(best, extra + _distance(run, name))
        results.append((best, best <= limit, island["key"]))
    results.sort(key=lambda r: r[0])
    if not results or not results[0][1]:
        return None, False
    best = results[0][0]
    second = results[1][0] if len(results) > 1 else 99
    if best == 0 < second:
        return results[0][2], True
    return (results[0][2], False) if second >= best + 2 else (None, False)


# ---------------------------------------------------------------- game log

class GameLog:
    """Follows the newest log file of the game. Call poll() now and then, then read the fields."""

    # [time][thread][topic][level] text. The other patterns are only looked for at the start of the text: names of islands and
    # savegames stand in the log as well, and may look like a message.
    LINE = re.compile(rb"\[(\d\d):(\d\d):(\d\d)[^\]]*\](?:(?:\[[^\]]*\]){3} )?")
    EVENT = re.compile(rb"rdgs::\w+::(?:(OnUnloadFinished):|OnResumeSession: Resumed session (\d{1,15})$"
                       rb"|RequestGameSpeed: Change GameSpeed: (\w+)|LoadCorporationFromBuffers: Load Corporation \[(.*)\])")
    MOD = rb"\[Lua: Console\] @[\w./-]+\(\d+\): ANNODASH "
    # version, island, session, game time, in view?, part/parts, name, good:prod:cons:prod_max:cons_max:stock:capacity;...
    FIGURES = re.compile(MOD + rb"1 (\d{1,15}) (\d{1,15}) (\d{1,15}) ([01]) (\d{1,3})/(\d{1,3}) \[(.*?)\] ([\d.:;-]*)$")
    # goods: id|icon|name|...   kinds of factories: id|cycle in ms|out|in|burns coal?|name|...
    NEWS = re.compile(MOD + rb"([GF]) (.*)$")
    RESCAN_S = 5
    now = staticmethod(time.time)

    def __init__(self, folder=LOG_DIR):
        self.folder = Path(folder)
        self.session = None  # GUID of the province on screen (37135 = world map)
        self.speed = None  # Normal, Fast, Fastest, PausePlayable, PauseFull
        self.loaded = None  # (save name, unix time) of the last load
        self.on_load = None  # called when a savegame is loaded
        self.on_figures = None  # called with each island message of the live mod
        self.on_news = None  # called with kind and fields of each good or factory the live mod describes
        self._parts = []
        self._path, self._position, self._rescan_at = None, 0, 0
        self._day = self._last = 0
        self._lock = threading.Lock()

    @property
    def paused(self):
        return (self.speed or "").startswith("Pause")

    def poll(self):
        with self._lock:
            if time.monotonic() >= self._rescan_at:
                self._rescan_at = time.monotonic() + self.RESCAN_S
                self._pick_newest()
            if self._path:
                try:
                    self._read()
                except OSError:
                    pass  # next time

    def _pick_newest(self):
        # by the time in the name: the folder shows a stale size and mtime for a file that is being written
        found = [(m[1], p) for p in self.folder.glob("*.log") if (m := re.search(r"_(\d{4}(?:-\d\d){5})\.log$", p.name))]
        if not found:
            return
        started, path = max(found)
        if path == self._path:
            return
        self._path, self._position = path, 0
        self.session = self.speed = None
        try:  # the name has local time, the lines have UTC without a date
            self._last = time.mktime(time.strptime(started, "%Y-%m-%d-%H-%M-%S"))
        except (ValueError, OverflowError):
            self._last = time.time()
        self._day = calendar.timegm(time.gmtime(self._last)[:3] + (0, 0, 0))

    def _read(self):
        # opened only for a moment, so the game can always rename or delete its files
        with open(self._path, "rb") as file:
            if file.seek(0, 2) < self._position:
                self._position = 0
            file.seek(self._position)
            data, written = file.read(), os.fstat(file.fileno()).st_mtime
        data, first = data[:data.rfind(b"\n") + 1], not self._position
        self._position += len(data)
        # the lines have no date, and there may be none for a whole night: new ones are only seconds old
        if not first and (m := re.search(rb"^\[(\d\d):(\d\d):(\d\d)", data, re.M)):
            self._last = self._day + sum(int(v) * s for v, s in zip(m.groups(), (3600, 60, 1)))
            self._fit(self.now())
        for line in data.splitlines():
            if m := self.LINE.match(line):
                self._clock(*map(int, m.groups()))
                text = m.end()
                if m := self.FIGURES.match(line, text):
                    self._figures(*m.groups())
                elif m := self.NEWS.match(line, text):
                    self._news(m[1].decode(), m[2].decode("utf-8", "replace").split("|"))
                elif m := self.EVENT.match(line, text):
                    self._event(*m.groups())
        if first and data:
            self._fit(written)

    def _fit(self, wall):
        """The last line was written at about this time: corrects the day."""
        days = round((wall - self._last) / 86400) * 86400
        self._day, self._last = self._day + days, self._last + days

    def _figures(self, key, session, t, current, part, parts, name, goods):
        if int(part) == 1:
            self._parts = []
        self._parts.append(goods)
        if len(self._parts) != int(part) or part != parts or not self.on_figures or self.now() - self._last > 60:
            return  # more to come, a part is missing, or an old line of a log that is read from its start
        values = {}
        for item in b"".join(self._parts).split(b";"):
            try:
                good, *numbers = item.split(b":")
                good, numbers = int(good), [float(n) for n in numbers]
                numbers[4:] = [min(n, 999_999_999) for n in numbers[4:]]        # stock and capacity: a mod may lift the limit
            except ValueError:
                continue
            if 0 < good < 1 << 31 and len(numbers) == 6 and all(-1 <= n < 1e9 for n in numbers):     # else no figures of the game
                values[good] = numbers
        self.on_figures({"type": "live", "key": int(key), "session": int(session), "t": int(t), "current": current == b"1",
                         "name": name.decode("utf-8", "replace").replace("\ufffd", "_"),
                         "goods": values})

    def _news(self, kind, fields):
        size = 3 if kind == "G" else 6
        for i in range(0, len(fields) - size, size):        # what follows the last "|" is nothing, or cut off
            if self.on_news:
                self.on_news(kind, fields[i:i + size])

    def _clock(self, hours, minutes, seconds):
        t = self._day + hours * 3600 + minutes * 60 + seconds
        if abs(t - self._last) > 43200:  # midnight passed
            step = 86400 if t < self._last else -86400
            self._day, t = self._day + step, t + step
        self._last = t

    def _event(self, unload, session, speed, save):
        if unload:
            self.session = self.speed = None
        elif session:
            self.session = int(session)
        elif speed:
            self.speed = speed.decode()
        else:
            self.loaded = save.decode("utf-8", "replace").strip(), self._last
            if self.on_load:
                self.on_load()


# ---------------------------------------------------------------- watcher

class IslandWatcher(threading.Thread):
    """Calls on_change(key) from its own thread when the player looks at another own island.

    get_islands() -> [{"key", "session", "name"}]. Whatever cannot be recognised keeps the last island.
    """

    def __init__(self, get_islands, on_change, game_log=None):
        super().__init__(name="IslandWatcher", daemon=True)
        self.get_islands, self.on_change = get_islands, on_change
        self.log = game_log or GameLog()
        self.current = None
        self.told = 0  # when the live mod last said which island is in view (monotonic); no need to read the screen then
        self.text = ""  # last text that was read
        self.ocr = Ocr()
        self._strip = None  # the picture that text came from
        self._pending = None  # fuzzy match waiting for its second read
        self._seen = None  # (text, candidates) that were matched last
        self._stop_event = threading.Event()

    def run(self):
        while not self._stop_event.wait(POLL_S):
            try:
                self.step()
            except Exception:
                log.exception("island watcher")

    def stop(self):
        self._stop_event.set()
        self.ocr.close()

    def tell(self, key):
        """The live mod is there and knows the island in view (None: open sea, the last island stays)."""
        self.told = time.monotonic()
        if key is not None and key != self.current:
            self.current, self._seen, self._pending = key, None, None   # the screen has to be matched anew afterwards
            self.on_change(key)

    def step(self):
        self.log.poll()
        if time.monotonic() - self.told < 3:                # the mod is silent while the game is paused
            return
        islands = self.get_islands() or []
        if self.current not in [i["key"] for i in islands]:
            self.current = self._seen = None  # another savegame: report the island again
        if self.log.session is not None:
            islands = [i for i in islands if i["session"] == self.log.session]
        strip = capture_strip() if islands else None
        if strip is None:
            self._pending = None
            return
        if self._pending is not None or _changed(self._strip, strip):
            text = self.ocr.read(strip)
            if text is None:
                return
            self.text, self._strip = text, strip
        seen = self.text, [(i["key"], i["name"]) for i in islands]
        if seen == self._seen and self._pending is None:
            return
        self._seen = seen
        key, exact = match(self.text, islands)
        if key is None or exact or key == self._pending:
            self._pending = None
            if key is not None and key != self.current:
                self.current = key
                self.on_change(key)
        else:
            self._pending = key
