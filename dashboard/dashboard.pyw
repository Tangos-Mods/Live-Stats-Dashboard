"""Goods dashboard for Anno 117: a local page with the goods balance of the island the player is looking at.

Starts everything and ends by itself when its window is closed or the game has ended. Only reads from the game, never sends it anything.
"""
import argparse
import collections
import ctypes
import http.client
import json
import logging
import logging.handlers
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import threading
import time
import webbrowser
import winreg
from ctypes import wintypes
from pathlib import Path

import gamedata
import island
import mods
import pipe
import places
import savegame
import updates
from history import History
from model import Model
from server import ANSWER, QUESTION, Events, Server, proof

HOME = Path(__file__).resolve().parent
WEB = HOME / "web"
SAVES = places.GAME_FILES / "accounts"
MOD_LOG = places.GAME_FILES / "mods" / "mod-loader.log"
PORT = 47117
TOLD = 2                            # exit code: could not start, and the user has been told why
LOOK_S = 3                          # time between two looks at the save folder
DATA_S = 20                         # time between two looks for the game's folder
NEWS_S = 3                          # the live mod is done with its descriptions when it has been silent for so long
READ_S = 180                        # a save that takes longer to read is given up
GONE_S, NEVER_S = 15, 30 * 60       # end this long after the game has gone, or if it never came
CLOSED_S = 5                        # end this long after the window was closed: the page may only be loaded again
OPENS_S = 120                       # the browser may take so long to show the page after the start
BACK_S = 8                          # after an update a page that is still open connects again within this time
PORT_S = 3                          # an earlier dashboard that is just ending releases its port within this time
MEMORY = 3 << 30                    # for this process and each of its children; reading a large save takes 0.2 GB
CHROMIUM = {"chrome.exe", "msedge.exe", "brave.exe", "vivaldi.exe", "opera.exe", "chromium.exe"}

TITLE = "Live Stats Dashboard (Tango)"
WINDOW = re.compile(rf"(.+ – )?{re.escape(TITLE)}( [\d.]+)?")                  # as in web/app.js; tabs also have the browser's name

log = logging.getLogger("dashboard")
try:
    VERSION = (HOME / "version.txt").read_text("utf-8").strip()             # written by tools/build.py
except OSError:
    VERSION = ""


# ---------------------------------------------------------------- savegames

File = collections.namedtuple("File", "path mtime size")


def look(paths):
    """The files with their present time and size, newest first."""
    files = []
    for path in paths:
        try:
            stat = os.stat(path)
        except OSError:                                     # the game removes old autosaves
            continue
        files.append(File(str(path), stat.st_mtime, stat.st_size))
    return sorted(files, key=lambda f: f.mtime, reverse=True)


def candidates(files, loaded):
    """The saves that may show the running game, best first: written since the last load, else the one that was loaded.
    loaded: (name, unix time) or None. The game reports "Autosave" for all of "Autosave 12"."""
    if not loaded:
        return files
    name, when = loaded
    stems = {f: Path(f.path).stem.strip() for f in files}
    return [f for f in files if f.mtime > when] + [
        f for f in files if f.mtime <= when and name.strip() in (stems[f], re.sub(r"\d+$", "", stems[f]).strip())]


