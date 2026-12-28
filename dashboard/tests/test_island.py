"""Run from the project folder: python -m unittest tests.test_island"""
import os
import random
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageChops, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import island
from island import GameLog, IslandWatcher, Ocr, match

REF = Path(os.environ.get("ANNO_REF", "no-reference-files"))
SHOTS = REF / "ref/shots"
FONTS = REF / "rda/hudscene"

OWN = [{"key": k, "session": s, "name": n} for k, s, n in (
    (8644, 3245, "Silvanium"), (9476, 3245, "Capitoline"), (8386, 6627, "Mistletown"),
    (18241, 149679, "Nilopolis"), (26305, 149679, "Sepat der Sterne"), (32961, 149679, "Sepat des sonnigen Obelisken"))]
# default names of the game, chosen because they are close to the own ones or to each other
FOREIGN = ["Offene See", "Sepat der Ernte", "Sepat des Nilsterns", "Sepat der Sternenzweige", "Sepat der Katze",
           "Sepat des Sohns", "Sepat des Ra", "Sepat des Kas", "Sepat des Südens", "Sepat des Schreins", "Neapolis",
           "Apropolis", "Annopolis", "Monopolis", "Aquae Limes", "Laurarium", "Valerium", "Argentum", "Tabula Raza",
           "Campania", "Caperby", "Glenmire", "Whisperwind", "Riverford", "Cragmoor", "Salzschlick", "Statistiken",
           "Auszeichnungen", "Ruhmeshalle", "Diplomatie"]


def islands(*names):
    return [{"key": name, "session": 1, "name": name} for name in names]


class Match(unittest.TestCase):
    def key(self, text, candidates=OWN):
        return match(text, candidates)

    def test_exact(self):
        for i in OWN:
            for text in (i["name"], i["name"].upper(), " " + i["name"] + " ", "g_" + i["name"], i["name"] + " © O",
                         i["name"].replace(" ", ""), "8 " + i["name"] + " II"):
                self.assertEqual(match(text, OWN), (i["key"], True), text)

    def test_umlauts_apostrophes_and_pipe_names(self):
        own = islands("Sepat des S_dens", "Ma_at_zur", "Dol'kar", "Tír na nÓg", "Weiße Klippe", "Zycada ", "Sepat des Königs")
        for text, name in (("Sepat des Südens", "Sepat des S_dens"), ("Sepat des Sudens", "Sepat des S_dens"),
                           ("Ma'at'zur", "Ma_at_zur"), ("Ma’at’zur", "Ma_at_zur"), ("Maatzur", "Ma_at_zur"), ("Doltkar", "Dol'kar"),
                           ("Tir na nOg", "Tír na nÓg"), ("Weisse Klippe", "Weiße Klippe"), ("Zycada", "Zycada "),
                           ("Sepat des Konigs", "Sepat des Königs")):
            self.assertEqual(match(text, own), (name, True), text)

    def test_ocr_slips(self):
        for text, key in (("Si1vanium", 8644), ("SiIvanium", 8644), ("Silvaniurn", 8644), ("Silvaniom", 8644),
                          ("SilvaniunY", 8644), ("VSilvanium", 8644), ("Capito1ine", 9476), ("Capltoline", 9476),
                          ("Capitolire", 9476), ("Mist1etown", 8386), ("Mistletovvn", 8386), ("MistIetoun", 8386),
                          ("Nilopo1is", 18241), ("Nil0polis", 18241), ("Nilopolls", 18241), ("Nilopclis", 18241),
                          ("Sepat der Steme", 26305), ("Sepat dor Sterne", 26305), ("Sepatder Sterne", 26305),
                          ("Se pat der Sterne", 26305), ("L$epat der Sterne", 26305),
                          ("Sepat des sonnigen Obe1isken", 32961), ("Sepat des sonnlgen Obellsken", 32961),
                          ("Sepat des' sonnigen Obeliskeu .", 32961)):
            self.assertEqual(match(text, OWN)[0], key, text)

    def test_random_slips_never_name_the_wrong_island(self):
        rnd, hits, total = random.Random(5), 0, 0
        for _ in range(1500):
            i = rnd.choice(OWN)
            text = list(i["name"])
            for _ in range(rnd.randint(1, 2)):
                p = rnd.randrange(len(text))
                text[p] = rnd.choice(["", "x", "e", "n", "o", "'", text[p] + "i"])
            key = match("".join(text), OWN)[0]
            self.assertIn(key, (i["key"], None), "".join(text))
            hits, total = hits + (key is not None), total + 1
        self.assertGreater(hits / total, 0.75)

    def test_foreign_islands_and_menus(self):
        for text in FOREIGN + ["ene See", "fene See", "lle Ausze", "", "©", "Sepat", "Sepat der", "Nova", "II", "x" * 400]:
            self.assertEqual(match(text, OWN), (None, False), text)

    def test_all_default_names(self):
        texts, assets = (REF / "rda/cfg/config/data/base/config" / p for p in ("gui/texts_german.xml", "export/assets.xml"))
        if not texts.exists():
            self.skipTest("no game data")
        import re
        text = dict(re.findall(r"<LineId>(-?\d+)</LineId>\s*<Text>([^<]*)</Text>", texts.read_text("utf-8")))
        lists = re.findall(r"<CityNames>(.*?)</CityNames>", assets.read_text("utf-8"), re.S)
        names = {text.get(n, "").strip() for part in lists for n in re.findall(r"<Name>(-?\d+)</Name>", part)}
        names |= {t for t in text.values() if t.startswith("Sepat de")}
        names = sorted(names - {""} | {i["name"] for i in OWN})
        self.assertGreater(len(names), 290)
        own = {i["name"]: i["key"] for i in OWN}
        for name in names:
            self.assertEqual(match(name, OWN)[0], own.get(name), name)
        for name in names:  # and every name is told apart from all others
            self.assertEqual(match(name, islands(*names)), (name, True), name)

    def test_similar_own_islands(self):
        own = islands("Argentum", "Argantum", "Nova", "Ostia Nova", "Insel 1", "Insel 2")
        for i in own:
            self.assertEqual(match(i["name"], own), (i["key"], True))
        for text in ("Argxntum", "Insel 3", "Insel", "Insel 12", "Ostia"):
            self.assertEqual(match(text, own), (None, False), text)
        self.assertEqual(match("Nova", islands("Nova", "Nova")), (None, False))
        self.assertEqual(match("Terra Nova", islands("Nova")), (None, False))

    def test_speed(self):
        own = islands(*[n for n in FOREIGN if n.startswith("Sepat")] * 2)
        start = time.perf_counter()
        for _ in range(20):
            match("x Sepat des sonnigen Obelisken Va", own)
        self.assertLess((time.perf_counter() - start) / 20, 0.05)


