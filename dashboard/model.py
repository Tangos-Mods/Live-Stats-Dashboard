"""Turns live messages, the newest save and the history into the figures the page shows.

Live figures come from the game's pipe (every island once in two minutes) or, if the mod "Live Stats Dashboard (Tango)" is installed,
from the game's log (the island in view once a second). The mod's figures are shown as they are and go into the history
as one mean per minute.

All public methods are thread-safe. Times called `wall` are unix seconds, all others game milliseconds on the save clock.
"""
import re
import threading
import time
from collections import deque

from history import MERGE, MINUTE, NEAR, TEMP

PIPE_COUNTS_PAUSED = False          # does the pipe's possible rate include paused buildings? If not, the save's part is added
MEAN = 10 * MINUTE                  # single live values jump between 0 and full rate, so figures are means over this time
IMPORT_SPAN = 30 * MINUTE
SAVED_VISITS = 120 * MINUTE         # a save lists the trades of the last two hours
GAP = 15 * MINUTE                   # points closer than this are connected
SAME = 30_000                       # two clocks that are closer than this agree
LIMIT = 0.05                        # smaller differences count as balanced
NODES = 300                         # a production chain is shown up to this size; the largest one of the game has far fewer
NEARLY_EMPTY = 10                   # tons; carts bring and take a few at a time, so it is never exactly 0
MONEY = 1010017
RANGES = {"15m": 15 * MINUTE, "30m": 30 * MINUTE, "1h": 60 * MINUTE, "4h": 240 * MINUTE, "all": None}
REF = ("id", "name", "icon", "prod", "prod_max", "cons", "cons_max", "balance", "imports", "shortage")
FULL = REF + ("sold", "stock", "capacity", "spark")
NO_DATA = {"goods": {}, "buildings": {}, "texts": {}, "sessions": {}, "regions": {}}


# ---------------------------------------------------------------- curves

def smooth(rows):
    """[(t, value, weight)] -> [(t, mean over the 10 minutes up to t)]."""
    window, total, weight, out = deque(), 0.0, 0, []
    for t, value, n in rows:
        window.append((t, value * n, n))
        total, weight = total + value * n, weight + n
        while window[0][0] <= t - MEAN:
            _, old, n = window.popleft()
            total, weight = total - old, weight - n
        out.append((t, total / weight))
    return out


def resample(points, times, step):
    """Value of [(t, value)] at each of `times`: the mean over the step before it, else between its neighbours, else None."""
    out, i = [], 0
    for x in times:
        while i < len(points) and points[i][0] <= x - step:
            i += 1
        j = i
        while j < len(points) and points[j][0] <= x:
            j += 1
        if j > i:
            out.append(sum(v for _, v in points[i:j]) / (j - i))
        elif not i:
            out.append(None)
        else:
            t0, v0 = points[i - 1]
            if i == len(points):
                out.append(v0 if x - t0 <= MERGE else None)
            else:
                t1, v1 = points[i]
                out.append(v0 + (v1 - v0) * (x - t0) / (t1 - t0) if t1 - t0 <= GAP else None)
    return out


def _round(values, digits=3):
    return [None if v is None else round(v, digits) for v in values]


def _sort_name(text):
    return text.casefold().translate(str.maketrans({"ä": "a", "ö": "o", "ü": "u"}))


def same_name(sent, name):
    """Is `sent` this name as the pipe sends it, with "_" for each run of umlauts and the like? Compared piece by piece:
    a pattern with many gaps could take forever."""
    first, *rest = re.split("_+", sent)
    if not rest or sent == name:
        return sent == name
    end, last = len(first), rest.pop()
    for part in rest:
        start = name.find(part, end + 1)
        if start < 0:
            return False
        end = start + len(part)
    return name.startswith(first) and name.endswith(last) and len(name) - len(last) > end


# ---------------------------------------------------------------- figures: {good: [prod, cons, prod_max, cons_max]}