class SaveReader:
    """Has the newest save read by savegame.py in a process of its own, so that it can neither block nor break this one."""

    def __init__(self, folder, on_save, script=HOME / "savegame.py"):
        self.folder, self.on_save, self.script = Path(folder), on_save, script
        self.temp = self.folder / "tmp"
        shutil.rmtree(self.temp, ignore_errors=True)        # copies that a killed reader left behind
        self.temp.mkdir(parents=True, exist_ok=True)
        self.process = None
        self.reset()

    def reset(self):
        """Read again, whatever was read before."""
        self.stop()
        self.file = self.done = self.seen = self.loaded_at = None
        self.failures = collections.Counter()

    def stop(self):
        if self.process:
            self.process.kill()
            self.process.wait(10)
            self.process = None

    def step(self, files, loaded=None):
        """Call every few seconds."""
        if self.process:
            if self.process.poll() is None and time.monotonic() < self.deadline:
                return
            self._finish()
        for file in candidates(files, loaded):
            if self.failures[file] >= 3:
                continue
            if file == self.done:
                return
            if file == self.seen or time.time() - file.mtime > 60:      # else it may still be written: look again
                self._start(file, loaded)
            self.seen = file
            return

    def _start(self, file, loaded):
        self.file, self.loaded_at, self.deadline = file, loaded and loaded[1], time.monotonic() + READ_S
        with open(self.temp / "error.txt", "wb") as errors:
            self.process = subprocess.Popen(
                [sys.executable, str(self.script), file.path, str(self.folder / "gamedata.json"), str(self.temp / "save.json")],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors, cwd=HOME,
                env={**os.environ, "TEMP": str(self.temp), "TMP": str(self.temp)},
                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)

    def _finish(self):
        code = self.process.poll()
        self.stop()
        result = self.temp / "save.json"
        try:
            if code != 0:
                text = (self.temp / "error.txt").read_text("utf-8", "replace").splitlines()[-8:]     # whole lines, see Private
                raise RuntimeError("\n".join(text) or f"exit code {code}")
            self.on_save(json.loads(result.read_text("utf-8")), self.loaded_at)
            self.done = self.file
            log.info("read %s", self.file.path)
        except Exception as error:                          # half-written or damaged: the last figures stay
            self.failures[self.file] += 1
            log.warning("cannot read %s: %r", self.file.path, error)
        finally:
            result.unlink(missing_ok=True)


# ---------------------------------------------------------------- the app

class Life:
    """Decides when to end: some seconds after the window was closed or the game has gone, or if the game never came."""

    def __init__(self, running, left, window, clock=time.monotonic):
        """left: for how many seconds no page has been connected. window: is there one nevertheless?"""
        self.running, self.left, self.window, self.clock = running, left, window, clock
        self.game = self.met = False
        self.last = clock()                                 # when the game was last there, or the start

    def over(self):
        self.game, self.why = bool(self.running()), None
        if self.game:
            self.met, self.last = True, self.clock()
        if self.clock() - self.last >= (GONE_S if self.met else NEVER_S):
            self.why = "the game has ended" if self.met else "the game never came"
        elif self.left() >= CLOSED_S and not self.window():     # with a window, the browser has only put the page to sleep
            self.why = "the window was closed"
        return self.why is not None


def open_history(path):
    try:
        return History(path)
    except sqlite3.OperationalError:                        # locked, disk full: nothing wrong with the file
        raise
    except sqlite3.DatabaseError:
        log.exception("history is damaged, starting a new one")
        for end in ("", "-wal", "-shm"):
            if os.path.exists(f"{path}{end}"):
                os.replace(f"{path}{end}", f"{path}{end}.damaged")
        return History(path)