def strip_of(path):
    with Image.open(path) as image:
        return image.crop(island.strip_box(*image.size)).convert("L") if image.width > 1000 else None  # else only a detail


def drawn(text, font="adonis-regular.otf", scale=1.0, light=219, back=38, noise=8):
    """A strip as the game draws it at 1920x1080 (HUD size `scale`), with the island's icon and a noisy bar."""
    x0, y0, x1, y1 = island.STRIP
    big = Image.new("L", ((x1 - x0) * 4, (y1 - y0) * 4), 0)
    draw = ImageDraw.Draw(big)
    draw.ellipse([(o * scale - x0) * 4 for o in (82,)] + [5 * 4 * scale] + [(103 * scale - x0) * 4, 24 * 4 * scale], fill=230)
    draw.text(((118 * scale - x0) * 4, 21 * 4 * scale), text, font=ImageFont.truetype(str(FONTS / font), round(76 * scale)),
              fill=255, anchor="ls", stroke_width=1, stroke_fill=255)
    size = (x1 - x0, y1 - y0)
    strip = Image.new("L", size, back)
    for x in range(20, size[0], 57):  # light veins like in the marble of the bar
        ImageDraw.Draw(strip).line((x, 28, x + 25, 0), fill=back + 25)
    strip.paste(Image.new("L", size, light), (0, 0), big.resize(size, Image.LANCZOS))
    return ImageChops.add(strip, Image.effect_noise(size, noise), 1, -128)


