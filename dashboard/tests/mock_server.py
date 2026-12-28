"""Serves web/ with invented API answers in the shape of the real server, to look at the page without the game.

    python tests/mock_server.py [port]        then open  http://127.0.0.1:53171/?scenario=<name>

Scenarios: see SCENARIOS. The page itself knows nothing about them, the name is read from the Referer header.
"""
import json, math, random, sys, time, zlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

WEB = Path(__file__).resolve().parent.parent / "web"
sys.path.insert(0, str(WEB.parent))
import mods, updates

CLOCK = 41_000_000                                  # newest game time in ms

SCENARIOS = {
    "live": "figures from the pipe, 40 goods",
    "english": "the same, page in English",
    "off": "no pipe, everything from the autosave",
    "wait": "pipe connected, no figures yet",
    "busy": "another program reads the pipe",
    "version": "unknown pipe version",
    "paused": "game paused",
    "closed": "game not running",
    "nosave": "live figures, but no autosave: imports and stock are null",
    "empty": "nothing known yet",
    "noisland": "islands known, but not which one the player looks at",
    "nogoods": "island without goods",
    "nohistory": "no history points at all",
    "few": "8 goods, no shortage",
    "sixty": "60 goods",
    "long": "very long names, 14 islands",
    "missing": "good that has no icon file",
    "switch": "the player changes the island every 3 s",
    "moving": "other figures in every answer, as with the live mod",
    "small": "storage for 475 t",
    "stale": "figures of the last session: live ones, but none since the start",
    "update": "there is a newer release",
    "updating": "the newer release is being downloaded",
    "noupdate": "the update failed",
    "oldmod": "the mod in the game is too old for this dashboard",
    "replaced": "after the first answer there is another version of the program",
    "vanished": "after the first answer there is none, during an update",
    "asleep": "two requests fail, and the PC slept for some minutes between them",
    "error": "the server answers with status 500",
}

NAMES = {
    2088: "Sardinen", 2089: "Makrelen", 2090: "Salz", 3158: "Purpurschnecken", 2091: "Quarzsand", 2112: "Austern", 2068: "Hafer",
    31694: "Hanf", 2069: "Weizen", 2071: "Lavandula", 2072: "Oliven", 2070: "Weintrauben", 2063: "Flachs", 2077: "Holz", 2085: "Kohle",
    31695: "Harz", 2076: "Honigwabe", 2080: "Eisenerz", 2078: "Kalkstein", 2084: "Rohmarmor", 8563: "Mineralien", 2073: "Schafe",
    2074: "Schweine", 2086: "Lehm", 2110: "Leder", 2121: "Stoffe", 2115: "Eisen", 2117: "Glas", 2119: "Mehl", 2136: "Haferbrei",
    2137: "Brot", 2139: "Garum", 2138: "Wein", 2141: "Tuniken", 2142: "Pilei", 2143: "Seife", 2144: "Sandalen", 2149: "Olivenöl",
    31700: "Amphoren", 2174: "Bretter", 2176: "Ziegel", 2178: "Beton", 2171: "Seile", 2172: "Segel", 2173: "Waffen", 2140: "Austern mit Kaviar",
    2145: "Togen", 2146: "Halsketten", 2150: "Schrifttafeln", 2151: "Feines Glas", 2147: "Liegen", 2166: "Lyren", 2179: "Marmor",
    2152: "Mosaike", 2075: "Pferde", 2087: "Störe", 31697: "Golderz", 31698: "Gold", 8558: "Kaviar", 2132: "Schmalz", 2123: "Holzfurniere",
}
STEPS = {"update": "new", "updating": "loading", "noupdate": "failed", "vanished": "loading"}
# good: (building, inputs)
RECIPES = {
    2137: ("Bäckerei", [2119, 2085]), 2119: ("Mühle", [2069]), 2069: ("Weizenfarm", []), 2085: ("Köhlerei", [2077]), 2077: ("Holzfäller", []),
    2149: ("Ölpresse", [2072, 31700]), 2072: ("Olivenhain", []), 31700: ("Töpferei", [2086, 2085]), 2086: ("Lehmgrube", []),
    2141: ("Weberei", [31694]), 31694: ("Hanffarm", []), 2142: ("Hutmacher", [2073]), 2073: ("Schäferei", []), 2174: ("Sägewerk", [2077]),
    2176: ("Ziegelei", [2086, 2085]), 2115: ("Eisenschmelze", [2080, 2085]), 2080: ("Eisenmine", []), 2173: ("Waffenschmiede", [2115, 2174]),
    2136: ("Garküche", [2068]), 2068: ("Haferfarm", []), 2143: ("Seifensieder", [2132, 2071]), 2071: ("Lavendelfarm", []),
    2132: ("Schweinefarm", [2074]), 2074: ("Schweinezucht", [2068]),
    2139: ("Garumküche", [2088, 2090, 31700]), 2088: ("Fischerhütte", []), 2090: ("Saline", []), 2138: ("Weingut", [2070, 31700]),
}
SHORT = {2149: 1.6, 2137: 1.1, 2119: 0.9, 2069: 0.8}        # gap in t/min
IMPORTED = {2089, 2110, 2117, 2121, 2090, 2137}