class App:
    def __init__(self, args, running=island.anno_running):
        self.args, self.folder = args, Path(args.data)
        self.events = Events()
        self.life = Life(running, self.events.left, page_window)
        self.history = open_history(self.folder / "history.db")
        self.model = Model(self.history, speed=args.speed if args.replay else 1.0)
        self.pipe = pipe.PipeReader(self.model.on_pipe, (args.replay, args.speed) if args.replay else None)
        self.saves = SaveReader(self.folder, self.model.on_save)
        self.log = island.GameLog()
        self.watcher = island.IslandWatcher(self.model.islands, self.on_island, self.log)
        self.log.on_figures = self.on_live
        self.mods = mods.Mods(self.folder)
        self.log.on_news = self.mods.hear
        self.log.on_load = self.on_load
        self.old_mod = None                                 # version of the live mod in the game if it is too old
        self.updates = updates.Updates(os.environ.get("LIVE_STATS_EXE"), sys.argv[1:], lambda: self.events.send({"type": "data"}),
                                       os.environ.get("LIVE_STATS_UPDATE_FAILED"))
        self.update = self.updates.start
        self.current = self.loaded = None                   # island on screen, last load
        self.language = places.game_language()
        self.ready = self.found = False                     # game data is there; it is that of the installed game
        self._look_at, self._data_at, self._sent, self._sent_at = 0, 0, None, 0

    # ------------------------------------------------ answers for the page

    def state(self, wanted):
        answer = self.model.state(self.current if wanted == "auto" else wanted)
        save, live = self.model.save, dict(self.model.live)
        shown = live.get(answer["island"]["key"]) if answer["island"] else None
        return {"status": {"game": self.life.game, "paused": self.life.game and self.log.paused, "live": self._live(),
                           "live_age": round(time.time() - shown["wall"]) if shown else None,
                           "save_age": round(time.time() - save["saved"]) if save else None,
                           "play": bool(save),
                           "lang": page_language(self.language), "version": VERSION, "update": self.updates.state(),
                           "old_mod": self.old_mod and {"version": self.old_mod, "page": mods.PAGE}},
                "current": self.current if any(i["key"] == self.current for i in answer["islands"]) else None, **answer}

    def good(self, key, good, span):
        return self.model.good(key, good, span)

    def _live(self):
        if self.model.now:
            return "mod"
        return "wait" if self.pipe.state == "on" and not self.model.live else self.pipe.state

    # ------------------------------------------------ running

    def on_load(self):
        versions = mods.versions(MOD_LOG)
        self.old_mod = mods.outdated(versions)
        self.mods.loaded(versions)

    def on_live(self, msg):
        self.model.on_live(msg)
        known = msg["current"] and any(i["key"] == msg["key"] for i in self.model.islands())
        self.watcher.tell(msg["key"] if known else None)    # a new island without buildings has no figures to show yet
        if msg["current"]:
            self.events.send({"type": "data"})

    def on_island(self, key):
        self.current = key
        self.events.send({"type": "island", "key": key})

    def run(self):
        """Works until the window was closed or the game has ended."""
        self.life.over()                                    # so that the page knows about the game from the start
        self.updates.look()
        self.load_data()
        if not self.args.no_watch:
            self.watcher.start()
        if self.args.replay or self.args.pipe:
            self.pipe.start()
        while not self.life.over():
            try:
                self.step()
            except Exception:
                log.exception("step")
            time.sleep(1)
        log.info(self.life.why)
        if self.life.met:
            self.events.send({"type": "end"})               # the pages close

    def load_data(self):
        """Names, recipes, icons and the font out of the installed game, or what is known from the last time."""
        program = None if self.args.no_watch else island.anno_program()
        folder, again = places.game_folder(program), self._data_at > 0
        self.found, self._data_at = bool(folder or program), time.monotonic() + DATA_S
        font = self.folder / "fonts" / Path(gamedata.FONT).name
        had_font = font.exists()
        try:
            self.mods.game = gamedata.load(folder, self.folder, self.language)
            self.model.set_data(self.mods.merged(self.mods.game))
            self.ready = True
        except Exception:
            log.exception("no game data: goods have no names")
        if again:
            self.saves.reset()                              # the names of the islands come from the game data as well
        if font.exists() and (again or not had_font):
            self.events.send({"type": "reload"})            # the page has asked for icons and font in vain

    def step(self):
        if not self.found and self.life.game and time.monotonic() >= self._data_at:
            self._data_at = time.monotonic() + DATA_S
            if island.anno_program():
                self.load_data()                            # once: the running game tells where it is installed
        if not self.args.no_watch:
            self.log.poll()
            if not self.life.game:
                self.old_mod = None                         # that was the last game, the mod may have been updated since
            if self.log.loaded != self.loaded:
                self.loaded = self.log.loaded
                self.model.forget_play()
                self.saves.reset()
        if self.ready and self.mods.changed and time.monotonic() - self.mods.changed >= NEWS_S:
            game = places.game_folder(island.anno_program())
            self.mods.settle(mods.folders(MOD_LOG, game), game)
            self.model.set_data(self.mods.merged(self.mods.game))
            self.saves.reset()                              # it may hold workshops that were unknown so far
        if self.ready and time.monotonic() >= self._look_at:
            self._look_at = time.monotonic() + LOOK_S
            if self.args.save:
                self.saves.step(look([self.args.save]))
            elif not self.args.no_watch:
                self.saves.step(look(savegame.newest(SAVES)), self.loaded)
        now = self.model.revision, self._live(), self.life.game, self.log.paused
        if now != self._sent and time.monotonic() - self._sent_at >= 2:
            self._sent, self._sent_at = now, time.monotonic()
            self.events.send({"type": "data"})

    def stop(self):
        self.events.send(None)
        self.pipe.stop()
        self.watcher.stop()
        self.saves.stop()
        self.history.close()