class RealOcr(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ocr = Ocr()

    @classmethod
    def tearDownClass(cls):
        process = cls.ocr.process
        cls.ocr.close()
        assert process is None or process.poll() is not None

    def test_strip_position(self):
        self.assertEqual(island.strip_box(1920, 1080), (1040, 1, 1438, 29))
        self.assertEqual(island.strip_box(2560, 1080), (1360, 1, 1758, 29))  # wider: the bar stays in the middle

    @unittest.skipUnless(SHOTS.exists(), "no screenshots")
    def test_screenshots(self):
        own = islands("Cragmoor", "Salzschlick")
        seen = []
        for strip in filter(None, map(strip_of, sorted(SHOTS.glob("*.jpg")))):
            seen.append(match(self.ocr.read(strip), own)[0])
        self.assertEqual(seen, ["Cragmoor", "Salzschlick", "Salzschlick", None, "Cragmoor", "Cragmoor",
                                "Cragmoor",  # dimmed below the diplomacy screen
                                None])

    @unittest.skipUnless(FONTS.exists(), "no HUD fonts")
    def test_drawn_names(self):
        names = [i["name"] for i in OWN] + ["Offene See", "Sepat des Südens", "Sepat der Mündung", "Ma'at'zur", "Drüben",
                                            "Llanfairgwyndllbuidhebeag", "Sepat der rachdurstigen Mangusten"]
        misses = []
        for name in names:
            for font in ("adonis-regular.otf", "albertusnova-regular.otf", "heuristica-regular.ttf"):
                for options in ({}, {"light": 130, "back": 60}, {"scale": 0.85}, {"scale": 1.15}):
                    text = self.ocr.read(drawn(name, font, **options))
                    key = match(text, islands(*names))[0]
                    self.assertIn(key, (name, None), text)
                    if key is None:
                        misses.append((name, font, options, text))
        print(f"\ndrawn names: {len(misses)} of {len(names) * 12} not recognised", misses)
        self.assertLessEqual(len(misses), len(names) * 12 * 0.05)

    @unittest.skipUnless(FONTS.exists(), "no HUD fonts")
    def test_long_name_fits(self):
        font = ImageFont.truetype(str(FONTS / "adonis-regular.otf"), 19)
        for name in ("Sepat der rachdurstigen Mangusten", "Llanfairgwyndllbuidhebeag"):
            self.assertLess(118 + font.getlength(name), island.STRIP[2] - 40)

    def test_child_restarts(self):
        blank = Image.new("L", (398, 28), 40)
        self.assertIsNotNone(self.ocr.read(blank))
        first = self.ocr.process
        self.assertIs((self.ocr.read(blank), self.ocr.process)[1], first)  # one persistent child
        first.kill()
        first.wait(5)
        with self.assertLogs("island", "WARNING"):
            self.assertIsNone(self.ocr.read(blank))
        self.assertIsNone(self.ocr.read(blank))  # waits before the next try
        self.ocr._retry_at = 0
        self.assertIsNotNone(self.ocr.read(blank))
        self.assertNotEqual(self.ocr.process.pid, first.pid)

    def test_child_ends_with_a_killed_app(self):
        code = ("import island, time; from PIL import Image; o = island.Ocr(); o.read(Image.new('L', (398, 28)));"
                "print(o.process.pid, flush=True); time.sleep(60)")
        app = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, cwd=Path(island.__file__).parent,
                               creationflags=subprocess.CREATE_NO_WINDOW)
        handle = island.kernel32.OpenProcess(0x100000, False, int(app.stdout.readline()))  # SYNCHRONIZE
        self.assertTrue(handle)
        app.kill()  # no atexit, like a crash
        app.wait(5)
        app.stdout.close()
        waited = island.kernel32.WaitForSingleObject(island.w.HANDLE(handle), 5000)
        island.kernel32.CloseHandle(handle)
        self.assertEqual(waited, 0)


class Program(unittest.TestCase):
    def test_powershell_is_that_of_windows(self):
        """A bare name would be searched for in PATH, where other folders may come first."""
        ocr = Ocr()
        with mock.patch.object(island.subprocess, "Popen", side_effect=OSError("stop")) as popen, self.assertLogs("island", "WARNING"):
            ocr.read(Image.new("L", (398, 28)))
        program = Path(popen.call_args[0][0][0])
        self.assertTrue(program.is_absolute() and program.is_file(), program)
        self.assertEqual(program.name, "powershell.exe")


class FakeOcr:
    """Pictures are one-colour strips; `texts` says what is "written" on each colour."""

    def __init__(self, texts):
        self.texts, self.reads = texts, 0

    def read(self, strip):
        self.reads += 1
        return self.texts[strip.getpixel((0, 0))]

    def close(self):
        pass