def _pipe_values(rows, last, factories):
    """Means of the live points of the last 10 minutes; possible rates as in the newest point plus the paused buildings."""
    sums = {}
    for t, good, prod, cons, prod_max, cons_max, n, live in rows:           # oldest first
        if live and last - MEAN < t <= last:
            p, c, total = sums.get(good, (0, 0, 0, 0, 0))[:3]
            sums[good] = p + prod * n, c + cons * n, total + n, prod_max, cons_max
    values = {g: [p / n, c / n, prod_max, cons_max] for g, (p, c, n, prod_max, cons_max) in sums.items()}
    if not PIPE_COUNTS_PAUSED:
        for column, part in ((2, "paused_out"), (3, "paused_in")):
            for good, rate in factories.get(part, {}).items():
                values.setdefault(int(good), [0, 0, 0, 0])[column] += rate
    return values


def _saved_values(saved):
    """The save's newest snapshot; possible rates from its buildings, what residents use stays as it is."""
    f, snapshot = saved["factories"], max(saved["history"], key=lambda h: h[0])[1] if saved["history"] else None
    values = {}
    for good in {*(snapshot or ()), *f["out_max"], *f["in_max"], *f["out_now"], *f["in_now"]}:
        out_now, in_now = f["out_now"].get(good, 0), f["in_now"].get(good, 0)
        prod, cons = (out_now, in_now) if snapshot is None else snapshot.get(good, (0, 0))[:2]
        values[int(good)] = [prod, cons, f["out_max"].get(good, 0), max(cons - in_now, 0) + f["in_max"].get(good, 0)]
    return values


def _storage(saved, good):
    """(stock, capacity) of a good; granaries give some goods more room."""
    if not saved:
        return None, None
    return saved["stock"].get(str(good), 0), saved.get("capacity_goods", {}).get(str(good), saved["capacity"])


def _came(imports, sold):
    """Tons per minute that came in: by own routes, and bought from others. What is sold to others comes after
    everything else, so it never takes anything away here."""
    return (imports or 0) + max(-(sold or 0), 0) / 30


def _short(prod, cons, imported, stock, capacity):
    """More is used than made and delivered. Sending surplus away is no shortage, and neither is a full storage."""
    full = stock is not None and capacity and stock >= 0.95 * capacity
    return prod + max(imported or 0, 0) < cons - LIMIT and not full


