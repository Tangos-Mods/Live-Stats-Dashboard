"""Updates: the real launcher with a small stand-in for the dashboard, against releases on a server of this test. Nothing goes to the internet."""
import ctypes, hashlib, http.server, importlib.util, io, json, os, shutil, subprocess, sys, tempfile, threading, time, unittest, zipfile
from ctypes import wintypes
from pathlib import Path
from unittest import mock

HOME = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOME))

import mods
import updates

_spec = importlib.util.spec_from_file_location("build", HOME.parent / "tools/build.py")
build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build)

# takes the place of pythonw.exe: notes how it was started, and ends, or waits like a dashboard that is shown
STAND_IN = r"""using System; using System.IO; using System.Linq; using System.Reflection; using System.Threading;
static class P { static void Main(string[] a) {
    string folder = Path.GetDirectoryName(Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location));
    Func<string, string> env = name => Environment.GetEnvironmentVariable(name);
    File.AppendAllText(Path.Combine(env("LOCALAPPDATA"), "started.txt"), string.Join("|", new[] { env("LIVE_STATS_EXE"), env("LIVE_STATS_UPDATED"),
        env("LIVE_STATS_UPDATE_FAILED"), a[0] == Path.Combine(folder, "app", "dashboard.pyw") ? File.ReadAllText(Path.Combine(folder, "app", "version.txt")) : "?" }.Concat(a.Skip(1))) + "\n");
    if (a.Contains("--wait")) Thread.Sleep(60000); } }"""

# a dashboard that starts an update and is then ended by it
TAMED = """import importlib.machinery, importlib.util, sys, time
sys.path.insert(0, {home!r})
loader = importlib.machinery.SourceFileLoader("dashboard", {home!r} + "/dashboard.pyw")
dashboard = importlib.util.module_from_spec(importlib.util.spec_from_loader("dashboard", loader))
loader.exec_module(dashboard)
dashboard.tame()
news = dashboard.updates.Updates({program!r}, ["--port", "1"])
news.version, news.step = "1.3.0", "new"
news.start()
time.sleep(60)"""

user32 = ctypes.WinDLL("user32")
user32.FindWindowW.restype, user32.FindWindowW.argtypes = wintypes.HWND, (wintypes.LPCWSTR, wintypes.LPCWSTR)
user32.GetWindowThreadProcessId.argtypes = wintypes.HWND, wintypes.LPDWORD
user32.GetDlgItemTextW.argtypes = wintypes.HWND, ctypes.c_int, wintypes.LPWSTR, ctypes.c_int
user32.PostMessageW.argtypes = wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM


class Releases(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.server.gate and self.path == "/new.zip":
            self.server.asked.set()
            self.server.gate.wait(20)
        body = self.server.files.get(self.path)
        self.send_response(200 if body is not None else 404)
        self.send_header("Content-Length", str(len(body or b"")))
        self.end_headers()
        self.wfile.write(body or b"")

    def log_message(self, *args):
        pass


def zipped(files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for name, content in files.items():
            z.writestr(name, content)
    return data.getvalue()


@unittest.skipUnless(build.COMPILER.is_file(), "no C# compiler")
class UpdateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Releases)
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        cls.built = Path(tempfile.mkdtemp())
        (cls.built / "stand_in.cs").write_text(STAND_IN)
        subprocess.run([build.COMPILER, "/nologo", "/target:winexe", f"/out:{cls.built / 'pythonw.exe'}", cls.built / "stand_in.cs"], check=True)
        cls.releases = {}
        for version in "1.2.1", "1.3.0":
            build.launcher(version, cls.built / f"{version}.exe", cls.base + "/latest")
            cls.releases[version] = {"Live-Stats-Dashboard/" + name: data for name, data in {
                "Live-Stats-Dashboard.exe": (cls.built / f"{version}.exe").read_bytes(), "LICENSE.txt": version.encode(), "runtime/pythonw.exe": (cls.built / "pythonw.exe").read_bytes(),
                "app/dashboard.pyw": b"", "app/version.txt": version.encode(), f"app/web/only {version}.txt": b""}.items()}

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.built, ignore_errors=True)

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        (self.folder / "local").mkdir()
        self.home = self.folder / "desk top" / "My Dashboard"
        self.unpack(self.home, "1.2.1")
        self.program = self.home / "My Dashboard.exe"                       # people rename it
        (self.home / "Live-Stats-Dashboard.exe").rename(self.program)
        (self.home / "notes.txt").write_text("not ours")
        self.server.gate, self.server.asked = None, threading.Event()
        patch = mock.patch.dict(os.environ, LOCALAPPDATA=str(self.folder / "local"))
        patch.start()
        self.addCleanup(patch.stop)
        self.publish()

    def unpack(self, target, version):
        for name, data in self.releases[version].items():
            file = target / name.split("/", 1)[1]
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)

    def publish(self, tag="v1.3.0", files=None, name="Live-Stats-Dashboard.zip", digest=None, data=None):
        data = data or zipped(files or self.releases["1.3.0"])
        digest = digest or "sha256:" + hashlib.sha256(data).hexdigest()
        self.server.files = {"/new.zip": data, "/latest": json.dumps({"tag_name": tag, "assets": [
            {"name": "live-stats-dashboard-tango-1.2.0.zip", "browser_download_url": self.base + "/mod.zip", "digest": "sha256:00"},
            {"name": name, "browser_download_url": self.base + "/new.zip", "digest": digest}]}).encode()}

    def run_program(self, *arguments):
        return subprocess.run([self.program, *arguments], capture_output=True, text=True, timeout=40)

    def running(self, program=None, *arguments):
        """A dashboard that is shown: one of the stand-ins, or if no program is given, some other process."""
        process = subprocess.Popen([program, program.parent.parent / "app/dashboard.pyw", *arguments, "--wait"] if program else [sys.executable, "-c", "import time; time.sleep(60)"],
                                   creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(process.wait, 10)
        self.addCleanup(process.kill)
        if program:
            self.started()
            (self.folder / "local/started.txt").unlink()
        return process

    def started(self, seconds=15):
        """How the stand-ins were started: (EXE, version, arguments) of each. self.after_update, self.failure: what the last one was told."""
        file, end = self.folder / "local/started.txt", time.monotonic() + seconds
        while not (file.exists() and file.read_text().endswith("\n")) and time.monotonic() < end:
            time.sleep(0.1)
        lines = [line.split("|") for line in file.read_text().splitlines()] if file.exists() else []
        self.after_update, self.failure = (lines[-1][1] == "1", lines[-1][2]) if lines else (False, "")
        return [(exe, version, rest) for exe, _, _, version, *rest in lines]

    def content(self):
        return {p.relative_to(self.home).as_posix(): p.read_bytes() for p in self.home.rglob("*") if p.is_file()}

    def expected(self, version):
        """What the folder holds with this version: nothing else of ours, and what is not ours."""
        files = {name.split("/", 1)[1]: data for name, data in self.releases[version].items()}
        files[self.program.name] = files.pop("Live-Stats-Dashboard.exe")
        return {**files, "notes.txt": b"not ours"}

    def assertHolds(self, version, seconds=10):
        """The program that was just started tidies up, so it may take a moment."""
        end = time.monotonic() + seconds
        while (self.content() != self.expected(version) or len(list(self.home.iterdir())) > 5) and time.monotonic() < end:
            time.sleep(0.1)
        self.assertEqual({k: len(v) for k, v in self.content().items()}, {k: len(v) for k, v in self.expected(version).items()})
        self.assertEqual(self.content(), self.expected(version))
        self.assertEqual(len(list(self.home.iterdir())), 5)

    # ---------------------------------------------------------------- starting

    def test_start(self):
        arguments = ["--data", "a b", "", 'x"y', "c:\\d e\\", "\\\\", 'a\\"b']
        self.assertEqual(self.run_program(*arguments).returncode, 0)
        self.assertEqual(self.started(), [(str(self.program), "1.2.1", arguments)])
        self.assertEqual((self.after_update, self.failure), (False, ""))
        self.assertHolds("1.2.1")

    def test_program_without_its_files(self):
        """Started from within the ZIP, or put on the desktop alone."""
        alone = self.folder / "alone.exe"
        shutil.copy(self.program, alone)
        process = subprocess.Popen([alone])
        self.addCleanup(process.kill)
        window, owner, text, end = None, wintypes.DWORD(), ctypes.create_unicode_buffer(500), time.monotonic() + 15
        while not text.value and time.monotonic() < end:
            time.sleep(0.05)
            window = user32.FindWindowW("#32770", "Live Stats Dashboard (Tango)")
            user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
            if owner.value == process.pid:
                user32.GetDlgItemTextW(window, 0xFFFF, text, len(text))     # the text of a message box
        user32.PostMessageW(window, 0x10, 0, 0)                             # WM_CLOSE
        self.assertRegex(text.value, "Entpacke|Extract")
        self.assertEqual(process.wait(10), 1)
        self.assertEqual([p.name for p in self.folder.iterdir() if p.is_file()], ["alone.exe"])

    def test_dashboards_of_other_folders_make_way(self):
        """Up to 1.2.0 the program unpacked itself into the user's profile. That is no longer needed."""
        former = self.folder / "local/Live Stats Dashboard/program"
        others = [former / "1.2.0-0a1b2c3d", former / "1.1.0-00000000", self.folder / "another copy"]
        for other in others:
            self.unpack(other, "1.2.1")
        foreign = self.folder / "foreign/runtime/pythonw.exe"               # some other program with a Python of its own
        foreign.parent.mkdir(parents=True)
        shutil.copy(self.built / "pythonw.exe", foreign)
        history = former.parent / "history.db"
        history.write_text("figures")
        ours = [self.running(other / "runtime/pythonw.exe") for other in others[::2]]
        same, stranger = self.running(self.home / "runtime/pythonw.exe"), subprocess.Popen([foreign, "x", "--wait"])
        self.addCleanup(stranger.wait, 10)
        self.addCleanup(stranger.kill)
        self.started()
        (self.folder / "local/started.txt").unlink()
        self.assertEqual(self.run_program().returncode, 0)
        self.assertEqual([p.wait(5) for p in ours], [0, 0])
        self.assertEqual((same.poll(), stranger.poll()), (None, None))
        self.assertEqual(len(self.started()), 1)
        self.assertFalse(former.exists())
        self.assertEqual((history.read_text(), others[2].is_dir()), ("figures", True))

    def test_leftovers_are_removed(self):
        for name in "update-new", "update-old":
            (self.home / name / "app").mkdir(parents=True)
            (self.home / name / "app/x.txt").write_text("x")
            self.assertEqual(self.run_program().returncode, 0)
            self.assertHolds("1.2.1")
        (self.home / "update-new.zip").write_text("x")
        self.assertEqual(self.run_program().returncode, 0)
        self.assertHolds("1.2.1")

    def test_update_that_was_cut_short(self):
        """The PC was switched off in the middle of it: the next start brings back the old version."""
        parts = "app", "LICENSE.txt", "runtime"
        for gone, came in (0, 0), (1, 0), (1, 1), (2, 1), (3, 2), (3, 3):
            with self.subTest(gone=gone, came=came):
                shutil.rmtree(self.home / "update-new", ignore_errors=True)
                self.unpack(self.home / "update-new/Live-Stats-Dashboard", "1.3.0")
                (self.home / "update-old").mkdir()
                for i, part in enumerate(parts):
                    if i < gone:
                        (self.home / part).rename(self.home / "update-old" / part)
                    if i < came:
                        (self.home / "update-new/Live-Stats-Dashboard" / part).rename(self.home / part)
                self.assertEqual(self.run_program().returncode, 0)
                self.assertHolds("1.2.1")

    # ---------------------------------------------------------------- looking for a release

    def test_check(self):
        for tag, answer in (("v1.3.0", "1.3.0"), ("v1.10.0", "1.10.0"), ("v1.2.1", ""), ("v1.1.9", "")):
            with self.subTest(tag):
                self.publish(tag)
                run = self.run_program("--check")
                self.assertEqual((run.returncode, run.stdout, run.stderr), (0, answer, ""))
        for unusable in {"name": "Other.zip"}, {"digest": "md5:00"}:
            with self.subTest(unusable):
                self.publish(**unusable)
                self.assertEqual(self.run_program("--check").stdout, "")
        self.assertEqual(self.started(0), [])

    def test_check_without_an_answer(self):
        for files in {}, {"/latest": b"<html>"}, {"/latest": b"{}"}:
            with self.subTest(files):
                self.server.files = files
                run = self.run_program("--check")
                self.assertEqual((run.returncode, run.stdout), (1, ""))
                self.assertTrue(run.stderr.strip())

    # ---------------------------------------------------------------- updating

    def test_update(self):
        old = self.running(self.home / "runtime/pythonw.exe")
        run = subprocess.run([self.program, "--update", str(old.pid), "--data", "a b"], capture_output=True, text=True, timeout=40, cwd=self.home / "app")
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertEqual(old.poll(), 0)
        self.assertEqual(self.started(), [(str(self.program), "1.3.0", ["--data", "a b"])])
        self.assertEqual((self.after_update, self.failure), (True, ""))
        self.assertHolds("1.3.0")

    def test_update_that_is_refused(self):
        """The dashboard goes on, the old program stays as it was, nothing is started and nothing is left behind."""
        incomplete = {name: data for name, data in self.releases["1.3.0"].items() if "pythonw" not in name}
        outside = {**self.releases["1.3.0"], "../../outside.txt": b"x"}
        for name, change in (("wrong checksum", {"digest": "sha256:" + "0" * 64}), ("no ZIP", {"data": b"garbage"}), ("incomplete", {"files": incomplete}),
                             ("other folder", {"files": outside}), ("nothing newer", {"tag": "v1.2.1"}), ("closed", None)):
            with self.subTest(name):
                self.publish(**change or {})
                old = self.running()
                if change is None:
                    old.kill()
                    old.wait()
                run = self.run_program("--update", str(old.pid))
                self.assertEqual(run.returncode, 1)
                self.assertTrue(run.stderr.strip())
                self.assertEqual(old.poll(), None if change is not None else 1)
                self.assertHolds("1.2.1", 0)
                self.assertEqual(self.started(0), [])
        self.assertEqual([p.name for p in self.home.parent.iterdir()], [self.home.name])

    def test_update_that_fails_at_the_end(self):
        """The old dashboard is closed by then, so it is started again and says so."""
        garbage = {**self.releases["1.3.0"], "Live-Stats-Dashboard/Live-Stats-Dashboard.exe": b"no program"}
        for name, files in ("new program does not start", garbage), ("a file is in use", None):
            with self.subTest(name):
                self.publish(files=files)
                old = self.running()
                with open(self.home / "runtime/pythonw.exe", "rb") if not files else io.BytesIO():      # open() lets nobody rename it
                    run = self.run_program("--update", str(old.pid), "--port", "1")
                self.assertEqual((run.returncode, old.poll()), (1, 0))
                self.assertEqual(self.started(), [(str(self.program), "1.2.1", ["--port", "1"])])
                self.assertTrue(self.after_update and self.failure)
                self.assertHolds("1.2.1")
                (self.folder / "local/started.txt").unlink()

    def test_only_one_update_at_a_time(self):
        self.server.gate, old = threading.Event(), self.running()
        first = subprocess.Popen([self.program, "--update", str(old.pid)])
        self.addCleanup(first.wait, 10)
        self.assertTrue(self.server.asked.wait(15))
        self.assertEqual(self.run_program("--update", str(old.pid)).returncode, 1)
        self.assertEqual(self.run_program("--meanwhile").returncode, 0)     # a start in between does not disturb it
        self.assertEqual(self.started(), [(str(self.program), "1.2.1", ["--meanwhile"])])
        (self.folder / "local/started.txt").unlink()
        self.server.gate.set()
        self.assertEqual(self.started(), [(str(self.program), "1.3.0", [])])
        self.assertHolds("1.3.0")

    # ---------------------------------------------------------------- the dashboard

    def wait(self, condition, seconds=15):
        end = time.monotonic() + seconds
        while not condition() and time.monotonic() < end:
            time.sleep(0.05)
        self.assertTrue(condition())

    def test_dashboard_offers_the_update(self):
        told = []
        news = updates.Updates(str(self.program), changed=lambda: told.append(news.state()))
        self.assertIsNone(news.state())
        news.look()
        self.wait(lambda: told)
        self.assertEqual(told, [{"version": "1.3.0", "step": "new", "page": updates.PAGE}])

    def test_dashboard_that_was_started_again_after_a_failed_update(self):
        with self.assertLogs("updates", "WARNING") as logs:
            news = updates.Updates(str(self.program), failure="disk full")
        self.assertIn("disk full", logs.output[0])
        news._look()
        self.assertEqual(news.state(), {"version": "1.3.0", "step": "failed", "page": updates.PAGE})

    def test_dashboard_without_news(self):
        self.publish("v1.2.1")
        quiet = updates.Updates(str(self.program))
        quiet._look()
        self.assertIsNone(quiet.state())
        quiet.start()                                                       # nothing to start
        self.assertIsNone(quiet.state())
        for program in None, str(self.folder / "deleted.exe"):
            news = updates.Updates(program)
            news.look()
            time.sleep(0.3)
            self.assertIsNone(news.state())

    @mock.patch.object(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)               # only tame() allows it, and this test has not been tamed
    def test_dashboard_reports_a_failed_update(self):
        news, told = updates.Updates(str(self.program)), []
        news._look()
        news.changed = lambda: told.append(news.step)
        self.server.gate = threading.Event()
        news.start()
        self.wait(self.server.asked.is_set)
        news.start()                                                        # a second click
        self.assertEqual(told, ["loading"])
        self.server.files["/new.zip"] = b"cut off"
        self.server.gate.set()
        with self.assertLogs("updates", "WARNING"):
            self.wait(lambda: news.step == "failed")
        self.assertEqual(news.state()["version"], "1.3.0")
        self.assertHolds("1.2.1")

    def tamed(self):
        self.server.gate = threading.Event()
        old = subprocess.Popen([sys.executable, "-c", TAMED.format(home=str(HOME), program=str(self.program))], creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(old.wait, 10)
        self.addCleanup(old.kill)
        self.assertTrue(self.server.asked.wait(15))
        return old

    def test_update_outlives_the_old_dashboard(self):
        """What a dashboard starts ends with it, see tame(). Not so its successor."""
        old = self.tamed()
        self.server.gate.set()
        self.assertEqual(self.started(), [(str(self.program), "1.3.0", ["--port", "1"])])
        self.assertEqual(old.wait(5), 0)
        self.assertHolds("1.3.0")

    def test_no_update_after_the_dashboard_was_closed(self):
        old = self.tamed()
        old.kill()
        old.wait(10)
        self.server.gate.set()
        self.assertEqual(self.started(3), [])
        self.assertHolds("1.2.1")


class OldModTest(unittest.TestCase):
    def test_mod_that_is_too_old(self):
        for loaded, old in ((["x@0.1.0", "live-stats-dashboard-tango@1.0.0"], "1.0.0"), (["live-stats-dashboard-tango@1.2.0"], None),
                            (["live-stats-dashboard-tango@1.10.0"], None), (["my-live-stats-dashboard-tango@1.0.0"], None), ([], None)):
            self.assertEqual(mods.outdated(loaded), old, loaded)

    def test_the_mod_of_this_release_is_new_enough(self):
        info = json.loads((HOME.parent / "mod/live-stats-dashboard-tango/modinfo.json").read_text("utf-8"))
        self.assertIsNone(mods.outdated([f"{info['ModID']}@{info['Version']}"]))


if __name__ == "__main__":
    unittest.main()