class Watcher(unittest.TestCase):
    def setUp(self):
        self.calls, self.color, self.islands = [], 0, OWN
        self.log = mock.Mock(session=None)
        self.watcher = IslandWatcher(lambda: self.islands, self.calls.append, self.log)
        self.watcher.ocr = self.ocr = FakeOcr({0: "Silvanium", 60: "Capitolire", 120: "Offene See", 180: "Mistletown", 240: None})
        patch = mock.patch.object(island, "capture_strip", self.capture)
        patch.start()
        self.addCleanup(patch.stop)

    def capture(self):
        return None if self.color is None else Image.new("L", (398, 28), self.color)

    def step(self, color):
        self.color = color
        self.watcher.step()

    def test_switching(self):
        self.step(0)
        self.assertEqual(self.calls, [8644])  # exact: at once
        self.step(0)
        self.step(3)  # hardly different: no OCR
        self.assertEqual((self.calls, self.ocr.reads), ([8644], 1))
        self.step(60)
        self.assertEqual(self.calls, [8644])  # fuzzy: needs a second read
        self.step(60)
        self.assertEqual((self.calls, self.ocr.reads), ([8644, 9476], 3))
        self.step(120)  # sea
        self.step(None)  # covered or minimised
        self.step(240)  # OCR not available
        self.assertEqual(self.watcher.current, 9476)
        self.step(60)
        self.step(60)
        self.assertEqual(self.calls, [8644, 9476])  # still the same island

    def test_fuzzy_reads_must_be_consecutive(self):
        self.step(0)
        self.step(60)
        self.step(120)
        self.step(60)
        self.assertEqual(self.calls, [8644])

    def test_province(self):
        self.log.session = 3245
        self.step(180)  # Mistletown is in another province
        self.assertEqual(self.calls, [])
        self.log.session = 6627  # the log line comes later than the picture
        self.step(180)
        self.assertEqual((self.calls, self.ocr.reads), ([8386], 1))
        self.log.session = 37135  # world map
        self.step(0)
        self.assertEqual((self.calls, self.ocr.reads), ([8386], 1))

    def test_other_savegame(self):
        self.step(0)
        self.islands = []
        self.step(0)
        self.islands = OWN
        self.step(0)
        self.assertEqual(self.calls, [8644, 8644])

    def test_live_mod_and_pauses(self):
        clock = [1000.0]
        with mock.patch.object(island.time, "monotonic", lambda: clock[0]):
            def play(key, color, seconds):                      # the mod reports, whatever is on the screen
                for _ in range(seconds):
                    clock[0] += 1
                    self.watcher.tell(key)
                    self.step(color)

            def pause(color, seconds):                          # the mod is silent
                for _ in range(seconds):
                    clock[0] += 1
                    self.step(color)

            play(8644, 0, 5)
            self.assertEqual((self.calls, self.ocr.reads), ([8644], 0))
            pause(180, 5)
            self.assertEqual(self.calls, [8644, 8386])
            play(8644, 0, 5)
            pause(180, 5)                                       # the same picture as in the pause before
            self.assertEqual(self.calls, [8644, 8386, 8644, 8386])
            play(None, 0, 5)                                    # open sea: the last island stays
            self.assertEqual(self.watcher.current, 8386)

    def test_thread_survives_errors_and_stops(self):
        done = threading.Event()

        def fail(key):
            done.set()
            raise RuntimeError("test")

        self.watcher.on_change = fail
        with mock.patch.object(island, "POLL_S", 0.01), self.assertLogs("island", "ERROR"):
            self.watcher.start()
            self.assertTrue(done.wait(5))
            self.watcher.on_change = self.calls.append
            self.color = 180
            for _ in range(200):
                if self.calls:
                    break
                time.sleep(0.01)
            self.watcher.stop()
            self.watcher.join(5)
        self.assertEqual(self.calls, [8386])
        self.assertFalse(self.watcher.is_alive())