ISLANDS = [(8644, "Silvanium", "Latium", 4), (8708, "Castra Aquilina", "Latium", 0), (8772, "Porto Vento", "Latium", 1),
           (16901, "Salzschlick", "Albion", 12), (16965, "Cragmoor", "Albion", 0), (25094, "Neferu", "Aegyptus", 2)]


def numbers(good):
    """The same invented figures for a good on every call: prod, prod_max, cons, cons_max, imports."""
    r = random.Random(good)
    cons_max = round(r.choice([0, 1, 2, 4, 6, 9, 14, 23]) * r.uniform(.7, 1.1), 2)
    cons = round(cons_max * r.uniform(.6, 1), 2)
    prod_max = round(cons_max + r.choice([0.5, 1, 2, 4]), 2)
    prod = round(min(prod_max, max(cons + r.uniform(.05, 1.4), .3)), 2)
    imports = 0.0
    if good in IMPORTED:
        prod = prod_max = 0.0
        cons = cons_max = max(cons, 1.2)
        imports = round(cons + .3, 2)
    if good in SHORT:
        cons = max(cons, 2.6)
        cons_max = max(cons_max, cons)
        imports = .4 if good == 2137 else 0.0
        prod = round(cons - SHORT[good] - imports, 2)
        prod_max = max(prod_max, round(cons + 1, 2))
    if good == 2077:
        cons, cons_max, prod, prod_max, imports = 6.4, 8.0, 9.4, 12.0, -2.2       # exported
    return prod, prod_max, cons, cons_max, imports


def wave(good, t, base, amount):
    """Smooth, repeatable up and down around base."""
    p = zlib.crc32(str(good).encode()) % 100
    return base + amount * (math.sin(t / 700_000 + p) + .6 * math.sin(t / 190_000 + 2 * p)) / 1.6


def good_row(good, scenario):
    prod, prod_max, cons, cons_max, imports = numbers(good)
    r = random.Random(good + 1)
    capacity = 475 if scenario == "small" else 600
    stock = 4 if good in SHORT else r.choice([600, 571, 344, 212, 96, 38])
    name = NAMES[good]
    icon = f"/icons/{good}.png"
    if scenario == "long" and good % 3 == 0:
        name = "Außergewöhnlich lange Warenbezeichnung aus " + name
    if scenario == "missing" and good % 2:
        icon = None if good % 3 else f"/icons/none-{good}.png"
    spark = [round(wave(good, CLOCK - (29 - i) * 120_000, prod - cons, .15 * (prod + cons)), 2) for i in range(29)] + [round(prod - cons, 2)]
    if good == 2088:
        spark[8:13] = [None] * 5
    if scenario == "nohistory":
        spark = []
    if scenario == "nosave":
        imports = stock = capacity = None
    sold = None if stock is None else {2174: 42, 2137: -2}.get(good, 0)
    short = prod + (imports or 0) < cons - .05
    return {"id": good, "name": name, "icon": icon, "prod": prod, "prod_max": prod_max, "cons": cons, "cons_max": cons_max,
            "balance": round(prod - cons, 2), "imports": imports, "sold": sold, "stock": stock, "capacity": capacity, "shortage": short, "spark": spark}


