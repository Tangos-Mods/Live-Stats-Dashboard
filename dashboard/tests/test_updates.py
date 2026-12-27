"""Updates: the real launcher with a small stand-in for the dashboard, against releases on a server of this test. Nothing goes to the internet."""
import hashlib, http.server, importlib.util, json, os, shutil, subprocess, sys, tempfile, threading, time, unittest, zipfile
from pathlib import Path
from unittest import mock

HOME = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOME))

import mods
import updates

_spec = importlib.util.spec_from_file_location("build", HOME.parent / "tools/build.py")
build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build)

# takes the place of pythonw.exe: notes how it was started, and ends
STAND_IN = r"""using System; using System.IO;
static class P { static void Main(string[] a) {
    File.AppendAllText(Path.Combine(Environment.GetEnvironmentVariable("LOCALAPPDATA"), "started.txt"),
        Environment.GetEnvironmentVariable("LIVE_STATS_EXE") + "|" + Environment.GetEnvironmentVariable("LIVE_STATS_UPDATED") + "|" + string.Join("|", a) + "\n"); } }"""

# a dashboard that starts an update and is then ended by the new one, as launcher.cs does it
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


class Releases(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.server.gate and self.path == "/new.exe":
            self.server.asked.set()
            self.server.gate.wait(20)
        body = self.server.files.get(self.path)
        self.send_response(200 if body is not None else 404)
        self.send_header("Content-Length", str(len(body or b"")))
        self.end_headers()
        self.wfile.write(body or b"")

    def log_message(self, *args):
        pass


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
        with zipfile.ZipFile(cls.built / "payload.zip", "w") as z:
            z.write(cls.built / "pythonw.exe", "runtime/pythonw.exe")
            z.writestr("app/dashboard.pyw", "")
        for version in "1.2.0", "1.3.0":
            build.launcher(version, cls.built / "payload.zip", cls.built / f"{version}.exe", cls.base + "/latest")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.built, ignore_errors=True)

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        (self.folder / "desk top").mkdir()
        (self.folder / "local").mkdir()
        self.program = self.folder / "desk top" / "My Dashboard.exe"        # people rename it
        shutil.copy(self.built / "1.2.0.exe", self.program)
        self.server.gate, self.server.asked = None, threading.Event()
        patch = mock.patch.dict(os.environ, LOCALAPPDATA=str(self.folder / "local"))
        patch.start()
        self.addCleanup(patch.stop)
        self.publish()

    def publish(self, tag="v1.3.0", program=None, name="Live-Stats-Dashboard.exe", digest=None):
        program = program or (self.built / "1.3.0.exe").read_bytes()
        digest = digest or "sha256:" + hashlib.sha256(program).hexdigest()
        self.server.files = {"/new.exe": program, "/latest": json.dumps({"tag_name": tag, "assets": [
            {"name": "live-stats-dashboard-tango-1.2.0.zip", "browser_download_url": self.base + "/mod.zip", "digest": "sha256:00"},
            {"name": name, "browser_download_url": self.base + "/new.exe", "digest": digest}]}).encode()}

    def run_program(self, *arguments):
        return subprocess.run([self.program, *arguments], capture_output=True, text=True, timeout=30)

    def started(self, seconds=15):
        """How the stand-ins were started: (EXE, version, arguments) of each. self.after_update: does the last one know that it is an update?"""
        file, end = self.folder / "local/started.txt", time.monotonic() + seconds
        while not file.exists() and time.monotonic() < end:
            time.sleep(0.1)
        lines = [line.split("|") for line in file.read_text().splitlines()] if file.exists() else []
        self.after_update = bool(lines) and lines[-1][1] == "1"
        return [(exe, Path(script).parent.parent.name.split("-")[0], rest) for exe, _, script, *rest in lines]

    def left(self):
        """What lies next to the program, once a program that was just started has tidied up."""
        end = time.monotonic() + 8
        while len(names := sorted(p.name for p in self.program.parent.iterdir())) > 1 and time.monotonic() < end:
            time.sleep(0.1)
        return names

    # ---------------------------------------------------------------- the launcher

    def test_check(self):
        for tag, answer in (("v1.3.0", "1.3.0"), ("v1.10.0", "1.10.0"), ("v1.2.0", ""), ("v1.1.9", "")):
            with self.subTest(tag):
                self.publish(tag)
                run = self.run_program("--check")
                self.assertEqual((run.returncode, run.stdout, run.stderr), (0, answer, ""))
        for unusable in {"name": "Other.exe"}, {"digest": "md5:00"}:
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

    def test_update(self):
        run = self.run_program("--update", str(os.getpid()), "--data", "a b")
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        self.assertEqual(self.started(), [(str(self.program), "1.3.0", ["--data", "a b"])])
        self.assertTrue(self.after_update)
        self.assertEqual(self.program.read_bytes(), (self.built / "1.3.0.exe").read_bytes())
        self.assertEqual(self.left(), [self.program.name])

    def test_update_removes_the_unpacked_old_program(self):
        old = self.folder / "local/Live Stats Dashboard/program/1.2.0-0/app"
        old.mkdir(parents=True)
        run = subprocess.run([self.program, "--update", str(os.getpid())], cwd=old, timeout=30)      # as the old dashboard does it
        self.assertEqual((run.returncode, len(self.started())), (0, 1))
        self.assertFalse(old.exists())

    def test_update_that_is_refused(self):
        """The old program stays as it was, nothing is started and nothing is left behind."""
        garbage = b"no program"
        for name, change, process in (("wrong checksum", {"digest": "sha256:" + "0" * 64}, os.getpid()), ("does not start", {"program": garbage}, os.getpid()),
                                      ("dashboard was closed", {}, 2_000_000_000), ("closed, nothing to load", {"tag": "v1.2.0"}, 2_000_000_000)):
            with self.subTest(name):
                self.publish(**change)
                run = self.run_program("--update", str(process))
                self.assertEqual(run.returncode, 1)
                self.assertTrue(run.stderr.strip())
                self.assertEqual(self.program.read_bytes(), (self.built / "1.2.0.exe").read_bytes())
                self.assertEqual([p.name for p in self.program.parent.iterdir()], [self.program.name])
                self.assertEqual(self.started(0), [])

    def test_leftovers_of_an_update_are_removed(self):
        for end in ".update-new", ".update-old":
            Path(str(self.program) + end).write_text("x")
        mine = self.program.with_name("My Dashboard.exe.old")               # not ours
        mine.write_text("x")
        self.assertEqual(self.run_program().returncode, 0)
        self.assertEqual((len(self.started()), self.after_update), (1, False))
        self.assertEqual(sorted(p.name for p in self.program.parent.iterdir()), [self.program.name, mine.name])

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

    def test_dashboard_without_news(self):
        self.publish("v1.2.0")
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

    @mock.patch.object(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)
    @mock.patch.object(updates, "TAKES_OVER_S", 0.2)
    def test_second_attempt_after_the_new_program_did_not_take_over(self):
        """It is in place by then: it only has to be started again."""
        news = updates.Updates(str(self.program), ["--port", "1"])
        news._look()
        for attempt in 1, 2:
            news.start()
            self.wait(lambda: news.step == "failed")
            self.wait(lambda: len(self.started()) == attempt)
        self.assertEqual(self.started(), [(str(self.program), "1.3.0", ["--port", "1"])] * 2)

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
        self.server.files["/new.exe"] = b"cut off"
        self.server.gate.set()
        with self.assertLogs("updates", "WARNING"):
            self.wait(lambda: news.step == "failed")
        self.assertEqual(news.state()["version"], "1.3.0")
        self.assertEqual(self.program.read_bytes(), (self.built / "1.2.0.exe").read_bytes())

    def test_new_program_outlives_the_old_dashboard(self):
        """What a dashboard starts ends with it, see tame(). Not so its successor."""
        self.server.gate = threading.Event()
        old = subprocess.Popen([sys.executable, "-c", TAMED.format(home=str(HOME), program=str(self.program))], creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(old.wait, 10)
        self.addCleanup(old.kill)
        self.assertTrue(self.server.asked.wait(15))
        self.server.gate.set()
        self.assertEqual(self.started(), [(str(self.program), "1.3.0", ["--port", "1"])])

    def test_no_update_after_the_dashboard_was_closed(self):
        self.server.gate = threading.Event()
        old = subprocess.Popen([sys.executable, "-c", TAMED.format(home=str(HOME), program=str(self.program))], creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertTrue(self.server.asked.wait(15))
        old.kill()
        old.wait(10)
        self.server.gate.set()
        self.assertEqual(self.started(3), [])
        self.assertEqual(self.left(), [self.program.name])
        self.assertEqual(self.program.read_bytes(), (self.built / "1.2.0.exe").read_bytes())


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