class Log(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.log = GameLog(self.folder)
        self.log.RESCAN_S = 0

    def write(self, start, *lines, end="\n"):
        """Append lines to the log of the game that was started at this unix time."""
        path = self.folder / time.strftime("Anno117_LOGFILE_PC_%Y-%m-%d-%H-%M-%S.log", time.localtime(start))
        with open(path, "ab") as file:
            for t, text in lines:
                head = "[SCRIPT][    DEBUG] " if text.startswith("[Lua") else "[SESSIO][   NOTICE] rdgs::"
                file.write(f"[{time.strftime('%H:%M:%S', time.gmtime(t))}.123][4212      ]{head}{text}{end}".encode())
        os.utime(path, (t, t))
        self.log.now = lambda: t
        return path

    def test_growing_and_rotation(self):
        self.log.poll()
        self.assertEqual((self.log.session, self.log.speed, self.log.paused, self.log.loaded), (None, None, False, None))
        t = 1797982620  # some full minute
        self.write(t, (t + 5, "Something: else"), (t + 60, "CMetaGameLoader::LoadCorporationFromBuffers: Load Corporation [Test [2] Ägy ]"),
                   (t + 61, "CPauseManager::RequestGameSpeed: Change GameSpeed: PauseFull"))
        self.log.poll()
        self.assertEqual(self.log.loaded, ("Test [2] Ägy", t + 60))
        self.assertTrue(self.log.paused)
        self.write(t, (t + 70, "CGameSessionManager::OnResumeSession: Resumed session 3245"),
                   (t + 71, "CPauseManager::RequestGameSpeed: Change GameSpeed: Normal"))
        self.write(t, (t + 80, "CGameSessionManager::OnResumeSession: Resumed session 66"), end="")  # half a line
        self.log.poll()
        self.assertEqual((self.log.session, self.log.speed, self.log.paused), (3245, "Normal", False))
        with open(self.log._path, "ab") as file:
            file.write(b"27\n")
        self.log.poll()
        self.assertEqual(self.log.session, 6627)
        self.write(t, (t + 90, "CAppLifecycleFlow::OnUnloadFinished: A game (if there was one running) has been unloaded"))
        self.log.poll()
        self.assertEqual((self.log.session, self.log.speed), (None, None))
        old = self.log._path
        new = t + 3600
        self.write(new, (new + 2, "CGameSessionManager::OnResumeSession: Resumed session 149679"))
        os.utime(old)  # the older file was written last: the name decides
        self.log.poll()
        self.assertEqual((self.log.session, self.log.loaded), (149679, ("Test [2] Ägy", t + 60)))
        old.unlink()  # nothing is kept open
        self.write(new, (new + 9, "CMetaGameLoader::LoadCorporationFromBuffers: Load Corporation [Neu]"))
        self.log.poll()
        self.assertEqual(self.log.loaded, ("Neu", new + 9))

    def test_figures_of_the_live_mod(self):
        got, t = [], int(time.time())
        self.log.on_figures = got.append
        head = "[Lua: Console] @live-stats-dashboard/live-stats-dashboard.lua(196): ANNODASH 1 "
        self.write(t, (t - 3600, head + "8644 3245 1000 1 1/1 [Alt] 2077:1:1:1:1:1:1;"),                        # from an hour ago
                   (t, head + "8644 3245 37000123 1 1/2 [Porto [1] Ägy] 2077:14:12:16.8:12:198:200;2085:0:0.25:1:1:-1:-1;"),
                   (t, head + "8644 3245 37000123 1 2/2 [Porto [1] Ägy] 2137:0.5:1:2:1:3:200;"),
                   (t, head + "9476 3245 37000500 0 2/2 [Rest] 2137:1:1:1:1:1:1;"),                             # first part is missing
                   (t, head + "9476 3245 37001000 0 1/1 [Rest] 2137:1:1;:;2077:2:2:2:2:2:2;"),      # damaged goods
                   (t, head + "9476 3245 37002000 0 1/1 [Rest] 2137:1:1:1:1:1"))                                # cut off
        self.log.poll()
        self.assertEqual([(m["key"], m["t"], m["current"], m["name"], m["goods"]) for m in got], [
            (8644, 37000123, True, "Porto [1] Ägy", {2077: [14, 12, 16.8, 12, 198, 200], 2085: [0, .25, 1, 1, -1, -1], 2137: [.5, 1, 2, 1, 3, 200]}),
            (9476, 37001000, False, "Rest", {2077: [2, 2, 2, 2, 2, 2]}), (9476, 37002000, False, "Rest", {})])

    def test_a_load_is_told_before_the_descriptions_that_follow_it(self):
        got, t = [], int(time.time())
        self.log.on_load, self.log.on_news = lambda: got.append("load"), lambda kind, fields: got.append(kind)
        head = "[Lua: Console] @live-stats-dashboard/live-stats-dashboard.lua(196): ANNODASH "
        self.write(t, (t - 60, "CMetaGameLoader::LoadCorporationFromBuffers: Load Corporation [Autosave 1]"), (t, head + "G 2137|data/x.png|Brot|"))
        self.log.poll()
        self.assertEqual(got, ["load", "G"])

    def test_descriptions_of_the_live_mod(self):
        got, t = [], int(time.time())
        self.log.on_news = lambda kind, fields: got.append((kind, *fields))
        head = "[Lua: Console] @live-stats-dashboard/live-stats-dashboard.lua(196): ANNODASH "
        self.write(t, (t - 3600, head + "G 2137|data/x.png|Brot|900201||Pech [1]|"), (t, head + "F 5472|60000|2129:1|2079:1|1|Schmiede|5473|600"))    # cut off
        self.log.poll()                                                     # an hour old, but still true
        self.assertEqual(got, [("G", "2137", "data/x.png", "Brot"), ("G", "900201", "", "Pech [1]"), ("F", "5472", "60000", "2129:1", "2079:1", "1", "Schmiede")])

    def test_numbers_no_game_has(self):
        """They would stay in the history and spoil it for good."""
        got, t = [], int(time.time())
        self.log.on_figures = got.append
        head = "[Lua: Console] @live-stats-dashboard/live-stats-dashboard.lua(196): ANNODASH 1 "
        many = "9" * 5000
        self.write(t, *[(t, f"{head}{line}") for line in (
            f"8644 3245 1000 1 1/1 [A] 2077:{'9' * 400}:1:1:1:1:1;2085:1:1:1:1:{'9' * 300}:1;2137:1:1:-2:1:1:1;{2 ** 63}:1:1:1:1:1:1;-5:1:1:1:1:1:1;0:1:1:1:1:1:1;{many}:1:1:1:1:1:1;2119:1:1:1:1:-1:-1;",
            f"{2 ** 63} 3245 1000 1 1/1 [A] 2077:1:1:1:1:1:1;", f"8644 {2 ** 63} 1000 1 1/1 [A] 2077:1:1:1:1:1:1;", f"8644 3245 {2 ** 63} 1 1/1 [A] 2077:1:1:1:1:1:1;",
            f"{many} 3245 1000 1 1/1 [A] 2077:1:1:1:1:1:1;", f"8644 3245 1000 1 {many}/{many} [A] 2077:1:1:1:1:1:1;")])
        self.log.poll()
        self.assertEqual([(m["key"], m["goods"]) for m in got], [(8644, {2085: [1, 1, 1, 1, 999_999_999, 1], 2119: [1, 1, 1, 1, -1, -1]})])

    def test_storage_without_a_limit(self):
        """A mod may give a depot the largest number there is. The good is shown all the same."""
        got, t = [], int(time.time())
        self.log.on_figures = got.append
        self.write(t, (t, "[Lua: Console] @live-stats-dashboard/live-stats-dashboard.lua(196): ANNODASH 1 8644 3245 1000 1 1/1 [A] 2137:4:2:4:2:50:2147483647;"))
        self.log.poll()
        self.assertEqual(got[0]["goods"], {2137: [4, 2, 4, 2, 50, 999_999_999]})

    def test_names_are_no_messages(self):
        """The game cuts long lines, so the end that a message needs may be missing."""
        got, t = [], int(time.time())
        self.log.on_news, self.log.on_figures = lambda kind, fields: got.append(kind), got.append
        head = "[Lua: Console] @live-stats-dashboard/live-stats-dashboard.lua(196): ANNODASH 1 8644 3245 1000 1 1/1 ["
        self.write(t, *[(t, head + name + "x" * 900) for name in (
            "ANNODASH F 5555|60000|2137:1||0|x|", "ANNODASH 1 8644 3245 1000 1 1/1 [A] 2077:1:1:1:1:1:1;", "Load Corporation [Foo]", "Resumed session 5", "Change GameSpeed: PauseFull",
            "rdgs::CMetaGameLoader::LoadCorporationFromBuffers: Load Corporation [Foo]", "OnUnloadFinished")],
            (t, "[Lua: Console] @other/mod.lua(1): rdgs::CGameSessionManager::OnResumeSession: Resumed session 7"),
            (t, "CChat::Message: ANNODASH F 5555|60000|2137:1||0|x|"))
        self.log.poll()
        self.assertEqual((got, self.log.loaded, self.log.session, self.log.speed), ([], None, None, None))

    def test_midnight_and_long_gaps(self):
        t = 1797981600 // 86400 * 86400 + 23 * 3600  # 23:00 UTC
        lines = [(t + 3600 * h, "Something: else") for h in range(30)]
        self.write(t, *lines, (t + 30 * 3600, "CMetaGameLoader::LoadCorporationFromBuffers: Load Corporation [Lang]"))
        self.log.poll()
        self.assertEqual(self.log.loaded, ("Lang", t + 30 * 3600))
        # first line a moment before the time in the file name, on the other side of midnight
        t = t + 3600 + 5 * 86400
        self.write(t, (t - 1, "CMetaGameLoader::LoadCorporationFromBuffers: Load Corporation [Rand]"))
        self.log.poll()
        self.assertEqual(self.log.loaded, ("Rand", t - 1))

    def test_night_without_a_line(self):
        for start, hours in ((22, 11.6), (22, 14), (1, 14), (1, 26), (12, 50)):
            with self.subTest(start=start, hours=hours):
                t, got = 1797984000 // 86400 * 86400 + start * 3600, []
                self.log = GameLog(self.folder)
                self.log.RESCAN_S, self.log.on_figures = 0, got.append
                self.write(t, (t + 1, "Something: else")).stat()
                self.log.poll()
                late = t + int(hours * 3600)
                self.write(t, (late, "CMetaGameLoader::LoadCorporationFromBuffers: Load Corporation [Morgen]"), (late + 1, "[Lua: Console] @live-stats-dashboard/live-stats-dashboard.lua(196): ANNODASH 1 8644 3245 1000 1 1/1 [A] 2077:1:1:1:1:1:1;"))
                self.log.poll()
                self.assertEqual((self.log.loaded, len(got)), (("Morgen", late), 1))
                again = GameLog(self.folder)                                    # the dashboard is started again
                again.now, again.on_figures = self.log.now, got.append
                again.poll()
                self.assertEqual(again._last, late + 1)
                for file in self.folder.glob("*.log"):
                    file.unlink()

    def test_missing_folder(self):
        log = GameLog(self.folder / "nothing")
        log.poll()
        self.assertIsNone(log.session)

    @unittest.skipUnless(island.LOG_DIR.exists(), "no game logs")
    def test_real_logs(self):
        """Every real file on its own (read only); the values must be the last ones in the file."""
        import re
        paths = [p for p in sorted(island.LOG_DIR.glob("*.log"))]
        loads = 0
        for path in paths:
            log = GameLog(path.parent)
            with mock.patch.object(Path, "glob", lambda self, pattern, path=path: iter([path])):
                log.poll()
            text = path.read_bytes().decode("utf-8", "replace")
            after = text.rsplit("OnUnloadFinished", 1)[-1]
            sessions = re.findall(r"Resumed session (\d+)", after)
            speeds = re.findall(r"Change GameSpeed: (\w+)", after)
            names = re.findall(r"Load Corporation \[(.*)\]", text)
            if path != paths[-1]:  # the newest one may be growing right now
                self.assertEqual(log.session, int(sessions[-1]) if sessions else None, path.name)
                self.assertEqual(log.speed, speeds[-1] if speeds else None, path.name)
            self.assertEqual(log.loaded and log.loaded[0], names[-1].strip() if names else None, path.name)
            if log.loaded:
                loads += 1
                start = time.mktime(time.strptime(path.stem[-19:], "%Y-%m-%d-%H-%M-%S"))
                self.assertTrue(start <= log.loaded[1] <= path.stat().st_mtime + 60, path.name)
        print(f"\nreal logs: {len(paths)} files, {loads} with a load")


class Running(unittest.TestCase):
    def test_cheap(self):
        start = time.perf_counter()
        result = [island.anno_running() for _ in range(5)]
        self.assertLess((time.perf_counter() - start) / 5, 0.1)
        self.assertIsInstance(result[0], bool)
        with mock.patch.object(island, "_find_window", return_value=None):  # game without a window yet
            start = time.perf_counter()
            self.assertEqual(island.anno_running(), result[0])
            print(f"\nanno_running: {result[0]}, process list {(time.perf_counter() - start) * 1000:.1f} ms")


if __name__ == "__main__":
    unittest.main()