class Model:
    def __init__(self, history, data=None, speed=1.0):
        self.lock = threading.RLock()
        self.history = history
        self.max_speed = 5 * speed  # game time never runs faster than this (speed: of a replay)
        self.play = TEMP            # id of the active play; TEMP until a save has told which one it is
        self.save = None            # newest save of the active play
        self.offset = 0             # save clock minus pipe clock, 0 unless they turn out to differ
        self.rounds = deque(maxlen=200)     # (wall, pipe time) at the start of each round of live messages
        self.live = {}              # island key -> {"session", "name", "t", "wall"} of its last live figures
        self.now = {}               # island key -> newest figures of the live mod, see on_live; "t" is on the mod's clock
        self.lines = deque(maxlen=1200)     # (wall, t on the mod's clock) of the mod's last ten minutes
        self.ahead = None           # save clock minus the mod's clock; None: not known yet
        self.anchor = None          # (wall, save clock, was it loaded then?) of the newest save
        self._shown, self._curves = {}, {}
        self.revision = 0           # grows whenever figures changed
        self._cache = {}
        self.set_data(data or NO_DATA)

    def set_data(self, data):
        with self.lock:
            self.data, self.makers = data, {}
            for guid, building in data["buildings"].items():
                for good in building["out"]:
                    self.makers.setdefault(int(good), []).append(guid)
            self._changed()

    def _changed(self, key=None):
        for cache in (self._cache, self._shown):
            cache.pop(key, None) if key else cache.clear()
        self._curves = {k: v for k, v in self._curves.items() if key and k[0] != key}
        self.revision += 1

    # ---------------------------------------------------------------- input

    def forget_play(self):
        """A game was loaded: which play is active, and at which point, is unknown until its save has been read."""
        with self.lock:
            self.history.drop(TEMP)
            self.play, self.save = TEMP, None
            self.rounds.clear()
            self.live.clear()
            self.now.clear()
            self.lines.clear()
            self.ahead = self.anchor = None
            self._changed()

    # The mod may only get to read a clock that starts and runs differently from the one of the saves. So both are compared
    # again and again: with every save, and with every round of the pipe, which uses the clock of the saves.

    def _align(self, ahead):
        if abs(ahead) <= SAME:
            ahead = 0
        if self.ahead is None or abs(ahead - self.ahead) > SAME:
            self.ahead = ahead
            for key, now in self.now.items():
                self.live[key]["t"] = now["t"] + ahead
            self._shown.clear()

    def _align_to_save(self):
        if not self.lines or not self.anchor:
            return
        wall, clock, loaded = self.anchor
        before = [t for w, t in self.lines if w <= wall]
        if before:                                          # the mod is only silent while the game's clock stands still
            self._align(clock - before[-1])
        elif self.ahead is None:
            first, t = self.lines[0]
            passed = (first - wall) * 1000
            if -MINUTE <= t - clock <= passed * self.max_speed + MINUTE:
                self._align(0)
            else:
                self._align(clock + (0 if loaded else passed) - t)

    def on_live(self, msg, wall=None):
        """One island of the live mod: "goods": {good: [prod, cons, prod_max, cons_max, stock, capacity]}."""
        if not msg["goods"]:
            return
        wall = wall or time.time()
        with self.lock:
            key, t = msg["key"], msg["t"]
            old = self.now.get(key)
            if old and t < old["t"]:                        # an older save or another game was loaded
                self.forget_play()
            if old and not 0 <= t - old["t"] <= GAP:        # ... or a long time without the mod
                old = None
            self.lines.append((wall, t))
            if self.ahead is None:
                self._align_to_save()
            minute, sums, count, before = (old["minute"], old["sums"], old["count"], old["before"]) if old else (t // MINUTE, {}, 0, {})
            if minute != t // MINUTE:
                before = {g: [v / count for v in values] for g, values in sums.items()}
                if self.ahead is not None:
                    self._minute(msg, (minute + 1) * MINUTE - 1 + self.ahead - self.offset, before, old["goods"], wall)
                minute, sums, count = t // MINUTE, {}, 0
            for good, v in msg["goods"].items():
                s = sums.setdefault(good, [0, 0])
                sums[good] = [s[0] + v[0], s[1] + v[1]]
            self.now[key] = {"t": t, "wall": wall, "goods": msg["goods"], "minute": minute, "sums": sums, "count": count + 1, "before": before}
            self.live[key] = {"session": msg["session"], "name": msg["name"].strip(), "t": t + (self.ahead or 0), "wall": wall}
            self._shown.pop(key, None)
            self.revision += 1

    def _minute(self, msg, t, means, goods, wall):
        """Stores a full minute of the live mod like a message of the pipe, whose possible rates leave out paused buildings."""
        saved = self._saved(msg["key"])
        paused = [saved["factories"].get(k, {}) if saved and not PIPE_COUNTS_PAUSED else {} for k in ("paused_out", "paused_in")]
        rates = {g: [*mean, *(max(goods[g][2 + i] - paused[i].get(str(g), 0), 0) if g in goods else 0 for i in (0, 1))] for g, mean in means.items()}
        self.on_pipe({**msg, "type": "island", "t": t, "goods": rates, "stock": {g: v[4] for g, v in goods.items() if v[4] >= 0}}, wall, own=True)

    def on_pipe(self, msg, wall=None, own=False):
        if msg["type"] != "island" or not msg["goods"]:     # the first round after a load is empty: no figures yet
            return
        wall = wall or time.time()
        with self.lock:
            if not own:
                if self.lines and 0 <= wall - self.lines[-1][0] <= 3:
                    self._align(msg["t"] + self.offset - self.lines[-1][1])
                now = self.now.get(msg["key"])
                if now and wall - now["wall"] < 60:         # the mod tells the same about this island, only better
                    return
            t = msg["t"] + self.offset
            if not self.rounds or self.rounds[-1][1] != msg["t"]:
                if not own and not self._plausible(wall, t):    # a load that the game's log did not tell us about (yet)
                    self.forget_play()
                self.rounds.append((wall, msg["t"]))
                # the mod's minutes come island by island, some a little late: that is no way back in time
                if self.play != TEMP and not (own and t <= (self.history.clock(self.play) or (0, 0))[1]):
                    self.history.seen(self.play, wall, t)
            self.history.add_island(self.play, msg, self.offset)
            self.live[msg["key"]] = {"session": msg["session"], "name": msg["name"].strip(), "t": t, "wall": wall}
            self._changed(msg["key"])

    def _plausible(self, wall, t):
        last = self.history.clock(self.play) if self.play != TEMP else self.rounds and (
            self.rounds[-1][0], self.rounds[-1][1] + self.offset)
        return not last or last[1] - MINUTE <= t <= last[1] + max(0, wall - last[0]) * 1000 * self.max_speed + NEAR

    def on_save(self, save, loaded_at=None):
        """A save was read. loaded_at: unix time of the last load; a save that is older than it is the one that was loaded."""
        play, clock = save["play"]["id"], save["clock"]
        with self.lock:
            wall = max(save["saved"], loaded_at or 0)
            self.anchor = wall, clock, wall != save["saved"]
            self._align_to_save()
            shift = self._check_clock(wall, clock) if wall == save["saved"] else 0
            if self.rounds and self.play != TEMP and (shift or self.play != play):
                # the live figures since the last load were stored at the wrong time or for the wrong play
                self.history.release(self.play, self.rounds[0][1] + self.offset)
                self.play = TEMP
            self.offset += shift
            for island in self.live.values():
                island["t"] += shift
            moments = [(wall, clock)]
            if self.play == TEMP:                               # only times that fit this save: a false one would delete the history
                moments += [(w, t + self.offset) for w, t in self.rounds if clock - max(wall - w, 0) * 1000 * self.max_speed - NEAR
                            <= t + self.offset <= clock + max(w - wall, 0) * 1000 * self.max_speed + NEAR]
            for moment in sorted(moments):
                self.history.seen(play, *moment)
            if self.play == TEMP:
                self.history.adopt(play, shift)
            self.history.add_save(play, save)
            self.history.compact(play)
            self.play, self.save = play, save
            self._changed()

    def _check_clock(self, wall, clock):
        """Pipe and saves should use the same clock. Compares the save's clock with the pipe's time when the save was
        written; if they are more than 5 minutes apart, returns the change of self.offset that makes them agree."""
        before = [r for r in self.rounds if r[0] <= wall][-1:]
        after = [r for r in self.rounds if r[0] > wall][:1]
        if not before and not after:
            return 0
        (w0, t0), (w1, t1) = (before or after)[0], (after or before)[0]
        fastest = 1000 * self.max_speed
        low = t0 if before else t1 - (w1 - wall) * fastest
        high = t1 if after else t0 + (wall - w0) * fastest

        def fits(offset):
            return low - NEAR <= clock - offset <= high + NEAR

        if fits(self.offset) or high - low > 2 * NEAR:      # agrees, or cannot be told exactly enough
            return 0
        pipe = t0 + (t1 - t0) * (wall - w0) / (w1 - w0) if w1 > w0 else t0 + (wall - w0) * 1000
        return (0 if fits(0) else round(clock - pipe)) - self.offset

    # ---------------------------------------------------------------- islands

    def islands(self):
        """Own islands: [{"key", "session", "name"}], those of the save plus those the pipe has reported since."""
        with self.lock:
            saved = {i["key"]: i for i in self.save["islands"]} if self.save else {}
            found = {k: {"key": k, "session": i["session"], "name": i["name"].strip()} for k, i in saved.items()}
            for key, live in self.live.items():
                if self.save and live["t"] <= self.save["clock"]:
                    continue
                # the pipe sends "_" for umlauts and the like, so its name is only better if the island was renamed
                if key not in found or not same_name(live["name"], found[key]["name"]):
                    found[key] = {"key": key, "session": live["session"], "name": live["name"]}
            order = list(self.data["sessions"])
            return sorted(found.values(), key=lambda i: (order.index(str(i["session"])) if str(i["session"]) in order else 99,
                                                         _sort_name(i["name"])))

    def _saved(self, key):
        return next((i for i in self.save["islands"] if i["key"] == key), None) if self.save else None

    # ---------------------------------------------------------------- figures of one island

    def _figures(self, key):
        """{"source", "t", "goods": {id: figures}} of one island; figures as in the API plus "_need" and "_run"."""
        if key not in self._cache:
            self._cache[key] = self._compute(key)
        now = self.now.get(key)
        if not now or now["t"] + (self.ahead or 0) < self._cache[key]["t"] - 2 * MINUTE:    # no live mod, or no longer
            return self._cache[key]
        if key not in self._shown:
            self._shown[key] = self._with_mod(self._cache[key], now)
        return self._shown[key]

    def _with_mod(self, figures, now):
        """The figures of the live mod in place of the means. Whether there is a shortage is decided by the last
        minute, else a good would jump up and down in the list."""
        goods = {}
        for good in {*figures["goods"], *now["goods"]}:
            g = figures["goods"].get(good) or {**self._good(good), "imports": 0 if self.save else None, "sold": 0 if self.save else None, "stock": None, "capacity": None, "spark": []}
            prod, cons, prod_max, cons_max, stock, capacity = now["goods"].get(good) or (0, 0, 0, 0, -1, -1)
            if stock < 0 or capacity <= 0:
                stock, capacity = g["stock"], g["capacity"]
            p, c = (v / now["count"] for v in now["sums"].get(good, (0, 0)))
            if now["before"]:
                part = now["t"] % MINUTE / MINUTE
                p, c = (new * part + old * (1 - part) for new, old in zip((p, c), now["before"].get(good, (0, 0))))
            goods[good] = {**g, "prod": round(prod, 3), "cons": round(cons, 3), "prod_max": round(max(prod, prod_max), 3),
                           "cons_max": round(max(cons, cons_max), 3), "balance": round(prod - cons, 3), "stock": stock, "capacity": capacity,
                           "shortage": _short(p, c, _came(g["imports"], g["sold"]), stock, capacity),
                           "_order": p - c + max(_came(g["imports"], g["sold"]), 0),
                           "_run": g.get("_run", prod_max), "_need": g.get("_need", cons_max)}
        return {"source": "live", "t": now["t"] + (self.ahead or 0), "goods": goods}

    def _compute(self, key):
        saved, clock = self._saved(key), self.save["clock"] if self.save else 0
        now = max(clock, (self.history.clock(self.play) or (0, 0))[1], self.rounds[-1][1] + self.offset if self.rounds else 0)
        rows = self.history.rates(self.play, key, now - 80 * MINUTE)
        last = max((r[0] for r in rows if r[7]), default=None)
        live = last is not None and (last > now - MEAN or not saved)
        end = last if live else clock
        factories = saved["factories"] if saved else {}
        values = _pipe_values(rows, last, factories) if live else _saved_values(saved) if saved else {}
        points = {}
        for t, good, prod, cons, _, _, n, _ in rows:
            points.setdefault(good, []).append((t, prod - cons, n))

        imports = self.history.imports(self.play, key, clock - IMPORT_SPAN, clock) if saved else {}
        traded = self.history.traded(self.play, key, clock - IMPORT_SPAN, clock) if saved else {}
        times = [end - i * 2 * MINUTE for i in range(29, -1, -1)]
        goods = {}
        for good in {*values, *imports, *traded} - {0, MONEY}:
            prod, cons, prod_max, cons_max = values.get(good, (0, 0, 0, 0))
            imported = imports.get(good, 0) / 30 if saved else None
            sold = 0 - traded.get(good, 0) if saved else None          # tons, not a rate: a sale happens once
            stock, capacity = _storage(saved, good)
            spark = _round(resample(smooth(points.get(good, ())), times, 2 * MINUTE))
            goods[good] = {
                **self._good(good), "prod": round(prod, 3), "cons": round(cons, 3),
                "prod_max": round(max(prod, prod_max), 3), "cons_max": round(max(cons, cons_max), 3),
                "balance": round(prod - cons, 3), "imports": None if imported is None else round(imported, 3),
                "sold": sold, "stock": stock, "capacity": capacity,
                "shortage": _short(prod, cons, _came(imported, sold), stock, capacity),
                "spark": spark if any(v is not None for v in spark) else [],
                "_order": prod - cons + max(_came(imported, sold), 0),
                "_run": prod_max - factories.get("paused_out", {}).get(str(good), 0),
                "_need": cons_max - factories.get("paused_in", {}).get(str(good), 0)}
        return {"source": "live" if live else "save", "t": end, "goods": goods}

    def _good(self, good):
        known = self.data["goods"].get(str(good), {})
        icon = known.get("icon")
        return {"id": good, "name": known.get("name") or f"#{good}", "icon": f"/icons/{icon}" if icon else None}

    def _one(self, key, good):
        """Figures of a good, also if there is nothing to tell about it on this island."""
        found = self._figures(key)["goods"].get(good)
        if found:
            return found
        stock, capacity = _storage(self._saved(key), good)
        return {**self._good(good), "prod": 0, "prod_max": 0, "cons": 0, "cons_max": 0, "balance": 0, "imports": None if stock is None else 0,
                "sold": None if stock is None else 0, "stock": stock, "capacity": capacity, "shortage": False, "spark": [], "_order": 0, "_run": 0, "_need": 0}

    def _listed(self, key):
        """Goods of an island as shown: shortages first, the largest gap on top, then by name."""
        goods = [g for g in self._figures(key)["goods"].values()
                 if any(abs(g[k] or 0) >= 0.005 for k in ("prod", "cons", "prod_max", "cons_max", "imports", "sold"))]
        return sorted(goods, key=lambda g: (not g["shortage"], round(g["_order"], 1) if g["shortage"] else 0,
                                            _sort_name(g["name"])))

    # ---------------------------------------------------------------- answers

    def state(self, wanted):
        """Everything but "status" and "current" of /api/state; wanted: island key or None."""
        with self.lock:
            islands = [{"key": i["key"], "name": i["name"], "province": self.data["sessions"].get(str(i["session"]), ""),
                        "shortages": sum(g["shortage"] for g in self._listed(i["key"]))} for i in self.islands()]
            island = next(({k: i[k] for k in ("key", "name", "province")} for i in islands if i["key"] == wanted), None)
            if island:
                island["source"] = self._figures(wanted)["source"]
                island["goods"] = [{k: g[k] for k in FULL} for g in self._listed(wanted)]
            return {"islands": islands, "island": island}

    def good(self, key, good, span):
        """Answer of /api/good, or None if there is no such island or good."""
        with self.lock:
            if key not in (i["key"] for i in self.islands()) or not (
                    str(good) in self.data["goods"] or good in self._figures(key)["goods"]):
                return None
            clock = max(self._figures(key)["t"], self.save["clock"] if self.save else 0)
            self._nodes = NODES
            return {"good": {k: self._one(key, good)[k] for k in FULL}, "clock": clock, "curve": self._curve(key, good, clock, span),
                    "chain": {"node": self._node(key, good)[0], "used_by": self._used_by(key, good)}}

    def _curve(self, key, good, clock, span):
        if (key, good, span) not in self._curves:           # the live mod changes figures every second, but not the history
            self._curves[key, good, span] = self._read_curve(key, good, clock, span)
        return self._curves[key, good, span]

    def _read_curve(self, key, good, clock, span):
        length = RANGES[span]
        since = max(0, clock - length - IMPORT_SPAN) if length else 0
        found = self.history.series(self.play, key, good, since)
        first = min((found[k][0][0] for k in ("rates", "stock", "visits") if found[k]), default=clock) - MINUTE
        start = max(clock - length, first) if length else first
        if not found["rates"] + found["stock"] + found["visits"] or start >= clock:
            return {k: [] for k in ("t", "prod", "cons", "imports", "stock_t", "stock", "deals")}
        step = max(MINUTE, (clock - start) / 400)
        times = [round(clock - i * step) for i in range(int((clock - start) / step) - 1, -1, -1)]
        line = lambda i: _round(resample(smooth([(r[0], r[i], r[3]) for r in found["rates"]]), times, step))
        return {"t": times, "prod": line(1), "cons": line(2), "imports": self._import_curve(found, times),
                "stock_t": times, "stock": _round(resample(found["stock"], times, step), 1), "deals": self._deals(found, start)}

    def _deals(self, found, since):
        """Purchases (tons > 0) and sales with others, one entry each."""
        names = self.data.get("traders", {})
        return [{"t": t, "name": names.get(source[1:]), "tons": tons, "money": money}
                for t, source, tons, money in found["deals"] if t >= since]

    @staticmethod
    def _import_curve(found, times):
        """Tons per minute over the 30 minutes before each time; None where no save tells about all of them."""
        visits, saves, out = found["visits"], found["saves"], []
        first = last = s = total = 0
        for x in times:
            while last < len(visits) and visits[last][0] <= x:
                total, last = total + visits[last][1], last + 1
            while first < last and visits[first][0] <= x - IMPORT_SPAN:
                total, first = total - visits[first][1], first + 1
            while s < len(saves) and saves[s] < x:
                s += 1
            known = s < len(saves) and x - IMPORT_SPAN >= saves[s] - SAVED_VISITS
            out.append(round(total / 30, 3) if known else None)
        return out

    # ---------------------------------------------------------------- production chain

    def _node(self, key, good, path=(), here=True, starved=False):
        """(node, in trouble?) of a good and everything it is made from. Bottleneck: in trouble, but nothing below it is.
        here: False below a good that this island does not make itself, trouble there does not matter."""
        self._nodes -= 1
        figures, buildings, built = self._one(key, good), self.data["buildings"], self._built(key)
        loop = good in path or len(path) > 9
        makers = [] if loop else self._makers(key, good)
        present = [guid for guid in makers if built.get(guid)]
        used = present or makers[:1]
        inputs = dict.fromkeys(int(g) for guid in used for part in ("in", "fuel") for g in buildings[guid][part])
        slow = figures["prod"] < 0.9 * figures["_run"]
        below = [self._node(key, g, (*path, good), here and (bool(present) or not self.save), slow and self._empty(key, g))
                 for g in inputs if self._nodes > 0]
        trouble = here and not loop and (figures["shortage"] or starved)
        return {"good": {k: figures[k] for k in REF}, "building": " / ".join(dict.fromkeys(buildings[g]["name"] for g in used)) or None,
                "count": sum(built[g] for g in present), "bottleneck": trouble and not any(t for _, t in below),
                "inputs": [node for node, _ in below]}, trouble

    def _makers(self, key, good):
        """Buildings that make a good; those of the island's province if the provinces differ, and what stands there."""
        session = next((i["session"] for i in self.islands() if i["key"] == key), None)
        region = self.data.get("regions", {}).get(str(session))
        makers, built = self.makers.get(good, []), self._built(key)
        return [g for g in makers if built.get(g) or region in self.data["buildings"][g].get("regions", ())] or makers

    def _built(self, key):
        saved = self._saved(key)
        return saved["factories"]["buildings"] if saved else {}

    def _empty(self, key, good):
        """The storage is empty and what comes in is clearly less than its users could take."""
        g = self._one(key, good)
        return g["stock"] is not None and g["stock"] < NEARLY_EMPTY and g["prod"] + _came(g["imports"], g["sold"]) < 0.9 * g["_need"]

    def _used_by(self, key, good):
        users = {}
        for guid, count in self._built(key).items():
            building = self.data["buildings"].get(guid)
            if building and (str(good) in building["in"] or str(good) in building["fuel"]):
                for out in building["out"]:
                    users[building["name"], int(out)] = users.get((building["name"], int(out)), 0) + count
        return sorted(({"building": name, "count": count, "out": {k: self._one(key, out)[k] for k in REF}}
                       for (name, out), count in users.items()), key=lambda u: _sort_name(u["out"]["name"]))
