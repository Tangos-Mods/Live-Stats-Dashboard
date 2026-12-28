"""Everything the dashboard remembers, in one SQLite file. All times are game milliseconds on the save clock.

A "play" is one playthrough (the id from its savegames). Live figures that arrive before their playthrough is known
are kept under TEMP and moved to the right play by adopt().
"""
import sqlite3
import threading

MINUTE = 60_000
MERGE = 10 * MINUTE                 # width of a merged point
FINE = 8 * 60 * MINUTE              # points older than this are merged (never deleted)
NEAR = 5 * MINUTE                   # a snapshot is not needed this close to a live point
BACK = 1 * MINUTE                   # a clock that goes back further than this means: an older save was loaded
TEMP = ""
MOST = 1e9                          # no figure of the game comes near it

SCHEMA = """
CREATE TABLE IF NOT EXISTS plays (id INTEGER PRIMARY KEY, play TEXT UNIQUE, wall REAL, t INTEGER, merged INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS rates (play INTEGER, island INTEGER, t INTEGER, good INTEGER, prod REAL, cons REAL,
    prod_max REAL, cons_max REAL, n INTEGER, live INTEGER, PRIMARY KEY (play, island, t, good)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS stock (play INTEGER, island INTEGER, t INTEGER, good INTEGER, amount REAL,
    PRIMARY KEY (play, island, t, good)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS visits (play INTEGER, island INTEGER, t INTEGER, source TEXT, good INTEGER, amount REAL,
    PRIMARY KEY (play, island, t, source, good)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS deals (play INTEGER, island INTEGER, t INTEGER, source TEXT, good INTEGER, money INTEGER,
    PRIMARY KEY (play, island, t, source, good)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS saves (play INTEGER, t INTEGER, PRIMARY KEY (play, t)) WITHOUT ROWID;
"""


# One such number would spoil a playthrough for good: SQLite keeps NaN as NULL, and the page cannot be told about infinity.
# prod_max and cons_max are NULL on purpose in what comes from a savegame.
SPOILED = f"""
DELETE FROM rates WHERE prod IS NULL OR cons IS NULL OR max(abs(prod), abs(cons), abs(ifnull(prod_max, 0)), abs(ifnull(cons_max, 0))) > {MOST};
DELETE FROM stock WHERE amount IS NULL OR abs(amount) > {MOST};
"""


def fine(*values):
    return all(v is not None and abs(v) <= MOST for v in values)        # not true for NaN either