def goods_of(island, scenario):
    if scenario == "nogoods":
        return []
    ids = list(NAMES)
    count = {"sixty": 60, "few": 12}.get(scenario, 40)
    if scenario == "few":
        ids = [g for g in ids if g not in SHORT]
        count = 8
    elif island != 8644:                                    # other islands: fewer goods, another choice
        ids = random.Random(island).sample(ids, 22)
        count = 22
    rows = [good_row(g, scenario) for g in ids[:count]]
    return sorted(rows, key=lambda g: (not g["shortage"], g["prod"] - g["cons"] + (g["imports"] or 0) if g["shortage"] else 0, g["name"]))


def islands(scenario):
    if scenario == "empty":
        return []
    out = [dict(zip(("key", "name", "province", "shortages"), i)) for i in ISLANDS]
    if scenario == "long":
        out += [{"key": 30000 + n, "name": f"Colonia Ulpia Traiana Augusta Nova {n}", "province": ("Latium", "Albion")[n % 2], "shortages": n % 4} for n in range(8)]
    return out


def current(scenario):
    if scenario in ("empty", "noisland"):
        return None
    return ISLANDS[int(time.time() / 3) % 4][0] if scenario == "switch" else 8644


def state(scenario, wanted):
    known = islands(scenario)
    key = current(scenario) if wanted == "auto" else int(wanted)
    island = next((dict(i) for i in known if i["key"] == key), None)
    live = scenario if scenario in ("off", "wait", "busy", "version") else "off" if scenario in ("closed", "empty") else "on"
    if island:
        del island["shortages"]
        island.update(source="live" if live == "on" else "save", goods=goods_of(key, scenario))
        if scenario == "moving":
            for g in island["goods"]:
                g.update(prod=round(g["prod_max"] * random.random(), 2), stock=random.randrange(600))
    return {"status": {"game": scenario != "closed", "paused": scenario == "paused", "live": live, "live_age": 40 if live == "on" and scenario != "stale" else None,
                       "save_age": None if scenario in ("nosave", "empty") else 187, "play": scenario != "empty",
                       "lang": "en" if scenario == "english" else "de", "version": "" if scenario == "off" else "1.2.3",
                       "update": {"version": "1.3.0", "step": STEPS[scenario], "page": updates.PAGE} if scenario in STEPS else None,
                       "old_mod": {"version": "1.0.0", "page": mods.PAGE} if scenario == "oldmod" else None},
            "current": current(scenario), "islands": known, "island": island}


def ref(good, scenario):
    row = good_row(good, scenario)
    return {k: row[k] for k in ("id", "name", "icon", "prod", "prod_max", "cons", "cons_max", "balance", "imports", "shortage")}


def node(good, scenario):
    building, inputs = RECIPES.get(good, (None, []))
    children = [node(g, scenario) for g in inputs]
    g = ref(good, scenario)
    return {"good": g, "building": building, "count": 1 + good % 9 if building else 0, "inputs": children,
            "bottleneck": g["shortage"] and not any(c["good"]["shortage"] for c in children)}