# ---------------------------------------------------------------- browser window

def default_chromium():
    """Program of the default browser if it is a Chromium, else None."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice") as key:
            kind = winreg.QueryValueEx(key, "ProgId")[0]
        command = winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, kind + r"\shell\open\command")
    except OSError:
        return None
    program = (re.match(r'"([^"]+)"', command) or re.match(r"(\S+)", command) or [None, ""])[1]
    return program if Path(program).name.lower() in CHROMIUM and Path(program).is_file() else None


def side_monitor():
    """(left, top, width, height) of the leftmost monitor that is not the main one, or None."""
    user32, found = ctypes.WinDLL("user32"), []
    user32.GetMonitorInfoW.argtypes = wintypes.HMONITOR, ctypes.c_void_p

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, wintypes.LPRECT, wintypes.LPARAM)
    def visit(monitor, _dc, _rect, _data):
        info = (ctypes.c_long * 10)(40)                     # size, monitor area, work area, flags
        if user32.GetMonitorInfoW(monitor, info) and not info[9] & 1:
            left, top, right, bottom = info[5:9]
            found.append((left, top, right - left, bottom - top))
        return True

    user32.EnumDisplayMonitors(None, None, visit, 0)
    return min(found, default=None)


def page_window():
    """Is there a window with the page, even a minimised one? Message boxes have the same title but do not count."""
    user32, title, found = ctypes.WinDLL("user32"), ctypes.create_unicode_buffer(300), []
    user32.IsWindowVisible.argtypes = wintypes.HWND,
    user32.GetWindowTextW.argtypes = user32.GetClassNameW.argtypes = wintypes.HWND, wintypes.LPWSTR, ctypes.c_int

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(window, _data):
        if user32.IsWindowVisible(window) and user32.GetWindowTextW(window, title, len(title)) and WINDOW.fullmatch(title.value):
            user32.GetClassNameW(window, title, len(title))
            if title.value != "#32770":
                found.append(window)
        return not found

    user32.EnumWindows(visit, 0)
    return bool(found)


def comes_back(events):
    """Does a page that is still open connect by itself?"""
    end = time.monotonic() + BACK_S
    while not events.connected() and time.monotonic() < end:
        time.sleep(0.2)
    return events.connected()


def browser_command(url, folder):
    """Command for a window without address bar on the side monitor, or None. A browser that is already open ignores the
    wanted position, so the window gets a browser profile of its own."""
    program, monitor = default_chromium(), side_monitor()
    if not program:
        return None
    place = ["--window-position=%d,%d" % monitor[:2], "--window-size=%d,%d" % monitor[2:]] if monitor else []
    return [program, f"--app={url}", f"--user-data-dir={folder / 'browser'}", "--no-first-run", "--no-default-browser-check", *place]


def forget_scripts(folder):
    """A page that had this address before could have left a script in the browser that answers in our place."""
    scripts, old = folder / "browser/Default/Service Worker", folder / "browser/old"
    shutil.rmtree(old, ignore_errors=True)
    try:
        os.rename(scripts, old)                             # fails if there is none, or if the browser is running
    except OSError:
        return
    shutil.rmtree(old, ignore_errors=True)


def open_page(url, folder):
    forget_scripts(folder)
    try:
        command = browser_command(url, folder)
        if command:
            subprocess.Popen(command)
        else:
            webbrowser.open(url)
    except OSError:
        log.exception("cannot open the page")


# ---------------------------------------------------------------- start

class Private(logging.Formatter):
    """People post their logs: without the names of the Windows user and of the game account."""

    def format(self, record):
        return re.sub(r"(?i)\b(users|accounts)([\\/]+)[^\\/\"\r\n]+", r"\1\2...", super().format(record))


def page_language(language):
    """The page speaks German or English; the names of the goods are in the game's language."""
    return "de" if language == "german" else "en"


def complain(german, english, detail):
    text = german if page_language(places.game_language()) == "de" else english
    ctypes.windll.user32.MessageBoxW(None, f"{text}\n\n{detail}", TITLE, 0x10)


