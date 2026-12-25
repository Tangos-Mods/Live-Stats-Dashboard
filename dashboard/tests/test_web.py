"""The page against the mock server: files, answers in the shape of the contract, and the real page in a headless browser."""
import json, os, re, shutil, subprocess, tempfile, threading, unittest, urllib.request
from pathlib import Path

from tests import mock_server

WEB = mock_server.WEB
GOOD = {"id", "name", "icon", "prod", "prod_max", "cons", "cons_max", "balance", "imports", "sold", "stock", "capacity", "shortage", "spark"}
REF = GOOD - {"sold", "stock", "capacity", "spark"}
BROWSERS = [Path(os.environ.get(root, "")) / path for root in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData")
            for path in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe")]
BROWSER = next((b for b in BROWSERS if b.is_file()), None)


class WebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = mock_server.serve(0, stream=False)
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def get(self, path, scenario):
        request = urllib.request.Request(self.base + path, headers={"Referer": f"{self.base}/?scenario={scenario}"})
        return json.load(urllib.request.urlopen(request, timeout=10))

    # ---------------------------------------------------------------- files

    def test_files_are_complete_and_local(self):
        html, js, css = ((WEB / n).read_text(encoding="utf-8") for n in ("index.html", "app.js", "style.css"))
        for text in (html, js, css):
            self.assertEqual(set(re.findall(r"https?://[^'\"\s)]+", text)) - {"http://www.w3.org/2000/svg"}, set())
        for name in re.findall(r'(?:href|src)="([\w./-]+)"', html) + re.findall(r"url\(([\w./-]+)\)", css):
            self.assertTrue((WEB / name).is_file() or name.startswith(("fonts/", "icons/")), name)   # font and icons come from the game
        self.assertNotRegex(js, r"innerHTML|outerHTML|insertAdjacentHTML|\beval\(")      # names from the game are data
        symbols = set(re.findall(r'<symbol id="(\w+)"', html))
        used = set(re.findall(r"sym\('(\w+)'\)|tile\('(\w+)'|head\('(\w+)'", js))
        self.assertEqual({name for group in used for name in group if name} - symbols, set())

    # ---------------------------------------------------------------- mock answers

    def test_answers_have_the_shape_of_the_contract(self):
        for scenario in mock_server.SCENARIOS:
            if scenario == "error":
                continue
            with self.subTest(scenario):
                state = self.get("/api/state?island=auto", scenario)
                self.assertEqual(set(state), {"status", "current", "islands", "island"})
                self.assertEqual(set(state["status"]), {"game", "paused", "live", "live_age", "save_age", "play", "lang"})
                for island in state["islands"]:
                    self.assertEqual(set(island), {"key", "name", "province", "shortages"})
                if not state["island"]:
                    continue
                self.assertEqual(set(state["island"]), {"key", "name", "province", "source", "goods"})
                for good in state["island"]["goods"]:
                    self.assertEqual(set(good), GOOD)
                    self.assertLessEqual(len(good["spark"]), 30)
        for span in ("15m", "30m", "1h", "4h", "all"):
            answer = self.get(f"/api/good?island=8644&good=2137&range={span}", "live")
            curve = answer["curve"]
            self.assertEqual({len(curve[k]) for k in ("prod", "cons", "imports")}, {len(curve["t"])})
            self.assertEqual(len(curve["stock"]), len(curve["stock_t"]))
            self.assertEqual(set(answer["chain"]["node"]["good"]), REF)

    # ---------------------------------------------------------------- the page itself

    def page(self, scenario, fragment="", ms=1500):
        """Text and HTML of the page after its scripts ran. Fails on any console output."""
        profile = tempfile.mkdtemp(prefix="anno-web-")
        try:
            run = subprocess.run([BROWSER, "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions", "--window-size=1920,1080",
                                  f"--user-data-dir={profile}", "--enable-logging=stderr", f"--virtual-time-budget={ms}", "--dump-dom",
                                  f"{self.base}/?scenario={scenario}{fragment}"], capture_output=True, timeout=20, encoding="utf-8",
                                 creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        finally:
            shutil.rmtree(profile, ignore_errors=True)
        console = [line for line in run.stderr.splitlines() if "CONSOLE" in line]
        self.assertEqual(console, [], scenario)
        body = run.stdout[run.stdout.index("<nav"):]
        self.assertRegex(body, r'id="gone"[^>]* hidden', "shows that the dashboard was closed although the server runs")
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)), body

    @unittest.skipUnless(BROWSER, "no Chrome or Edge")
    def test_page_shows_goods_hints_and_empty_states(self):
        expected = {
            "live": ["Silvanium", "Mangel (4)", "Versorgt (36)", "Live, vor 4", "−1,6", "+0,5"],
            "off": ["Autosave, vor 3 min"],
            "paused": ["Pause"],
            "closed": ["Anno läuft nicht"],
            "empty": ["Noch keine Zahlen"],
            "noisland": ["Wähle oben eine Insel"],
            "stale": ["Autosave, vor 3 min"],
            "english": ["Shortage (4)", "Supplied (36)", "Live, 4", "s ago", "−1.6", "Production", "Follow"],
        }
        for scenario, texts in expected.items():
            with self.subTest(scenario):
                text, body = self.page(scenario)
                for wanted in texts:
                    self.assertIn(wanted, text)
                self.assertNotRegex(text, r"NaN|undefined|null|Infinity")
                if scenario == "live":
                    self.assertEqual(body.count("data-good="), 40)

    @unittest.skipUnless(BROWSER, "no Chrome or Edge")
    def test_figures_change_in_place(self):
        # the page asks again after 15 s; bars get new widths, which the security policy allows only from a script
        text, body = self.page("moving", "#good=2137", ms=17000)
        widths = set(re.findall(r'class="prod" style="width: ([\d.]+)%', body))
        self.assertGreater(len(widths), 20)
        self.assertEqual(body.count("data-good="), 40)

    @unittest.skipUnless(BROWSER, "no Chrome or Edge")
    def test_page_shows_the_detail_of_a_good(self):
        text, body = self.page("live", "#good=2137&range=4h")
        for wanted in ("Herstellung", "Weizen", "Engpass", "Platz 600", "vor 2 h", "jetzt"):
            self.assertIn(wanted, text)
        self.assertEqual(text.count("Engpass"), 1)
        self.assertEqual(body.count('class="chart"'), 2)
        self.assertNotIn("Wird gebraucht für", text)                    # nothing here is made from bread
        self.assertIn("Wird gebraucht für", self.page("live", "#good=2069")[0])
        self.assertRegex(self.page("small", "#good=2137")[0], r" 0 200 400 .*Platz 475")
        text, body = self.page("live", "#good=2137&range=15m")
        self.assertRegex(body, r'aria-pressed="true"[^>]*>15 Minuten<')
        for wanted in ("30 Minuten", "vor 15 min", "vor 5 min", "jetzt"):
            self.assertIn(wanted, text)
        self.assertEqual(body.count('class="chart"'), 2)
        text, _ = self.page("nohistory", "#good=2137&range=all")
        self.assertEqual(text.count("Noch kein Verlauf"), 2)
        self.assertNotRegex(text, r"NaN|undefined|Infinity")
        text, _ = self.page("english", "#good=2137&range=4h")
        for wanted in ("Production chain", "Bottleneck", "Capacity 600", "2 h ago", "now", "Storage"):
            self.assertIn(wanted, text)
        self.assertNotRegex(re.sub(r"<svg hidden.*?</svg>", "", text), r"Produktion|Verbrauch|Bilanz|Lager|Mangel|jetzt")


if __name__ == "__main__":
    unittest.main()