def detail(good, span, scenario):
    row = good_row(good, scenario)
    length, step = {"15m": (900_000, 60_000), "30m": (1_800_000, 60_000), "1h": (3_600_000, 120_000), "4h": (14_400_000, 120_000), "all": (39_600_000, 600_000)}[span]
    t = [] if scenario == "nohistory" else list(range(CLOCK - length, CLOCK + 1, step))
    line = lambda key, seed: [round(max(0, wave(good * seed, x, row[key], .12 * row[key + "_max"])), 2) for x in t]
    prod, cons = line("prod", 3), line("cons", 7)
    if len(t) > 12:                                         # a gap, and a single point between two gaps
        for i in (5, 6, 7, 9, 10):
            prod[i] = cons[i] = None
    if row["imports"] is None:
        imports, stock_t = [None] * len(t), []
    else:
        imports = [round(row["imports"] * (1 + .5 * math.sin(x / 900_000)), 2) for x in t]
        stock_t = [x for x in t if x <= CLOCK - 180_000]
    stock = [round(min(600, max(0, wave(good, x, row["stock"], 60)))) for x in stock_t]
    used = [{"building": b, "count": 1 + g % 9, "out": ref(g, scenario)} for g, (b, need) in RECIPES.items() if good in need]
    return {"good": row, "clock": CLOCK, "curve": {"t": t, "prod": prod, "cons": cons, "imports": imports, "stock_t": stock_t, "stock": stock,
                                                "deals": [{"t": x, "name": name, "tons": tons, "money": money} for x, name, tons, money in (
                                                    (CLOCK - 2_700_000, "Procurator", -42, 384), (CLOCK - 900_000, "Athr Iorgwyn", 20, 510),
                                                    (CLOCK - 420_000, "Procurator", -8, 70)) if row["sold"] is not None and x >= t[0]] if t else []},
            "chain": {"node": node(good, scenario), "used_by": used}}


class Handler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".otf": "font/otf", ".svg": "image/svg+xml"}

    def __init__(self, *args):
        super().__init__(*args, directory=str(WEB))

    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def answer(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlsplit(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        scenario = query.get("scenario") or parse_qs(urlsplit(self.headers.get("Referer", "")).query).get("scenario", ["live"])[0]
        if not url.path.startswith("/api/"):
            self.server.files.append(self.path)
            if scenario == "asleep" and url.path == "/app.js":
                clock = b"{ const now = Date.now; let naps = 0; Date.now = () => now() + 200000 * naps++; }\n"        # every look at the clock is a nap later
                body = clock + (WEB / "app.js").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/javascript")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                return self.wfile.write(body)
            return super().do_GET()
        if scenario == "error":
            return self.answer({"error": "mock"}, 500)
        if url.path == "/api/state":
            self.server.asked.append(scenario)
            again = self.server.asked.count(scenario) > 1
            if scenario == "vanished" and again or scenario == "asleep" and self.server.asked.count(scenario) in (2, 3):
                self.close_connection = True
                return
            answer = state(scenario, query.get("island", "auto"))
            if scenario == "replaced" and again:
                answer["status"]["version"] = "1.3.0"
            return self.answer(answer)
        if url.path == "/api/good":
            good = int(query["good"])
            if good not in (g["id"] for g in goods_of(int(query["island"]), scenario)):
                return self.answer({"error": "unknown good"}, 404)
            return self.answer(detail(good, query.get("range", "1h"), scenario))
        if url.path == "/api/events":
            return self.events(scenario)
        self.answer({"error": "not found"}, 404)

    def events(self, scenario):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        if not self.server.stream:
            self.close_connection = True
            return self.wfile.write(b"retry: 1000000\n\n")
        last = current(scenario)
        try:
            for second in range(1, 100_000):
                time.sleep(.2)
                if current(scenario) != last:
                    last = current(scenario)
                    self.wfile.write(f'data: {{"type":"island","key":{last}}}\n\n'.encode())
                if second % 75 == 0:
                    self.wfile.write(b'data: {"type":"data"}\n\n: alive\n\n')
                self.wfile.flush()
        except OSError:
            pass


def serve(port=53171, stream=True):
    """stream=False ends the event stream at once: headless browsers wait for open requests."""
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads, server.stream, server.asked, server.files = True, stream, [], []
    return server


if __name__ == "__main__":
    server = serve(int(sys.argv[1]) if len(sys.argv) > 1 else 53171)
    print(f"http://127.0.0.1:{server.server_port}/?scenario=live")
    print("\n".join(f"  {k:10} {v}" for k, v in SCENARIOS.items()), flush=True)
    server.serve_forever()