def own_key(folder):
    """Something only this user of the PC can read. With it a second start knows the first one from any other program."""
    file = folder / "key"
    if not file.is_file() or file.stat().st_size != 32:
        file.write_bytes(os.urandom(32))
    return file.read_bytes()


def is_running(port, key):
    """Does this app already answer on the port?"""
    connection, question = http.client.HTTPConnection("127.0.0.1", port, timeout=5), os.urandom(16).hex()
    try:
        connection.request("GET", "/", headers={QUESTION: question})
        return connection.getresponse().getheader(ANSWER) == proof(key, question)
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def tame():
    """The game goes first: lower priority for this process and its children. The children end with it, however it ends."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = ctypes.c_void_p, wintypes.LPCWSTR
    kernel32.SetInformationJobObject.argtypes = wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD
    kernel32.AssignProcessToJobObject.argtypes = wintypes.HANDLE, wintypes.HANDLE
    kernel32.SetPriorityClass.argtypes = wintypes.HANDLE, wintypes.DWORD
    kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), 0x4000)     # below normal
    limits = ctypes.create_string_buffer(144)                           # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    # kill on job close: this process holds the only handle. Breakaway is allowed: an update outlives it, see updates.py
    struct.pack_into("<I", limits, 16, 0x2000 | 0x800 | 0x100)
    struct.pack_into("<Q", limits, 112, MEMORY)                         # per process; a prepared savegame could fill all there is
    job = kernel32.CreateJobObjectW(None, None)
    if not (kernel32.SetInformationJobObject(job, 9, limits, len(limits))
            and kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess())):
        log.warning("no job object, Windows error %s", ctypes.get_last_error())


def parse(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--data", type=Path, default=places.OWN_FILES, help="folder for history, cache and log")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-watch", action="store_true", help="ignore the running game: its log, saves and screen")
    parser.add_argument("--pipe", action="store_true", help="also read the game's statistics pipe, for a game that was started with /pipe")
    parser.add_argument("--save", help="show this savegame instead of the newest one")
    parser.add_argument("--replay", help="recording to use instead of the game's pipe")
    parser.add_argument("--speed", type=float, default=1.0, help="how much faster to replay it")
    return parser.parse_args(arguments)


def main(arguments=None, running=island.anno_running):
    args = parse(arguments)
    args.data = args.data.resolve()
    try:
        args.data.mkdir(parents=True, exist_ok=True)
        key = own_key(args.data)
        handler = logging.handlers.RotatingFileHandler(args.data / "dashboard.log", maxBytes=200_000, backupCount=1, encoding="utf-8")
    except OSError as error:
        if not args.no_browser:
            complain("Das Dashboard kann seinen Datenordner nicht anlegen.", "The dashboard cannot create its data folder.", error)
        return TOLD
    handler.setFormatter(Private("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    threading.excepthook = lambda e: log.error("in thread %s", e.thread, exc_info=(e.exc_type, e.exc_value, e.exc_traceback))
    url = f"http://127.0.0.1:{args.port}/"
    try:
        server, end = None, time.monotonic() + PORT_S
        while not server:
            try:
                server = Server(args.port, WEB, args.data, key)
            except OSError:                                 # port taken: by this app?
                if is_running(args.port, key):
                    if not args.no_browser:
                        open_page(url, args.data)
                    return 0
                if time.monotonic() >= end:
                    raise
                time.sleep(0.3)
        app = server.app = App(args, running)
    except Exception:
        log.exception("cannot start")
        if not args.no_browser:
            complain("Das Dashboard konnte nicht starten. Der Grund steht hier:", "The dashboard could not start. The reason is in:",
                     args.data / "dashboard.log")
        return TOLD
    threading.Thread(target=server.serve_forever, name="server", daemon=True).start()
    log.info("started on port %s", args.port)
    if not args.no_browser:
        app.events.expect(OPENS_S)
        # the window of an earlier version finds this one by itself; so does a tab, which has no window that could be recognised
        if not page_window() and not (os.environ.get("LIVE_STATS_UPDATED") and comes_back(app.events)):
            open_page(url, args.data)                       # before tame(): the browser is meant to stay open
    tame()
    try:
        app.run()
    finally:
        server.shutdown()
        server.server_close()                               # the next start can have the port
        app.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