class History:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        try:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.executescript(SCHEMA + SPOILED)
            self.drop(TEMP)
        except sqlite3.Error:
            self.db.close()
            raise

    def close(self):
        with self.lock:
            self.db.close()

    def _id(self, play):
        row = self.db.execute("SELECT id FROM plays WHERE play = ?", (play,)).fetchone()
        if row:
            return row[0]
        with self.db:
            return self.db.execute("INSERT INTO plays (play) VALUES (?)", (play,)).lastrowid

    # ---------------------------------------------------------------- writing

    def add_island(self, play, msg, shift=0):
        """One live message of the pipe, whose clock is `shift` behind. No goods means "no figures yet", not zero."""
        with self.lock, self.db:
            p, key, t = self._id(play), msg["key"], msg["t"] + shift
            self.db.executemany("INSERT OR REPLACE INTO stock VALUES (?,?,?,?,?)",
                                [(p, key, t - t % MINUTE, int(g), amount) for g, amount in msg.get("stock", {}).items() if fine(amount)])
            self.db.executemany("INSERT OR REPLACE INTO rates VALUES (?,?,?,?,?,?,?,?,1,1)",
                                [(p, key, t, int(g), *v[:4]) for g, v in msg["goods"].items() if fine(*v[:4])])

    def add_save(self, play, save):
        """What a savegame knows about the last two hours. Overlapping saves add nothing twice."""
        with self.lock, self.db:
            p = self._id(play)
            self.db.execute("INSERT OR IGNORE INTO saves VALUES (?,?)", (p, save["clock"]))
            for island in save["islands"]:
                self._add_saved_island(p, island, save["clock"])

    def _add_saved_island(self, p, island, clock):
        key = island["key"]
        old, new = [], []
        for t, goods in island["history"]:
            old += [(p, key, t - t % MINUTE, int(g), v[2]) for g, v in goods.items() if fine(v[2])]
            if not self.db.execute("SELECT 1 FROM rates WHERE play = ? AND island = ? AND t BETWEEN ? AND ? AND live LIMIT 1",
                                   (p, key, t - NEAR, t + NEAR)).fetchone():
                self.db.executemany("INSERT OR REPLACE INTO rates VALUES (?,?,?,?,?,?,NULL,NULL,1,0)",
                                    [(p, key, t, int(g), v[0], v[1]) for g, v in goods.items() if fine(v[0], v[1])])
        for t, goods in [*island["stock_history"], [clock, island["stock"]]]:
            new += [(p, key, t - t % MINUTE, int(g), amount) for g, amount in goods.items() if fine(amount)]
        self.db.executemany("INSERT OR IGNORE INTO stock VALUES (?,?,?,?,?)", old)
        self.db.executemany("INSERT OR REPLACE INTO stock VALUES (?,?,?,?,?)", new)
        visits = {}
        for t, source, goods in island["visits"]:
            for g, amount in goods.items():
                visit = (p, key, t, str(source), int(g))
                visits[visit] = visits.get(visit, 0) + amount
        # a ship that was still unloading in the last save has moved more by now
        self.db.executemany("INSERT INTO visits VALUES (?,?,?,?,?,?) ON CONFLICT DO UPDATE SET amount = excluded.amount "
                            "WHERE abs(excluded.amount) > abs(amount)", [(*k, v) for k, v in visits.items()])
        self.db.executemany("INSERT INTO deals VALUES (?,?,?,?,?,?) ON CONFLICT DO UPDATE SET money = max(money, excluded.money)",
                            [(p, key, t, str(source), int(g), money) for t, source, goods in island["deals"] for g, money in goods.items()])

    # ---------------------------------------------------------------- the clock of a play

    def clock(self, play):
        """(unix time, game time) when this play was last seen, or None."""
        with self.lock:
            row = self.db.execute("SELECT wall, t FROM plays WHERE play = ? AND t IS NOT NULL", (play,)).fetchone()
        return row

    def seen(self, play, wall, t):
        """The play was at game time t at this unix time. If it was further before, an older save was loaded: rewind."""
        with self.lock, self.db:
            last = self.clock(play)
            if last and wall < last[0]:
                return                                              # old news, says nothing about now
            if last and t < last[1] - BACK:
                self.rewind(play, t)
            self.db.execute("UPDATE plays SET wall = ?, t = ? WHERE id = ?", (wall, t, self._id(play)))

    def rewind(self, play, t):
        """Forget everything after t: it did not happen in the save that is played now."""
        with self.lock, self.db:
            p = self._id(play)
            for table in ("rates", "stock", "visits", "deals", "saves"):
                self.db.execute(f"DELETE FROM {table} WHERE play = ? AND t > ?", (p, t))
            self.db.execute("UPDATE plays SET t = min(t, ?1), merged = min(merged, ?1 / ?2 * ?2) WHERE id = ?3", (t, MERGE, p))

    # ---------------------------------------------------------------- live figures of a play that was not known yet

    def drop(self, play):
        with self.lock, self.db:
            p = self._id(play)
            for table in ("rates", "stock", "visits", "deals", "saves"):
                self.db.execute(f"DELETE FROM {table} WHERE play = ?", (p,))

    def adopt(self, play, shift=0):
        """The figures under TEMP belong to this play; its clock is `shift` ahead of the one they were stored with."""
        with self.lock, self.db:
            for table in ("rates", "stock"):
                self.db.execute(f"UPDATE OR REPLACE {table} SET play = ?, t = t + ? WHERE play = ?", (self._id(play), shift, self._id(TEMP)))

    def release(self, play, since):
        """Opposite of adopt(): live figures from `since` on go back to TEMP (their clock turned out to be wrong)."""
        with self.lock, self.db:
            self.db.execute("UPDATE OR REPLACE rates SET play = ? WHERE play = ? AND t >= ? AND live",
                            (self._id(TEMP), self._id(play), since))

    # ---------------------------------------------------------------- compaction

    def compact(self, play):
        """Merge points older than 8 hours to 10-minute means. Worth doing about once per hour of game time."""
        with self.lock, self.db:
            p = self._id(play)
            newest, start = self.db.execute("SELECT t, merged FROM plays WHERE id = ?", (p,)).fetchone()
            end = ((newest or 0) - FINE) // MERGE * MERGE
            if end - start < 6 * MERGE:
                return
            span, middle = "WHERE play = ? AND t >= ? AND t < ?", f"t / {MERGE} * {MERGE} + {MERGE // 2}"
            for table, values in (
                    ("rates", "sum(prod * n) / sum(n), sum(cons * n) / sum(n), sum(prod_max * n) / sum(n), "
                              "sum(cons_max * n) / sum(n), sum(n), max(live)"),
                    ("stock", "avg(amount)")):
                rows = self.db.execute(f"SELECT play, island, {middle}, good, {values} FROM {table} {span} "
                                       f"GROUP BY island, t / {MERGE}, good", (p, start, end)).fetchall()
                self.db.execute(f"DELETE FROM {table} {span}", (p, start, end))
                if rows:
                    self.db.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * len(rows[0]))})", rows)
            self.db.execute("UPDATE plays SET merged = ? WHERE id = ?", (end, p))

    # ---------------------------------------------------------------- reading

    def rates(self, play, island, since):
        """All goods of an island: rows (t, good, prod, cons, prod_max, cons_max, n, live), oldest first."""
        with self.lock:
            return self.db.execute("SELECT t, good, prod, cons, prod_max, cons_max, n, live FROM rates "
                                   "WHERE play = ? AND island = ? AND t >= ? ORDER BY t", (self._id(play), island, since)).fetchall()

    def imports(self, play, island, after, until):
        """{good: tons in minus tons out} by own trade routes with after < t <= until."""
        return self._visited(play, island, after, until, "r%")

    def traded(self, play, island, after, until):
        """{good: tons bought minus tons sold} with others, who come to the trading post."""
        return self._visited(play, island, after, until, "t%")

    def _visited(self, play, island, after, until, source):
        with self.lock:
            return dict(self.db.execute("SELECT good, sum(amount) FROM visits WHERE play = ? AND island = ? AND t > ? AND t <= ? "
                                        "AND source LIKE ? GROUP BY good", (self._id(play), island, after, until, source)))

    def series(self, play, island, good, since=0):
        """One good: {"rates": [(t, prod, cons, n)], "stock": [(t, amount)], "visits": [(t, amount by own routes)], "saves": [t],
        "deals": [(t, source, amount, money or None)] with others."""
        with self.lock:
            p, one = self._id(play), "FROM {} WHERE play = ? AND island = ? AND t >= ? AND good = ? ORDER BY t"
            args = (p, island, since, good)
            deals = ("SELECT t, source, amount, money FROM visits LEFT JOIN deals USING (play, island, t, source, good) "
                     "WHERE play = ? AND island = ? AND t >= ? AND good = ? AND source LIKE 't%' ORDER BY t")
            return {"deals": self.db.execute(deals, args).fetchall(),
                    "rates": self.db.execute("SELECT t, prod, cons, n " + one.format("rates"), args).fetchall(),
                    "stock": self.db.execute("SELECT t, amount " + one.format("stock"), args).fetchall(),
                    "visits": self.db.execute("SELECT t, CASE WHEN source LIKE 'r%' THEN amount ELSE 0 END " + one.format("visits"), args).fetchall(),
                    "saves": [t for t, in self.db.execute("SELECT t FROM saves WHERE play = ? AND t >= ? ORDER BY t", (p, since))]}
