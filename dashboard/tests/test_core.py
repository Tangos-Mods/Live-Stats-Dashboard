"""Tests for history.py, model.py, server.py and dashboard.pyw. Run from the project folder: python -m unittest tests.test_core

Everything here is invented and works without the game. Nothing opens a browser or uses the real port.
"""
import ctypes
import http.client
import http.server
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from ctypes import wintypes
from pathlib import Path
from unittest import mock

HOME = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOME))

import model as model_module
from history import MINUTE, TEMP, History
from model import Model, resample, smooth
from server import Events, Server

_loader = importlib.machinery.SourceFileLoader("dashboard", str(HOME / "dashboard.pyw"))
dashboard = importlib.util.module_from_spec(importlib.util.spec_from_loader("dashboard", _loader))
_loader.exec_module(dashboard)

M = MINUTE
HOUR = 60 * M
A, B = 8644, 9476                   # two islands
WHEAT, FLOUR, BREAD, COAL, WOOD, OIL = 2069, 2119, 2137, 2085, 2077, 2149

DATA = {
    "goods": {str(g): {"name": n, "icon": f"{g}.png"} for g, n in (
        (WHEAT, "Weizen"), (FLOUR, "Mehl"), (BREAD, "Brot"), (COAL, "Kohle"), (WOOD, "Holz"), (OIL, "Öl"))},
    "buildings": {
        "1": {"name": "Weizenhof", "cycle_ms": 60000, "out": {"2069": 1}, "in": {}, "fuel": {}},
        "2": {"name": "Mühle", "cycle_ms": 60000, "out": {"2119": 1}, "in": {"2069": 1}, "fuel": {}},
        "3": {"name": "Bäckerei", "cycle_ms": 60000, "out": {"2137": 1}, "in": {"2119": 1}, "fuel": {"2085": 0.5}},
        "4": {"name": "Köhler", "cycle_ms": 60000, "out": {"2085": 1}, "in": {"2077": 2}, "fuel": {}},
        "5": {"name": "Holzfäller", "cycle_ms": 60000, "out": {"2077": 1}, "in": {}, "fuel": {}},
        "6": {"name": "Kohlemine", "cycle_ms": 60000, "out": {"2085": 4}, "in": {}, "fuel": {"2149": 1}},
        "7": {"name": "Ölpresse", "cycle_ms": 60000, "out": {"2149": 1}, "in": {}, "fuel": {"2085": 0.5}}},
    "texts": {}, "sessions": {"3245": "Latium", "6627": "Albion"}, "traders": {"27079": "Prokurator"}}


def message(key, t, goods, name="Silvanium", session=3245):
    return {"type": "island", "key": key, "session": session, "name": name, "t": t,
            "goods": {g: [*v, *(v if len(v) == 2 else ())][:4] + [1] for g, v in goods.items()}}


def saved_island(key=A, name="Silvanium", session=3245, capacity=600, stock=None, stock_history=(), visits=(), history=(), deals=(), **factories):
    empty = {k: {} for k in ("out_now", "in_now", "out_max", "in_max", "paused_out", "paused_in", "buildings")}
    text = lambda d: {str(k): v for k, v in d.items()}
    return {"key": key, "session": session, "name": name, "capacity": capacity, "stock": text(stock or {}),
            "stock_history": [[t, text(g)] for t, g in stock_history], "visits": [[t, s, text(g)] for t, s, g in visits],
            "deals": [[t, s, text(g)] for t, s, g in deals],
            "history": [[t, text(g)] for t, g in history], "factories": {**empty, **{k: text(v) for k, v in factories.items()}}}


def saved(clock, wall, *islands, play="1-1", name="Pompeia"):
    # through JSON, as in the real app
    return json.loads(json.dumps({"play": {"id": play, "name": name}, "file": "Autosave 1.a8s", "saved": wall, "clock": clock,
                                  "islands": list(islands or [saved_island()])}))


class Base(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.history = History(self.folder / "history.db")
        self.model = Model(self.history, DATA)

    def tearDown(self):
        self.history.close()
        shutil.rmtree(self.folder, ignore_errors=True)

    def figures(self, good, key=A):
        return self.model.good(key, good, "1h")["good"]

    def listed(self, key=A):
        return self.model.state(key)["island"]["goods"]

    def count(self, table, play="1-1", where="1"):
        return self.history.db.execute(f"SELECT count(*) FROM {table} JOIN plays ON plays.id = {table}.play "
                                       f"WHERE plays.play = ? AND {where}", (play,)).fetchone()[0]


class Figures(Base):
    def test_mean_of_the_last_ten_minutes(self):
        for i, prod in enumerate((9, 9, 0, 6, 6, 0, 6)):                    # one point every 2 minutes, t = 0 .. 12 min
            self.model.on_pipe(message(A, HOUR + i * 2 * M, {BREAD: (prod, 3, 6, 4)}), 1000 + i * 120)
        bread = self.figures(BREAD)
        self.assertEqual(bread["prod"], 3.6)                                # (0+6+6+0+6)/5: the point 10 minutes ago is out
        self.assertEqual((bread["cons"], bread["prod_max"], bread["cons_max"], bread["balance"]), (3, 6, 4, 0.6))
        self.assertEqual((bread["imports"], bread["stock"], bread["shortage"]), (None, None, False))
        self.assertEqual(self.model.state(A)["island"]["source"], "live")
        self.assertEqual(bread["spark"][-1], bread["balance"])

    def test_empty_first_round_is_not_zero(self):
        self.model.on_pipe(message(A, 19000, {}), 1000)
        self.assertEqual(self.model.state(A), {"islands": [], "island": None})
        self.model.on_pipe(message(A, 30 * HOUR, {BREAD: (2, 1)}), 1060)    # the game time jumps after the empty round
        self.assertEqual(self.figures(BREAD)["prod"], 2)

    def test_imports_use_exactly_thirty_minutes_before_the_save(self):
        clock = 5 * HOUR
        self.model.on_save(saved(clock, 1000, saved_island(visits=[
            (clock - 30 * M, "r1", {BREAD: 1000}), (clock - 30 * M + 1, "r1", {BREAD: 30}), (clock - 10 * M, "r2", {BREAD: -6}),
            (clock, "r1", {BREAD: 6, 1010017: 500})])))
        self.assertEqual(self.figures(BREAD)["imports"], 1.0)
        self.assertEqual([g["id"] for g in self.listed()], [BREAD])         # money is no good
        self.model.on_pipe(message(A, clock + 9 * M, {BREAD: (0, 1)}), 1540)    # later live figures do not move the window
        self.assertEqual(self.figures(BREAD)["imports"], 1.0)

    def test_sales_to_others_are_no_imports(self):
        clock = 5 * HOUR
        self.model.on_save(saved(clock, 1000, saved_island(visits=[
            (clock - 10 * M, "r1", {BREAD: 30}), (clock - 5 * M, "t27079", {BREAD: -42, COAL: -6})], stock={BREAD: 100})))
        self.assertEqual((self.figures(BREAD)["imports"], self.figures(BREAD)["sold"]), (1.0, 42))
        self.assertEqual((self.figures(COAL)["imports"], self.figures(COAL)["sold"]), (0, 6))       # listed although only sold
        curve = self.model.good(A, BREAD, "15m")["curve"]
        self.assertNotIn(-0.4, curve["imports"])                            # 30 by route, not 30 - 42

    def test_the_curve_says_who_traded_what_for_how_much(self):
        clock = 5 * HOUR
        self.model.on_save(saved(clock, 1000, saved_island(
            visits=[(clock - HOUR, "t27079", {BREAD: 8}), (clock - 10 * M, "r1", {BREAD: 30}), (clock - 5 * M, "t27079", {BREAD: -42}),
                    (clock - M, "t5", {BREAD: -2})],
            deals=[(clock - HOUR, "t27079", {BREAD: 90}), (clock - 5 * M, "t27079", {BREAD: 384})], stock={BREAD: 100})))
        curve = lambda span: self.model.good(A, BREAD, span)["curve"]["deals"]
        self.assertEqual(curve("15m"), [{"t": clock - 5 * M, "name": "Prokurator", "tons": -42, "money": 384},
                                        {"t": clock - M, "name": None, "tons": -2, "money": None}])      # unknown: no price, no name
        self.assertEqual(curve("4h")[0], {"t": clock - HOUR, "name": "Prokurator", "tons": 8, "money": 90})
        self.history.rewind("1-1", clock - 2 * M)
        self.assertEqual(self.count("deals", where=f"deals.t > {clock - 2 * M}"), 0)

    def test_sales_cause_no_shortage_but_purchases_end_one(self):
        clock = 5 * HOUR
        for i, (prod, cons, tons, expected) in enumerate(((2, 2, -60, False), (1, 2, 30, False), (1, 2, 0, True))):
            with self.subTest(tons=tons):
                self.model.forget_play()
                self.model.on_save(saved(clock, 1000, saved_island(
                    stock={BREAD: 100}, visits=[(clock - M, "t1", {BREAD: tons})], history=[(clock - M, {BREAD: (prod, cons, 100)})]),
                    play=f"play {i}"))
                self.assertIs(self.figures(BREAD)["shortage"], expected)

    def test_shortage(self):
        clock = 5 * HOUR
        cases = [  # prod, cons, tons in 30 minutes, stock, shortage
            (1, 2, 0, 100, True), (1, 2, 30, 100, False), (1, 2, 27, 100, True), (1, 1.05, 0, 100, False), (1, 1.06, 0, 100, True),
            (3, 2, -60, 100, False), (0, 0, -60, 100, False), (1, 2, -60, 100, True),       # surplus that is sent away is no shortage
            (1, 2, 0, 570, False), (1, 2, 0, 569, True), (1, 2, -60, 600, False)]
        for i, (prod, cons, tons, stock, expected) in enumerate(cases):
            with self.subTest(case=cases[i]):
                self.model.forget_play()
                self.model.on_save(saved(clock, 1000, saved_island(
                    stock={BREAD: stock}, visits=[(clock - M, "r", {BREAD: tons})], history=[(clock - M, {BREAD: (prod, cons, stock)})]),
                    play=f"play {i}"))
                self.assertIs(self.figures(BREAD)["shortage"], expected)

    def test_full_storage_needs_a_known_capacity(self):
        self.model.on_save(saved(HOUR, 1000, saved_island(capacity=None, stock={BREAD: 9999}, history=[(HOUR, {BREAD: (1, 2, 9999)})])))
        self.assertTrue(self.figures(BREAD)["shortage"])

    def test_granary(self):
        island = saved_island(capacity=100, stock={BREAD: 100, WHEAT: 100}, history=[(HOUR, {BREAD: (1, 2, 0), WHEAT: (1, 2, 0)})])
        self.model.on_save(saved(HOUR, 1000, {**island, "capacity_goods": {str(WHEAT): 300}}))
        self.assertEqual([(g["name"], g["capacity"], g["shortage"]) for g in self.listed()], [("Weizen", 300, True), ("Brot", 100, False)])

    def test_order_and_selection(self):
        self.model.on_save(saved(HOUR, 1000, saved_island(visits=[(HOUR, "r", {COAL: 30, 999: 3})], out_max={WHEAT: 2}, history=[
            (HOUR, {BREAD: (1, 2, 0), FLOUR: (0, 5, 0), OIL: (3, 1, 0), WOOD: (0, 0, 0), COAL: (1, 1, 0)})])))
        goods = self.listed()
        self.assertEqual([g["name"] for g in goods], ["Mehl", "Brot", "#999", "Kohle", "Öl", "Weizen"])     # no wood: all zero
        self.assertEqual([g["shortage"] for g in goods], [True, True, False, False, False, False])
        self.assertEqual(self.model.state(A)["islands"], [{"key": A, "name": "Silvanium", "province": "Latium", "shortages": 2}])

    def test_without_pipe(self):
        """Snapshots for the present, buildings for the possible rate; what residents use stays."""
        self.model.on_save(saved(2 * HOUR, 1000, saved_island(
            history=[(HOUR, {BREAD: (9, 9, 9)}), (2 * HOUR - M, {BREAD: (2, 5, 9), OIL: (3, 0, 1)})],
            out_now={BREAD: 2}, in_now={BREAD: 1}, out_max={BREAD: 4, OIL: 1}, in_max={BREAD: 3})))
        bread, oil = self.figures(BREAD), self.figures(OIL)
        self.assertEqual([bread[k] for k in ("prod", "cons", "prod_max", "cons_max")], [2, 5, 4, 7])
        self.assertEqual((oil["prod"], oil["prod_max"]), (3, 3))
        self.assertEqual(self.model.state(A)["island"]["source"], "save")
        self.assertEqual(bread["spark"][-1], -3)

    def test_island_without_snapshots(self):
        self.model.on_save(saved(M, 1000, saved_island(out_now={BREAD: 2}, in_now={FLOUR: 2}, out_max={BREAD: 2}, in_max={FLOUR: 2})))
        self.assertEqual((self.figures(BREAD)["prod"], self.figures(FLOUR)["cons"]), (2, 2))

    def test_paused_buildings_count_as_possible(self):
        self.model.on_save(saved(HOUR, 1000, saved_island(out_max={BREAD: 6}, paused_out={BREAD: 2, OIL: 1}, paused_in={FLOUR: 2})))
        self.model.on_pipe(message(A, HOUR + M, {BREAD: (4, 0, 4, 0)}), 1060)
        self.assertEqual([self.figures(g)["prod_max"] for g in (BREAD, OIL)] + [self.figures(FLOUR)["cons_max"]], [6, 1, 2])
        model_module.PIPE_COUNTS_PAUSED = True
        try:
            self.model.set_data(DATA)
            self.assertEqual(self.figures(BREAD)["prod_max"], 4)
        finally:
            model_module.PIPE_COUNTS_PAUSED = False

    def test_live_figures_give_way_to_a_much_newer_save(self):
        self.model.on_save(saved(HOUR, 1000))
        self.model.on_pipe(message(A, HOUR + M, {BREAD: (4, 1)}), 1060)
        island = saved_island(history=[(2 * HOUR, {BREAD: (7, 1, 0)})])
        self.model.on_save(saved(HOUR + 10 * M, 1600, island))
        self.assertEqual(self.model.state(A)["island"]["source"], "live")
        self.model.on_save(saved(2 * HOUR, 4600, island))
        self.assertEqual((self.model.state(A)["island"]["source"], self.figures(BREAD)["prod"]), ("save", 7))


class LiveMod(Base):
    def feed(self, start, seconds, figures, key=A, wall=1000, step=1):
        for i in range(0, seconds, step):
            f = figures(i) if callable(figures) else figures
            self.model.on_live({"type": "live", "key": key, "session": 3245, "name": "Silvanium", "t": start + i * 1000, "current": True, "goods": f}, wall + i)

    def test_figures_are_shown_as_they_come(self):
        self.feed(HOUR, 1, {BREAD: [5, 3, 8, 3, 40, 200]})
        g = self.figures(BREAD)
        self.assertEqual([g[k] for k in ("prod", "cons", "prod_max", "cons_max", "balance", "stock", "capacity", "shortage")], [5, 3, 8, 3, 2, 40, 200, False])
        self.feed(HOUR + 1000, 1, {BREAD: [0, 3, 8, 3, 39, 200]})
        self.assertEqual((self.figures(BREAD)["prod"], self.figures(BREAD)["stock"]), (0, 39))
        self.assertEqual(self.model.state(A)["island"]["source"], "live")

    def test_shortage_does_not_flicker(self):
        # every ten seconds the building stands still for one second: on average there is more than enough
        self.feed(HOUR, 150, lambda i: {BREAD: [0 if i % 10 == 9 else 5, 3, 5, 3, 40, 200]})
        self.assertEqual((self.figures(BREAD)["prod"], self.figures(BREAD)["shortage"]), (0, False))
        self.feed(HOUR + 150_000, 90, {BREAD: [1, 3, 5, 3, 40, 200]}, wall=1150)
        self.assertTrue(self.figures(BREAD)["shortage"])
        self.feed(HOUR + 240_000, 90, {BREAD: [1, 3, 5, 3, 195, 200]}, wall=1240)       # full storage
        self.assertFalse(self.figures(BREAD)["shortage"])

    def test_one_mean_per_minute_goes_into_the_history(self):
        self.model.on_save(saved(HOUR, 1000, saved_island(paused_out={BREAD: 2}, out_max={BREAD: 8})))
        self.feed(HOUR, 180, lambda i: {BREAD: [4 if i % 2 else 6, 3, 8, 3, 40 + i // 60, 200]}, wall=1000)
        rows = [r for r in self.history.rates("1-1", A, 0) if r[7]]
        self.assertEqual([(r[0], r[2], r[3], r[4]) for r in rows], [(HOUR + M - 1, 5, 3, 6), (HOUR + 2 * M - 1, 5, 3, 6)])   # 2 of 8 are paused
        self.assertEqual(self.figures(BREAD)["prod_max"], 8)
        stock = dict(self.history.series("1-1", A, BREAD)["stock"])
        self.assertEqual((stock[HOUR], stock[HOUR + M]), (40, 41))

    def test_island_in_turn_and_save_in_between_are_no_rewind(self):
        self.model.on_save(saved(HOUR, 1000))
        self.feed(HOUR, 119, {BREAD: [5, 3, 5, 3, 40, 200]}, step=7)
        self.model.on_save(saved(HOUR + 119_000, 1119))
        before = self.count("saves")
        self.feed(HOUR + 119_000, 130, {BREAD: [5, 3, 5, 3, 40, 200]}, step=9, wall=1119)
        self.assertEqual((self.count("saves"), self.model.play), (before, "1-1"))

    def test_mod_goes_before_the_pipe_and_the_pipe_takes_over(self):
        self.feed(HOUR, 61, {BREAD: [5, 3, 5, 3, 40, 200]})
        self.model.on_pipe(message(A, HOUR + M, {BREAD: (1, 1)}), 1061)
        self.assertEqual(self.figures(BREAD)["prod"], 5)
        for i in range(1, 8):
            self.model.on_pipe(message(A, HOUR + M + i * 2 * M, {BREAD: (1, 1)}), 1061 + i * 120)
        self.assertEqual(self.figures(BREAD)["prod"], 1)

    def play_on(self, minutes, mod=None, pause=(), islands=(A,), pipe=(A,)):
        """The game runs: every second a line of the mod (its clock: mod(ms since the start)), every 2 minutes a round of
        the pipe, every 5 a save. While it is paused, only the pipe goes on. Counts how often no save was known."""
        mod, start, clock, lost = mod or (lambda ms: 9 * HOUR + ms), 100_000, 9 * HOUR, 0
        ms = 0
        self.model.forget_play()
        both = saved_island(), saved_island(B, "Capitoline")
        self.model.on_save(saved(clock, start - 9999, *both), loaded_at=start - 20)
        for i in range(minutes * 60):
            wall = start + i
            if i % 120 == 0:
                for key in pipe:
                    self.model.on_pipe(message(key, clock + ms, {BREAD: (1, 1)}), wall)
            if not any(a <= i < b for a, b in pause):
                ms += 1000
                key = islands[i % len(islands)]
                self.model.on_live({"type": "live", "key": key, "session": 3245, "name": "Silvanium", "t": int(mod(ms)), "current": key == A,
                                    "goods": {BREAD: [5, 3, 5, 3, 40, 200]}}, wall)
                if ms % (5 * M) == 0:
                    self.model.on_save(saved(clock + ms, wall, *both))
            lost += self.model.save is None
        return lost, clock + ms

    def check_minutes(self, end, minutes, key=A):
        rows = [r for r in self.history.rates("1-1", key, 0) if r[7] and r[2] == 5]
        self.assertAlmostEqual(len(rows), minutes, delta=2)
        self.assertAlmostEqual(rows[-1][0], end, delta=1.6 * M)
        self.assertLess(max(b[0] - a[0] for a, b in zip(rows, rows[1:])), 2.1 * M)

    def test_long_game_with_the_same_clock(self):
        lost, end = self.play_on(40, pause=[(700, 1100)], islands=(A, B))
        self.assertEqual((lost, self.model.ahead, self.model.offset), (0, 0, 0))
        self.check_minutes(end, 33)
        self.check_minutes(end, 33, B)

    def test_long_game_with_another_clock(self):
        # hours behind and 6 percent slower, as the play time is
        lost, end = self.play_on(60, mod=lambda ms: 5 * HOUR + .94 * ms, pause=[(700, 1100)])
        self.assertEqual((lost, self.model.offset), (0, 0))
        self.assertAlmostEqual(self.model.ahead, 4 * HOUR + .06 * 53 * M, delta=M)
        self.check_minutes(end, 50)

    def test_dashboard_started_in_the_middle_of_a_game_with_another_clock(self):
        self.feed(5 * HOUR, 8, {BREAD: [5, 3, 5, 3, 40, 200]}, wall=5000)
        self.assertEqual(self.figures(BREAD)["prod"], 5)
        self.model.on_save(saved(9 * HOUR, 5000 - 180))                       # written 3 minutes before
        self.assertAlmostEqual(self.model.ahead, 4 * HOUR + 3 * M, delta=1000)
        self.feed(5 * HOUR + 8000, 120, {BREAD: [5, 3, 5, 3, 40, 200]}, wall=5008)
        self.assertIsNotNone(self.model.save)
        self.assertEqual(self.model.state(A)["island"]["source"], "live")

    def test_island_that_only_the_pipe_reports(self):
        self.play_on(10, pipe=(A, B))
        self.assertEqual((self.figures(BREAD, B)["prod"], self.figures(BREAD)["prod"]), (1, 5))
        self.assertGreater(len([r for r in self.history.rates("1-1", B, 9 * HOUR) if r[7]]), 3)

    def test_curve_stays_when_another_island_changes(self):
        self.play_on(3, islands=(A, B))
        curve = self.model.good(A, BREAD, "1h")["curve"]
        self.model.on_pipe(message(B, 9 * HOUR + 4 * M, {BREAD: (1, 1)}), 100_240)
        self.assertIs(self.model.good(A, BREAD, "1h")["curve"], curve)

    def test_demolished_building_and_older_save(self):
        self.feed(HOUR, 61, {BREAD: [5, 3, 5, 3, 40, 200], WHEAT: [1, 0, 1, 0, 5, 200]})
        self.feed(HOUR + 61_000, 1, {BREAD: [5, 3, 5, 3, 40, 200]}, wall=1061)
        self.assertEqual(self.figures(WHEAT)["prod"], 0)
        self.feed(HOUR - 30 * M, 1, {BREAD: [2, 3, 5, 3, 40, 200]}, wall=1062)
        self.assertEqual(self.figures(BREAD)["prod"], 2)


class Clock(Base):
    def rounds(self, start, wall, n=5, key=A, value=5):
        for i in range(n):
            self.model.on_pipe(message(key, start + i * 2 * M, {BREAD: (value, 1)}), wall + i * 120)

    def times(self, play="1-1", key=A):
        return [r[0] for r in self.history.rates(play, key, 0) if r[7]]

    def test_live_figures_wait_for_their_play(self):
        self.rounds(HOUR, 1000)
        self.assertEqual(self.figures(BREAD)["prod"], 5)                    # shown at once
        self.model.on_save(saved(HOUR + 7 * M, 1000 + 7 * 60))
        self.assertEqual(self.times(), [HOUR + i * 2 * M for i in range(5)])
        self.assertEqual((self.count("rates", TEMP), self.model.offset), (0, 0))

    def test_older_save_loaded_according_to_the_log(self):
        old = saved(HOUR, 1000, saved_island(visits=[(HOUR - M, "r", {BREAD: 5})], stock_history=[(HOUR - M, {BREAD: 1})]))
        self.model.on_save(old)
        self.rounds(HOUR + M, 1060, 20)
        self.model.on_save(saved(HOUR + 41 * M, 3460, saved_island(visits=[(HOUR + 30 * M, "r", {BREAD: 7})], stock={BREAD: 9})))
        self.model.forget_play()                                            # what the app does when the log reports a load
        self.model.on_save(old, loaded_at=5000)
        self.assertEqual(self.times(), [])
        self.assertEqual([self.count(t, where=f"{t}.t > {HOUR}") for t in ("rates", "stock", "visits", "saves")], [0] * 4)
        self.assertEqual((self.count("visits"), self.history.clock("1-1")), (1, (5000, HOUR)))
        self.rounds(HOUR + M, 5060, 2)
        self.assertEqual(self.times(), [HOUR + M, HOUR + 3 * M])

    def test_older_save_seen_only_by_the_pipe(self):
        self.model.on_save(saved(3 * HOUR, 1000))
        self.rounds(3 * HOUR + M, 1060, 10)
        self.rounds(HOUR, 9000, 3, value=8)
        self.assertEqual(self.model.play, TEMP)                             # nothing is thrown away before a save confirms it
        self.assertEqual((len(self.times()), self.figures(BREAD)["prod"]), (10, 8))
        self.model.on_save(saved(HOUR + 4 * M, 9240))
        self.assertEqual(self.times(), [HOUR, HOUR + 2 * M, HOUR + 4 * M])

    def test_older_save_seen_only_by_the_next_save(self):
        self.model.on_save(saved(3 * HOUR, 1000, saved_island(stock={BREAD: 1})))
        self.model.on_save(saved(3 * HOUR - M, 1100, saved_island(stock={BREAD: 1})))   # one minute is no load
        self.assertEqual(self.count("stock"), 2)
        self.model.on_save(saved(HOUR, 1200, saved_island(stock={BREAD: 1})))
        self.assertEqual(self.count("stock"), 1)

    def test_save_that_is_older_than_the_live_figures_is_no_rewind(self):
        self.model.on_save(saved(HOUR, 1000))
        self.rounds(HOUR + 2 * M, 1120, 4)
        self.model.on_save(saved(HOUR + 3 * M, 1180))                       # written before the last rounds, read after them
        self.assertEqual(len(self.times()), 4)

    def test_two_plays(self):
        self.model.on_save(saved(3 * HOUR, 1000))
        self.rounds(3 * HOUR + M, 1060, 3)
        self.model.forget_play()
        self.rounds(HOUR, 2000, 2, B, 7)
        self.model.on_save(saved(HOUR + 2 * M, 2130, saved_island(B, "Capitoline"), play="2-2", name="Marcia"), 1900)
        self.assertEqual([i["name"] for i in self.model.state(None)["islands"]], ["Capitoline"])
        self.assertEqual((len(self.times()), self.times("2-2", B)), (3, [HOUR, HOUR + 2 * M]))
        self.model.forget_play()
        self.model.on_save(saved(3 * HOUR + 5 * M, 1310), loaded_at=9000)
        self.assertEqual((self.model.save["play"]["name"], self.figures(BREAD)["prod"], len(self.times())), ("Pompeia", 5, 3))

    def test_false_time_of_the_pipe_deletes_nothing(self):
        """Any program can offer a pipe with the game's name. Only a save may say that an older one was loaded."""
        self.model.on_save(saved(3 * HOUR, 1000))
        self.rounds(3 * HOUR + M, 1060, 10)
        for i, t in enumerate((0, 900 * HOUR)):
            self.model.on_pipe(message(B, t, {BREAD: (1, 1)}), 2260 + 600 * i)
            self.model.on_save(saved(3 * HOUR + (25 + 10 * i) * M, 2500 + 600 * i))
            self.assertEqual((len(self.times()), self.history.clock("1-1")[1]), (10, 3 * HOUR + (25 + 10 * i) * M))

    def test_play_changed_without_notice(self):
        self.model.on_save(saved(HOUR, 1000))
        self.rounds(HOUR + M, 1060, 3)
        self.model.on_save(saved(HOUR + 6 * M, 1360, play="2-2"))
        self.assertEqual((len(self.times()), len(self.times("2-2"))), (0, 3))

    def test_pipe_clock_differs(self):
        self.rounds(50 * HOUR, 1000, 5)                                     # the pipe says 50 h, the save 3 h
        self.model.on_save(saved(3 * HOUR, 1000 + 5 * 60))
        self.assertEqual(self.model.offset, -47 * HOUR - 5 * M)
        self.assertEqual(self.times(), [3 * HOUR + (i * 2 - 5) * M for i in range(5)])
        self.assertEqual((self.model.state(A)["island"]["source"], self.figures(BREAD)["prod"]), ("live", 5))
        self.rounds(50 * HOUR + 10 * M, 1600, 2)
        self.model.on_save(saved(3 * HOUR + 8 * M, 1000 + 13 * 60))         # agrees now: nothing moves
        self.assertEqual((self.model.offset, len(self.times())), (-47 * HOUR - 5 * M, 7))

    def test_pipe_clock_differs_after_the_play_was_known(self):
        self.model.on_save(saved(3 * HOUR, 1000))
        self.rounds(3 * HOUR + 20 * M, 90_000, 3)                           # a day later: no reason to doubt it yet
        self.assertEqual((self.model.play, len(self.times())), ("1-1", 3))
        self.model.on_save(saved(3 * HOUR + 3 * M, 90_000 + 180))
        self.assertEqual((self.model.offset, self.times()), (-20 * M, [3 * HOUR, 3 * HOUR + 2 * M, 3 * HOUR + 4 * M]))

    def test_pipe_clock_within_five_minutes(self):
        self.rounds(HOUR, 1000, 5)
        self.model.on_save(saved(HOUR + 9 * M, 1000 + 5 * 60))
        self.assertEqual(self.model.offset, 0)

    def test_play_and_clock_survive_a_restart(self):
        self.model.on_save(saved(HOUR, 1000))
        self.rounds(HOUR + M, 1060, 4)
        self.history.close()
        self.history = History(self.folder / "history.db")
        self.model = Model(self.history, DATA)
        self.model.on_save(saved(HOUR, 1000))
        self.assertEqual((len(self.times()), self.figures(BREAD)["prod"]), (4, 5))


class Store(Base):
    def test_visits_of_overlapping_saves_count_once(self):
        first = [(HOUR + i * M, "route 7", {BREAD: 10, OIL: -4}) for i in range(5)]
        self.model.on_save(saved(HOUR + 5 * M, 1000, saved_island(visits=first)))
        more = first[2:] + [(HOUR + 4 * M, "route 8", {BREAD: 10}), (HOUR + 9 * M, "route 7", {BREAD: 10}), (HOUR + 9 * M, "route 7", {BREAD: 5})]
        self.model.on_save(saved(HOUR + 10 * M, 1300, saved_island(visits=more)))
        self.model.on_save(saved(HOUR + 10 * M, 1300, saved_island(visits=more)))
        self.assertEqual(self.history.imports("1-1", A, 0, 9 * HOUR), {BREAD: 75, OIL: -20})

    def test_visit_that_was_still_going_on(self):
        self.model.on_save(saved(HOUR, 1000, saved_island(visits=[(HOUR, "r", {BREAD: 10})])))
        self.model.on_save(saved(HOUR + M, 1060, saved_island(visits=[(HOUR, "r", {BREAD: 40})])))
        self.assertEqual(self.history.imports("1-1", A, 0, 9 * HOUR), {BREAD: 40})

    def test_compaction_keeps_means(self):
        values = [(i * 7) % 11 for i in range(600)]                         # 20 hours, one point every 2 minutes
        for i, v in enumerate(values):
            self.history.add_island("p", message(A, i * 2 * M, {BREAD: (v, 1, 11, 1)}))
        stock = saved_island(stock_history=[(i * M, {BREAD: i % 10}) for i in range(1200)])
        self.history.add_save("p", saved(20 * HOUR, 0, stock))
        self.history.seen("p", 1, 20 * HOUR)
        before = self.history.series("p", A, BREAD)
        self.history.compact("p")
        after = self.history.series("p", A, BREAD)
        mean = lambda rows, i=1: sum(r[i] * (r[3] if i == 1 and len(r) > 3 else 1) for r in rows) / sum(r[3] if len(r) > 3 else 1 for r in rows)
        self.assertEqual(len(after["rates"]), 12 * 6 + 8 * 30)              # 10-minute means up to 8 hours ago, then as before
        self.assertAlmostEqual(mean(before["rates"]), mean(after["rates"]), 9)
        self.assertEqual(after["rates"][0], (5 * M, sum(values[:5]) / 5, 1, 5))
        self.assertEqual([r for r in before["rates"] if r[0] >= 12 * HOUR], after["rates"][72:])
        self.assertAlmostEqual(mean([r for r in before["stock"] if r[0] < 12 * HOUR]), mean(after["stock"][:72]), 9)
        self.history.compact("p")                                           # nothing left to do
        self.assertEqual(self.history.series("p", A, BREAD), after)

    def test_rewind_into_merged_points(self):
        for i in range(600):
            self.history.add_island("p", message(A, i * 2 * M, {BREAD: (i, 1)}))
        self.history.seen("p", 1, 20 * HOUR)
        self.history.compact("p")
        self.history.seen("p", 2, 2 * HOUR)
        self.assertEqual(max(r[0] for r in self.history.rates("p", A, 0)), HOUR + 55 * M)
        for i in range(300):
            self.history.add_island("p", message(A, 2 * HOUR + i * 2 * M, {BREAD: (i, 1)}))
        self.history.seen("p", 3, 12 * HOUR)
        self.history.compact("p")
        self.assertEqual(len(self.history.rates("p", A, 0)), 4 * 6 + 8 * 30)

    def test_snapshots_only_where_no_live_points_are(self):
        self.history.add_island("p", message(A, 65 * M, {BREAD: (2, 1)}))
        self.history.add_save("p", saved(80 * M, 0, saved_island(history=[(t * M, {BREAD: (1, 1, 50)}) for t in (50, 60, 70, 71)])))
        self.assertEqual([(r[0] // M, r[7]) for r in self.history.rates("p", A, 0)], [(50, 0), (65, 1), (71, 0)])
        self.assertEqual([t // M for t, _ in self.history.series("p", A, BREAD)["stock"]], [50, 60, 70, 71])

    def test_numbers_no_game_has(self):
        """SQLite turns NaN into NULL, and the page cannot be told about infinity: one such number would spoil a playthrough for good."""
        bad = float("nan"), float("inf"), -float("inf"), 1e300, None
        for i, value in enumerate(bad):
            goods = {BREAD: [1, 2, 3, 4], WHEAT: [value, 1, 1, 1], FLOUR: [1, value, 1, 1], COAL: [1, 1, value, 1], WOOD: [1, 1, 1, value]}
            self.history.add_island("1-1", {"key": A, "t": i * M, "goods": goods, "stock": {BREAD: value, OIL: 5}})
            island = saved_island(B, history=[(i * HOUR, {BREAD: [1, 2, 3], WHEAT: [value, 1, 1], FLOUR: [1, value, 1], COAL: [1, 1, value]})], stock_history=[(M, {WOOD: value})])
            self.history.add_save("1-1", {"clock": 9 * HOUR, "islands": [island]})
        self.assertEqual({g for t, g, *_ in self.history.rates("1-1", A, 0)}, {BREAD})
        self.assertEqual({g for t, g, *_ in self.history.rates("1-1", B, 0)}, {BREAD, COAL})
        self.assertEqual(self.count("stock", where="amount IS NULL OR abs(amount) > 1e9"), 0)
        self.assertEqual(self.count("stock", where=f"good IN ({OIL}, {BREAD})"), 5 + 5)

    def test_history_that_is_already_spoiled(self):
        self.model.on_save(saved(HOUR, 1000, saved_island(history=[(HOUR - M, {BREAD: [2, 1, 5]})])))
        for good, *values in (WHEAT, None, 1, 1, 1), (FLOUR, 1, None, 1, 1), (COAL, float("inf"), 1, 1, 1), (WOOD, 1, 1, 1, float("inf")), (OIL, 1, 1, 1e300, 1):
            self.history.db.execute("INSERT INTO rates VALUES (2,?,?,?,?,?,?,?,1,1)", (A, HOUR - M, good, *values))
            self.history.db.execute("INSERT INTO stock VALUES (2,?,?,?,?)", (A, HOUR - M, good, values[0] if good != OIL else 1e300))
        self.history.db.commit()
        self.assertEqual((self.count("rates"), self.count("stock")), (6, 6))
        self.history.close()
        self.history = History(self.folder / "history.db")
        self.model = Model(self.history, DATA)
        self.model.on_save(saved(HOUR, 1000, saved_island(history=[(HOUR - M, {BREAD: [2, 1, 5]})])))
        self.assertEqual([g["id"] for g in self.listed()], [BREAD])
        json.dumps(self.model.state(A), allow_nan=False)
        self.assertEqual((self.count("rates"), self.count("stock", where="good IN (2069, 2085, 2149)")), (1, 0))

    def test_damaged_file(self):
        path = self.folder / "bad.db"
        path.write_bytes(b"no database at all" * 100)
        with self.assertLogs("dashboard", "ERROR"):
            dashboard.open_history(path).close()
        self.assertTrue((self.folder / "bad.db.damaged").exists())


class Curves(Base):
    def test_resample(self):
        points = [(0, 0.0), (10 * M, 10.0), (30 * M, 4.0), (31 * M, 6.0)]
        times = [i * 5 * M for i in range(10)]
        self.assertEqual(resample(points, times, 5 * M), [0, 5, 10, None, None, None, 4, 6, 6, None])     # gap of 20 minutes
        self.assertEqual(resample([], times, M), [None] * 10)
        self.assertEqual(smooth([(0, 4, 1), (5 * M, 8, 3), (10 * M, 1, 1)]), [(0, 4), (5 * M, 7), (10 * M, 6.25)])

    def test_curve(self):
        clock = 100 * HOUR
        for t in range(0, clock + 1, 10 * M):
            if not 40 * HOUR < t < 50 * HOUR:
                self.history.add_island("1-1", message(A, t, {BREAD: (2, 3)}))
        self.model.on_save(saved(clock, 1000, saved_island(visits=[(clock - HOUR, "r", {BREAD: 60})], stock={BREAD: 50})))
        for span, count in (("15m", 15), ("30m", 30), ("1h", 60), ("4h", 240), ("all", 400)):
            answer = self.model.good(A, BREAD, span)
            curve = answer["curve"]
            with self.subTest(span=span):
                self.assertEqual({len(v) for k, v in curve.items() if k != "deals"}, {count})
                self.assertEqual((curve["t"][-1], curve["prod"][-1], curve["cons"][-1], curve["stock"][-1]), (clock, 2, 3, 50))
                self.assertEqual(curve["imports"][-1], 0)
        self.assertEqual({v for t, v in zip(curve["t"], curve["prod"]) if 41 * HOUR < t < 49 * HOUR}, {None})
        four = self.model.good(A, BREAD, "4h")["curve"]
        known = [(t, v) for t, v in zip(four["t"], four["imports"]) if v is not None]
        self.assertEqual(known[0][0], clock - 90 * M)                       # before that no save knows a full half hour
        self.assertEqual([t for t, v in known if v == 2], list(range(clock - HOUR, clock - 30 * M, M)))

    def test_nothing_known(self):
        self.model.on_save(saved(HOUR, 1000))
        for span in ("15m", "30m", "1h", "4h", "all"):
            self.assertEqual(set(map(tuple, self.model.good(A, BREAD, span)["curve"].values())), {()})
        self.assertIsNone(self.model.good(A, 12345, "1h"))
        self.assertIsNone(self.model.good(B, BREAD, "1h"))


class Chain(Base):
    def chain(self, good, **island):
        self.model.on_save(saved(HOUR, 1000, saved_island(**island)))
        return self.model.good(A, good, "1h")["chain"]

    @staticmethod
    def bottlenecks(node):
        return [node["good"]["name"]] * node["bottleneck"] + [n for i in node["inputs"] for n in Chain.bottlenecks(i)]

    def test_lowest_shortage_is_the_bottleneck(self):
        chain = self.chain(BREAD, buildings={1: 4, 2: 2, 3: 3, 4: 1}, history=[
            (HOUR, {BREAD: (1, 2, 0), FLOUR: (1, 2, 0), WHEAT: (5, 1, 0), COAL: (3, 1, 0), WOOD: (0, 0, 0)})])
        node = chain["node"]
        self.assertEqual((node["building"], node["count"], [i["good"]["name"] for i in node["inputs"]]), ("Bäckerei", 3, ["Mehl", "Kohle"]))
        self.assertEqual(self.bottlenecks(node), ["Mehl"])
        wood = node["inputs"][1]["inputs"][0]
        self.assertEqual((wood["building"], wood["count"], wood["good"]["prod"]), ("Holzfäller", 0, 0))         # not built here
        self.assertEqual(set(node["good"]), {"id", "name", "icon", "prod", "prod_max", "cons", "cons_max", "balance", "imports", "shortage"})
        self.assertEqual(chain["used_by"], [])
        used = self.model.good(A, FLOUR, "1h")["chain"]["used_by"]
        self.assertEqual([(u["building"], u["count"], u["out"]["name"]) for u in used], [("Bäckerei", 3, "Brot")])

    def test_input_that_is_used_up_at_once(self):
        """Wheat looks balanced only because the mill cannot take more than there is."""
        f = dict(buildings={1: 4, 2: 2, 3: 3}, out_max={FLOUR: 4, WHEAT: 2}, in_max={WHEAT: 4}, in_now={WHEAT: 2},
                 history=[(HOUR, {BREAD: (4, 4, 0), FLOUR: (2, 4, 0), WHEAT: (2, 2, 0)})])
        self.assertEqual(self.bottlenecks(self.chain(BREAD, stock={WHEAT: 0}, **f)["node"]), ["Weizen"])
        self.assertEqual(self.bottlenecks(self.chain(BREAD, stock={WHEAT: 80}, **f)["node"]), ["Mehl"])

    def test_good_that_is_not_made_here(self):
        node = self.chain(BREAD, buildings={4: 1}, history=[(HOUR, {BREAD: (0, 2, 0), COAL: (1, 3, 0)})])["node"]
        self.assertEqual((node["building"], node["count"]), ("Bäckerei", 0))
        self.assertEqual(self.bottlenecks(node), ["Brot"])                  # the coal has nothing to do with it

    def test_loop(self):
        """Coal needs oil, oil needs coal."""
        node = self.chain(COAL, buildings={6: 1, 7: 1}, history=[(HOUR, {COAL: (1, 3, 0), OIL: (1, 2, 0)})])["node"]
        oil, = node["inputs"]
        coal, = oil["inputs"]
        self.assertEqual((coal["good"]["name"], coal["inputs"], coal["building"]), ("Kohle", [], None))
        self.assertEqual(self.bottlenecks(node), ["Öl"])

    def test_endless_chain(self):
        """A mod can add goods that are all made from each other. The number of ways through them has no limit."""
        goods = range(1, 8)
        self.model.set_data({**DATA, "goods": {str(g): {"name": f"g{g}"} for g in goods}, "buildings": {
            str(g): {"name": f"b{g}", "cycle_ms": 1000, "out": {str(g): 1}, "in": {str(i): 1 for i in goods if i != g}, "fuel": {}} for g in goods}})
        count = lambda node: 1 + sum(map(count, node["inputs"]))
        self.model.on_save(saved(HOUR, 1000))
        self.assertLessEqual(count(self.model.good(A, 1, "1h")["chain"]["node"]), 400)
        self.assertGreater(count(self.model.good(A, 1, "1h")["chain"]["node"]), 100)           # and every answer has as much

    def test_two_kinds_of_makers(self):
        node = self.chain(COAL, buildings={4: 2, 6: 1})["node"]
        self.assertEqual((node["building"], node["count"], [i["good"]["name"] for i in node["inputs"]]), ("Köhler / Kohlemine", 3, ["Holz", "Öl"]))

    def test_maker_of_another_mod(self):
        """Nobody knows its province, but it stands on the island."""
        potter = {"name": "Töpfer", "out": {"2137": 1}, "in": {"2069": 1}, "fuel": {}, "regions": ["Roman"]}
        self.model.set_data({**DATA, "regions": {"3245": "Roman"}, "buildings": {
            "1": potter, "900301": {"name": "Großtöpferei", "out": {"2137": 1}, "in": {"2077": 1}, "fuel": {}}}})
        shown = lambda **built: [self.chain(BREAD, **built)["node"][k] for k in ("building", "count")]
        self.assertEqual(shown(buildings={900301: 3}), ["Großtöpferei", 3])
        self.assertEqual(shown(buildings={1: 1, 900301: 3}), ["Töpfer / Großtöpferei", 4])
        self.assertEqual(shown(), ["Töpfer", 0])

    def test_maker_of_the_province(self):
        """Latium and Albion make the same good from different things."""
        buildings = {"1": {"name": "Töpfer", "out": {"2137": 1}, "in": {"2069": 1}, "fuel": {}, "regions": ["Roman"]},
                     "2": {"name": "Töpfer", "out": {"2137": 1}, "in": {"2077": 1}, "fuel": {}, "regions": ["Celtic"]}}
        self.model.set_data({**DATA, "buildings": buildings, "regions": {"3245": "Roman", "6627": "Celtic"}})
        self.model.on_save(saved(HOUR, 1000, saved_island(A, session=6627), saved_island(B, "Roma", 3245)))
        inputs = lambda key: [i["good"]["name"] for i in self.model.good(key, BREAD, "1h")["chain"]["node"]["inputs"]]
        self.assertEqual((inputs(A), inputs(B)), (["Holz"], ["Weizen"]))


class Islands(Base):
    def test_names_and_order(self):
        self.model.on_save(saved(HOUR, 1000, saved_island(B, "Zöldhaven ", 6627), saved_island(A, "Älteste Stadt"), saved_island(1, "Birke")))
        self.assertEqual([i["name"] for i in self.model.islands()], ["Älteste Stadt", "Birke", "Zöldhaven"])
        self.model.on_pipe(message(A, HOUR + M, {BREAD: (1, 1)}, "_lteste Stadt"), 1060)
        self.assertEqual(self.model.islands()[0]["name"], "Älteste Stadt")          # the pipe cannot send umlauts
        self.model.on_pipe(message(A, HOUR + 3 * M, {BREAD: (1, 1)}, "Neustadt"), 1180)
        self.assertIn("Neustadt", [i["name"] for i in self.model.islands()])        # renamed since the save

    def test_names_with_many_gaps(self):
        same = model_module.same_name
        for sent, name in ("Silvanium", "Silvanium"), ("_lteste Stadt", "Älteste Stadt"), ("_gypten", "Aegypten"), ("Z_ldh_ven", "Zöldhäven"), ("D_", "Dü"), ("_", "Ü"), ("a_b", "a_b"), ("a_b_b", "a1b2b3b"):
            self.assertTrue(same(sent, name), sent)
        for sent, name in ("Silvanium", "Silvanium2"), ("_lteste Stadt", "lteste Stadt"), ("a_b", "ab"), ("a_a", "aa"), ("a_a", "a"), ("x_y_z", "x1z2y3"), ("_", ""), ("a_b_b", "a1b"):
            self.assertFalse(same(sent, name), sent)
        self.model.on_save(saved(HOUR, 1000, saved_island(name="a" * 90)))
        self.model.on_pipe(message(A, HOUR + M, {BREAD: (1, 1)}, "_a" * 5 + "_c"), 1060)
        start = time.perf_counter()
        self.assertEqual(self.model.islands()[0]["name"], "_a" * 5 + "_c")
        self.assertLess(time.perf_counter() - start, 0.2)

    def test_new_and_lost(self):
        self.model.on_save(saved(HOUR, 1000))
        self.model.on_pipe(message(B, HOUR + M, {BREAD: (1, 1)}, "Nova", 6627), 1060)
        self.assertEqual([(i["key"], i["province"]) for i in self.model.state(None)["islands"]], [(A, "Latium"), (B, "Albion")])
        nova = self.model.state(B)["island"]
        self.assertEqual((nova["name"], nova["goods"][0]["imports"], nova["goods"][0]["stock"]), ("Nova", None, None))
        self.model.on_save(saved(HOUR + 5 * M, 1300))                               # and gone again
        self.assertEqual([i["key"] for i in self.model.islands()], [A])
        self.assertIsNone(self.model.state(B)["island"])


class FakeApp:
    def __init__(self):
        self.events = Events()

    def state(self, wanted):
        if wanted == 13:
            raise KeyError("bug")
        return {"wanted": wanted}

    def good(self, key, good, span):
        return {"asked": [key, good, span]} if key == 1 else None

    updated = 0

    def update(self):
        self.updated += 1


class Web(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.web = self.folder / "web"
        (self.web / "icons").mkdir(parents=True)
        (self.web / "index.html").write_text("<p>Hallo", "utf-8")
        (self.web / "icons" / "1.png").write_bytes(b"png")
        (self.web / "notes.txt").write_text("not for the page")
        (self.folder / "secret.js").write_text("secret")
        self.server = Server(0, self.web)
        self.app = self.server.app = FakeApp()
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.app.events.send(None)
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.folder, ignore_errors=True)

    def ask(self, path, method="GET", host=None, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.request(method, path, body, {"Host": host or f"127.0.0.1:{self.port}", **headers})
        answer = connection.getresponse()
        data = answer.read()
        connection.close()
        return answer, data

    def test_files(self):
        for path in ("/", "/index.html"):
            answer, data = self.ask(path)
            self.assertEqual((answer.status, data, answer.getheader("Content-Type")), (200, b"<p>Hallo", "text/html; charset=utf-8"))
        self.assertTrue(answer.getheader("Server").startswith("AnnoDashboard"))
        self.assertEqual(self.ask("/icons/1.png?x=1")[1], b"png")

    def test_nothing_outside_the_folder(self):
        full = str(self.folder / "secret.js")
        for path in ("/../secret.js", "/%2e%2e/secret.js", "/icons/../../secret.js", "/..%5csecret.js", "/icons/..%2f..%2fsecret.js",
                     "//secret.js", "/" + full.replace("\\", "/"), "/" + full.replace("\\", "%5c"), "/index.html::$DATA", "/index.html%00.js",
                     "/notes.txt", "/icons", "/icons/", "/nul", "/con.js", "/missing.js", "/%ff.js", "//127.0.0.1/c$/x.js", "/.../secret.js"):
            with self.subTest(path=path):
                answer, data = self.ask(path)
                self.assertEqual(answer.status, 404)
                self.assertNotIn(b"secret", data)

    def test_own_files(self):
        """Icons and font lie among the user's own files; nothing else of those is served."""
        own = self.folder / "own"
        for name in ("icons/2.png", "fonts/a.otf", "browser/secret.js", "secret.js", "icons.js"):
            (own / name).parent.mkdir(parents=True, exist_ok=True)
            (own / name).write_bytes(b"own secret")
        self.server.own = own.resolve()
        self.assertEqual([self.ask(p)[0].status for p in ("/icons/2.png", "/fonts/a.otf", "/index.html")], [200] * 3)
        for path in ("/icons/1.png", "/browser/secret.js", "/secret.js", "/icons.js", "/icons/../secret.js", "/icons/%2e%2e/browser/secret.js"):
            self.assertEqual(self.ask(path)[0].status, 404, path)

    def test_foreign_host(self):
        for host in ("evil.example", f"evil.example:{self.port}", "127.0.0.1", f"127.0.0.1:{self.port + 1}", f"127.0.0.1:{self.port}.evil.example"):
            for path in ("/", "/api/state", "/api/events"):
                self.assertEqual(self.ask(path, host=host)[0].status, 403)
        self.assertEqual(self.ask("/api/state", host=f"localhost:{self.port}")[0].status, 200)
        with socket.create_connection(("127.0.0.1", self.port), 5) as raw:          # no Host at all
            raw.sendall(b"GET /api/state HTTP/1.0\r\n\r\n")
            self.assertIn(b" 403 ", raw.recv(100))

    def test_other_web_pages_get_nothing(self):
        """Their browser says where a request comes from. Nor can they put the page into a frame, or hold on to its window."""
        here = f"127.0.0.1:{self.port}"
        for path in "/", "/api/state", "/api/events":
            for headers in {"Origin": "https://evil.example"}, {"Origin": "null"}, {"Origin": "https://evil.example", "Upgrade": "websocket", "Connection": "Upgrade"}:
                self.assertEqual(self.ask(path, **headers)[0].status, 403, (path, headers))
        for path in "/api/state", "/api/events", "/api/good?island=1&good=2":
            for site in "cross-site", "same-site":
                self.assertEqual(self.ask(path, **{"Sec-Fetch-Site": site})[0].status, 403, (path, site))
        for headers in {"Origin": f"http://{here}"}, {"Sec-Fetch-Site": "same-origin"}, {"Sec-Fetch-Site": "none"}:
            self.assertEqual(self.ask("/api/state", **headers)[0].status, 200, headers)
        self.assertEqual(self.ask("/", **{"Sec-Fetch-Site": "cross-site"})[0].status, 200)      # a link to the page is fine
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.request("GET", "/api/events")
        for answer in self.ask("/")[0], self.ask("/icons/1.png")[0], self.ask("/api/state")[0], self.ask("/missing")[0], connection.getresponse():
            self.assertEqual([answer.getheader(h) for h in ("X-Frame-Options", "Cross-Origin-Resource-Policy", "Cross-Origin-Opener-Policy")],
                             ["DENY", "same-origin", "same-origin"])
        connection.close()

    def test_answer_that_is_no_json(self):
        self.app.state = lambda wanted: {"x": float("inf")}
        with self.assertLogs("server", "ERROR"):
            self.assertEqual(self.ask("/api/state")[0].status, 500)

    def test_only_get(self):
        for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD", "TRACE"):
            answer, _ = self.ask("/api/state", method, body=b"x" if method == "POST" else None)
            self.assertEqual(answer.status, 501 if method == "TRACE" else 405)

    def test_only_the_page_starts_an_update(self):
        """Any web page can send a POST to this PC, but its browser says where it comes from."""
        here = f"127.0.0.1:{self.port}"
        for host, headers in ((here, {}), (here, {"Origin": "https://evil.example"}), (here, {"Origin": "null"}), (here, {"Origin": f"http://localhost:{self.port}"}),
                              (f"evil.example:{self.port}", {"Origin": f"http://evil.example:{self.port}"})):
            self.assertEqual(self.ask("/api/update", "POST", host, **headers)[0].status, 403, headers)
        self.assertEqual(self.ask("/api/update")[0].status, 404)
        self.assertEqual(self.app.updated, 0)
        for host in here, f"localhost:{self.port}":
            self.assertEqual(self.ask("/api/update", "POST", host, Origin=f"http://{host}")[0].status, 200)
        self.assertEqual(self.app.updated, 2)

    def test_api(self):
        answer, data = self.ask("/api/state")
        self.assertEqual((json.loads(data), answer.getheader("Cache-Control")), ({"wanted": "auto"}, "no-store"))
        self.assertEqual(json.loads(self.ask("/api/state?island=8644")[1]), {"wanted": 8644})
        self.assertEqual(json.loads(self.ask("/api/good?island=1&good=2&range=4h")[1]), {"asked": [1, 2, "4h"]})
        for path, status in (("/api/state?island=x", 400), ("/api/good?island=1", 400), ("/api/good?island=1&good=2&range=2h", 400),
                             ("/api/good?island=2&good=2", 404), ("/api/other", 404)):
            self.assertEqual(self.ask(path)[0].status, status, path)
        with self.assertLogs("server", "ERROR"):
            self.assertEqual(self.ask("/api/state?island=13")[0].status, 500)

    def test_only_this_pc_and_only_one(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        with self.assertRaises(OSError):
            Server(self.port, self.web)

    def test_events(self):
        import server
        server.PING_S = 0.3
        try:
            pages = []
            for _ in range(2):
                connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
                connection.request("GET", "/api/events", headers={"Host": f"127.0.0.1:{self.port}"})
                pages.append((connection, connection.getresponse()))
                self.assertEqual(pages[-1][1].getheader("Content-Type"), "text/event-stream")
                self.assertEqual(pages[-1][1].readline() + pages[-1][1].readline(), b"retry: 2000\n\n")
            begin = time.monotonic()
            self.app.events.send({"type": "island", "key": 8644})
            for _, page in pages:
                self.assertEqual(json.loads(page.readline()[6:]), {"type": "island", "key": 8644})
                self.assertEqual(page.readline(), b"\n")
            self.assertLess(time.monotonic() - begin, 0.2)
            self.assertEqual(pages[0][1].readline()[:1], b":")                      # sign of life
            self.app.events.send(None)
            pages[1][1].read()                                                      # returns: the stream has ended
            for connection, page in pages:
                page.close()
                connection.close()
        finally:
            server.PING_S = 15

    def test_notices_that_the_last_page_was_closed(self):
        self.assertEqual(self.app.events.left(), 0)                                 # none was ever open
        pages = []
        for _ in range(2):
            connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
            connection.request("GET", "/api/events")
            pages.append((connection, connection.getresponse()))
        for i, (connection, page) in enumerate(pages):
            self.assertEqual(self.app.events.left(), 0)
            page.close()
            connection.close()
            time.sleep(1.5)
        self.assertGreater(self.app.events.left(), 0)
        self.assertLess(self.app.events.left(), 1.6)
        page = self.app.events.open()
        self.assertEqual(self.app.events.left(), 0)                                 # it was only loaded again
        self.app.events.close(page)
        self.assertLess(self.app.events.left(), 0.5)

    def test_waits_for_a_page_that_is_on_its_way(self):
        events, now = self.app.events, [100]
        import server
        with mock.patch.object(server.time, "monotonic", side_effect=lambda: now[0]):
            events.close(events.open())
            now[0] = 104
            self.assertEqual(events.left(), 4)
            events.expect(20)                                                       # a second start has asked for the page
            now[0] = 124
            self.assertEqual(events.left(), 0)
            now[0] = 130
            self.assertEqual(events.left(), 6)                                      # it never came
            events.expect(20)
            page = events.open()
            now[0] = 131
            events.close(page)
            now[0] = 133
            self.assertEqual(events.left(), 2)                                      # it came and was closed: no need to wait longer
            page = events.open()
            events.expect(20)
            events.close(page)
            now[0] = 143
            self.assertEqual(events.left(), 0)                                      # another one is still on its way
        with mock.patch.object(events, "expect") as expect:
            self.ask("/api/state")
            expect.assert_not_called()
            self.ask("/")
            expect.assert_called_once()


FAKE_READER = """
import json, sys, time, pathlib
path = pathlib.Path(sys.argv[1]); text = path.read_text()
if text == "slow": time.sleep(60)
if text == "crash": raise ValueError("broken save")
pathlib.Path(sys.argv[3]).write_text("{" if text == "garbage" else json.dumps({"text": text}))
"""


class Saves(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.script = self.folder / "reader.py"
        self.script.write_text(FAKE_READER)
        self.read = []
        self.reader = dashboard.SaveReader(self.folder / "data", lambda save, at: self.read.append((save["text"], at)), self.script)

    def tearDown(self):
        self.reader.stop()
        shutil.rmtree(self.folder, ignore_errors=True)

    def file(self, name, text, age=1000):
        path = self.folder / name
        path.write_text(text)
        os.utime(path, (time.time() - age,) * 2)
        return path

    def work(self, *paths, loaded=None, until=lambda: False, steps=100):
        for _ in range(steps):
            self.reader.step(dashboard.look(paths), loaded)
            if until():
                return
            time.sleep(0.05)

    def test_newest_save_wins(self):
        old, new = self.file("Autosave 1.a8s", "one", 500), self.file("Autosave 2.a8s", "two", 100)
        self.work(old, new, self.folder / "gone.a8s", until=lambda: self.read)
        self.work(old, new, steps=5)
        self.assertEqual(self.read, [("two", None)])
        self.assertIsNone(self.reader.process)

    def test_broken_saves(self):
        good = self.file("Autosave 1.a8s", "one", 500)
        with self.assertLogs("dashboard", "WARNING") as logs:
            for text in ("crash", "garbage"):
                self.read.clear()
                self.reader.reset()
                self.work(good, self.file("Autosave 2.a8s", text, 100), until=lambda: self.read)
                self.assertEqual(self.read, [("one", None)])
        self.assertEqual(len(logs.output), 6)                               # three tries each
        self.assertIn("broken save", logs.output[0])

    def test_waits_until_the_file_is_complete(self):
        path = self.file("Autosave 1.a8s", "o", 0)
        self.reader.step(dashboard.look([path]))
        path.write_text("one")
        self.reader.step(dashboard.look([path]))
        self.assertIsNone(self.reader.process)
        self.reader.step(dashboard.look([path]))
        self.assertIsNotNone(self.reader.process)

    def test_error_text_is_cut_at_whole_lines(self):
        """Half a path would no longer be recognised as one, and the name of the user would stay in the log."""
        lines = [f'  File "C:\\Users\\Jane Doe\\x\\{i}.py", line {i}' for i in range(40)]
        for length in range(60):
            (self.reader.temp / "error.txt").write_text("\n".join([*lines, "E" * length]) + "\n", "utf-8")
            self.reader.process, self.reader.file = mock.Mock(**{"poll.return_value": 1}), dashboard.File("x.a8s", 0, 0)
            with self.assertLogs("dashboard", "WARNING") as logs:
                self.reader._finish()
            self.assertNotRegex(dashboard.Private("%(message)s").format(logs.records[0]), "Jane|Doe")
            self.assertIn("39.py", logs.output[0])

    def test_hanging_reader_is_stopped(self):
        path = self.file("Autosave 1.a8s", "slow")
        self.reader.step(dashboard.look([path]))
        process = self.reader.process
        self.reader.deadline = 0
        with self.assertLogs("dashboard", "WARNING"):
            self.reader._finish()
        self.assertIsNotNone(process.poll())

    def test_which_save_belongs_to_the_running_game(self):
        files = [dashboard.File(f"x/{name}.a8s", t, 1) for name, t in
                 (("Autosave 9", 90), ("Autosave 8", 80), ("Mein Spiel", 70), ("Autosave ", 60), ("Autosave 5", 50))]
        names = lambda loaded: [Path(f.path).stem for f in dashboard.candidates(files, loaded)]
        self.assertEqual(names(None)[0], "Autosave 9")
        self.assertEqual(names(("Autosave ", 75)), ["Autosave 9", "Autosave 8", "Autosave ", "Autosave 5"])
        self.assertEqual(names(("Autosave ", 95)), ["Autosave 9", "Autosave 8", "Autosave ", "Autosave 5"])
        self.assertEqual(names(("Mein Spiel", 95)), ["Mein Spiel"])
        self.assertEqual(names(("Unbekannt", 95)), [])


class GameData(unittest.TestCase):
    """The game's folder is not known at the start, as with other stores: the running game shows it."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.app = dashboard.App(dashboard.parse(["--data", str(self.folder)]), lambda: True)
        self.app.log.poll = self.app.saves.step = lambda *a: None
        self.program, self.loads, self.now, self.page = None, [], 1000, self.app.events.open()
        for target, name, new in ((dashboard.island, "anno_program", lambda: self.program), (dashboard.gamedata, "load", self.load),
                                  (dashboard.places, "game_folder", lambda program: program and Path("game")),
                                  (dashboard.time, "monotonic", lambda: self.now)):
            patch = mock.patch.object(target, name, new)
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        self.app.history.close()
        shutil.rmtree(self.folder, ignore_errors=True)

    def load(self, game, data, language):
        self.loads.append(game)
        if self.broken or not game and not self.cached:
            raise FileNotFoundError
        (self.folder / "fonts").mkdir(exist_ok=True)
        (self.folder / "fonts" / Path(dashboard.gamedata.FONT).name).touch()
        return {"goods": {}, "buildings": {}, "texts": {}, "sessions": {}}

    def play(self, steps=10):
        for _ in range(steps):
            self.now += 7
            self.app.life.over()
            self.app.step()

    def run_until_found(self):
        self.app.load_data()
        self.play()
        self.assertEqual(self.loads, [None])                                # no window of the game yet: nothing is tried
        self.program = "game.exe"
        self.play(20)
        self.assertEqual(self.loads, [None, Path("game")])                  # once, also if it fails

    def test_found_later(self):
        for self.cached in (False, True):
            with self.subTest(cached=self.cached):
                self.broken, self.loads, self.program, self.app._data_at, self.app.ready = False, [], None, 0, False
                if self.cached:
                    self.run_until_found()
                else:
                    with self.assertLogs("dashboard", "ERROR"):
                        self.run_until_found()
                self.assertTrue(self.app.ready)
                events = []
                while not self.page.empty():
                    events.append(self.page.get())
                self.assertIn({"type": "reload"}, events)

    def test_goods_of_other_mods(self):
        self.cached, self.broken, self.app.found = False, False, True
        self.program = "game.exe"
        self.app.load_data()
        resets, settled = [], []
        self.app.saves.reset = lambda: resets.append(1)
        with mock.patch.object(self.app.mods, "settle", side_effect=lambda *a: (settled.append(a), setattr(self.app.mods, "changed", 0))):
            self.app.log.on_news("G", ["900201", "data/x.png", "Pech"])
            self.now += 1
            self.app.step()
            self.assertEqual((settled, resets), ([], []))                   # there may be more to come
            self.play(3)
        self.assertEqual((len(settled), len(resets), settled[0][1]), (1, 1, Path("game")))      # workshops in the save get known
        self.assertEqual(self.app.model._good(900201), {"id": 900201, "name": "Pech", "icon": None})

    def test_unreadable(self):
        self.cached, self.broken = False, True
        with self.assertLogs("dashboard", "ERROR"):
            self.run_until_found()
        self.assertFalse(self.app.ready)


class Log(unittest.TestCase):
    def test_no_private_names(self):
        text = (r"read C:\Users\Jane Doe\Documents\Anno 117 - Pax Romana\accounts\12ab-34\Match 1\Autosave 1.a8s, 'C:\\Users\\Jane Doe\\x', "
                r"C:\Users\Jane Doe/Documents/Anno 117 - Pax Romana/accounts\12ab-34\a.a8s, C:\Users\Jane O'Doe\x, C:\Users\Jane" "\nnext line")
        line = dashboard.Private("%(message)s").format(dashboard.logging.LogRecord("", 20, "", 0, text, (), None))
        self.assertNotRegex(line, "Jane|Doe|12ab")
        self.assertIn("Autosave 1.a8s", line)
        self.assertIn("next line", line)


START = """
import importlib.machinery, importlib.util, sys, threading, time
sys.path.insert(0, {home!r})
loader = importlib.machinery.SourceFileLoader("dashboard", {home!r} + "/dashboard.pyw")
d = importlib.util.module_from_spec(importlib.util.spec_from_loader("dashboard", loader)); loader.exec_module(d)
d.GONE_S, begin = 2, time.monotonic()
d.gamedata.load = lambda *a: {{"goods": {{}}, "buildings": {{}}, "texts": {{}}, "sessions": {{}}}}
def forbidden(*a): raise SystemExit("browser!")
d.subprocess.Popen.browser = d.webbrowser.open = d.open_page = forbidden
d.page_window = lambda: False                              # there may be a real one on this PC
running = lambda: time.monotonic() - begin < {seconds}
if {save!r}:
    real = d.SaveReader
    d.SaveReader = lambda folder, on_save: real(folder, on_save, {script!r})
sys.exit(d.main(["--no-browser", "--no-watch", "--port", "{port}", "--data", {data!r}] + (["--save", {save!r}] if {save!r} else []), running))
"""


def alive(pid):
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True, text=True,
                         creationflags=subprocess.CREATE_NO_WINDOW).stdout
    return f'"{pid}"' in out


class WholeApp(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.processes = []

    def tearDown(self):
        for p in self.processes:
            if p.poll() is None:
                p.kill()
            p.wait(10)
            p.stderr.close()
        shutil.rmtree(self.folder, ignore_errors=True)

    def start(self, seconds=600, save="", data="data"):
        (self.folder / "reader.py").write_text(FAKE_READER.replace("time.sleep(60)", f"""(
            pathlib.Path({str(self.folder / 'pid')!r}).write_text(str(__import__('os').getpid())), time.sleep(60))"""))
        code = START.format(home=str(HOME), seconds=seconds, port=self.port, data=str(self.folder / data), save=str(save),
                            script=str(self.folder / "reader.py"))
        process = subprocess.Popen([sys.executable, "-c", code], stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
        self.processes.append(process)
        return process

    def state(self, tries=100):
        for _ in range(tries):
            try:
                connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
                connection.request("GET", "/api/state")
                return json.loads(connection.getresponse().read())
            except OSError:
                time.sleep(0.1)
            finally:
                connection.close()
        self.fail("no answer")

    def test_ends_with_the_game(self):
        first = self.start(seconds=6)
        state = self.state()
        self.assertEqual(state, {"status": {"game": True, "paused": False, "live": "off", "live_age": None, "save_age": None, "play": False,
                                            "lang": state["status"]["lang"], "version": "", "update": None, "old_mod": None},
                                 "current": None, "islands": [], "island": None})
        self.assertEqual(self.start().wait(20), 0)                          # a second start only opens the page of the first
        self.assertEqual((self.folder / "data" / "dashboard.log").read_text("utf-8").count("started on port"), 1)
        self.assertIsNone(first.poll())
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        connection.request("GET", "/api/events")
        lines = connection.getresponse().read().split(b"\n")                 # until the stream ends
        connection.close()
        self.assertEqual([line for line in lines if line.startswith(b"data")][-1:], [b'data: {"type": "end"}'])
        self.assertEqual(first.wait(20), 0)
        self.assertIn("the game has ended", (self.folder / "data" / "dashboard.log").read_text("utf-8"))

    def test_foreign_program_on_the_port(self):
        with socket.socket() as other:
            other.bind(("127.0.0.1", self.port))                            # does not even listen
            self.assertEqual(self.start().wait(20), dashboard.TOLD)
        self.assertIn("cannot start", (self.folder / "data" / "dashboard.log").read_text("utf-8"))

    def test_program_that_poses_as_the_dashboard(self):
        """Another user of this PC may have taken the port before. His page must not be opened as if it was ours."""
        class Fake(http.server.BaseHTTPRequestHandler):
            server_version = "AnnoDashboard"
            def do_GET(self):
                self.send_response(200)
                for name, value in self.headers.items():                    # whatever is asked comes back
                    self.send_header(name, value)
                self.send_header("Content-Length", "0")
                self.end_headers()
            log_message = lambda *_: None
        fake = http.server.HTTPServer(("127.0.0.1", self.port), Fake)
        threading.Thread(target=fake.serve_forever, daemon=True).start()
        self.assertEqual(self.start().wait(20), dashboard.TOLD)
        fake.shutdown()
        fake.server_close()

    def test_memory_has_a_limit(self):
        """A prepared savegame must not slow down the whole PC."""
        child = "import sys; n = int(sys.argv[1]) << 20; print(len(bytearray(n)) == n)"
        code = f"""
import importlib.machinery, importlib.util, subprocess, sys
sys.path.insert(0, {str(HOME)!r})
loader = importlib.machinery.SourceFileLoader("dashboard", {str(HOME / "dashboard.pyw")!r})
d = importlib.util.module_from_spec(importlib.util.spec_from_loader("dashboard", loader)); loader.exec_module(d)
d.tame()
for size in "2000", "3100":
    print(subprocess.run([sys.executable, "-c", {child!r}, size], capture_output=True, text=True).stdout.strip() or "refused")
"""
        run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual((run.stdout.split(), run.stderr), (["True", "refused"], ""))

    def test_scripts_of_foreign_pages_are_removed(self):
        """A page that was there under the same address before can leave a script that answers in our place."""
        workers = self.folder / "browser/Default/Service Worker"
        (workers / "Database").mkdir(parents=True)
        (self.folder / "browser/Default/Preferences").write_text("{}")
        with mock.patch.object(dashboard, "browser_command", return_value=["x"]), mock.patch.object(dashboard.subprocess, "Popen") as popen:
            popen.side_effect = lambda *_: self.assertFalse(workers.exists())
            dashboard.open_page("http://127.0.0.1:1/", self.folder)
        popen.assert_called_once()
        self.assertTrue((self.folder / "browser/Default/Preferences").exists())

    def test_pipe_only_on_request(self):
        for arguments, wanted in ([], False), (["--pipe"], True), (["--replay", "x"], True), (["--no-watch"], False):
            app = mock.Mock(args=dashboard.parse(arguments))
            app.life.over.return_value, app.life.why = True, "end"
            dashboard.App.run(app)
            self.assertEqual(app.pipe.start.called, wanted, arguments)

    def test_children_end_with_the_app(self):
        save = self.folder / "Autosave 1.a8s"
        save.write_text("slow")
        os.utime(save, (time.time() - 1000,) * 2)
        for ending in ("killed", "game gone"):
            with self.subTest(ending=ending):
                (self.folder / "pid").unlink(missing_ok=True)
                process = self.start(600 if ending == "killed" else 5, save)
                self.state()
                for _ in range(100):
                    if (self.folder / "pid").exists() and (self.folder / "pid").read_text():
                        break
                    time.sleep(0.1)
                child = int((self.folder / "pid").read_text())
                self.assertTrue(alive(child))
                self.state(1)                                               # answers while the save is being read
                if ending == "killed":
                    process.kill()
                process.wait(20)
                time.sleep(0.5)
                self.assertFalse(alive(child))

    def test_ends_with_its_window(self):
        process = self.start()
        self.state()
        for wait in 2, 0:
            connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
            connection.request("GET", "/api/events")
            page = connection.getresponse()
            time.sleep(1)
            self.assertIsNone(process.poll())
            page.close()
            connection.close()
            time.sleep(wait)                                                # the page is only loaded again
        self.assertEqual(process.wait(12), 0)
        self.assertIn("the window was closed", (self.folder / "data" / "dashboard.log").read_text("utf-8"))

    def test_start_while_the_port_is_being_released(self):
        other = socket.socket()
        other.bind(("127.0.0.1", self.port))
        process = self.start()
        time.sleep(1.5)
        other.close()
        self.state(5)
        self.assertIsNone(process.poll())

    def test_only_real_windows_count(self):
        user32 = ctypes.WinDLL("user32")
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *[ctypes.c_int] * 4, *[wintypes.HANDLE] * 3, wintypes.LPVOID]
        user32.DestroyWindow.argtypes = wintypes.HWND,
        title = "Test " + str(os.getpid())
        with mock.patch.object(dashboard, "WINDOW", re.compile(re.escape(title))):
            for kind, counts in ("Static", True), ("#32770", False):                # the second one is a message box
                window = user32.CreateWindowExW(0x08000080, kind, title, 0x90000000, -9000, -9000, 9, 9, None, None, None, None)
                self.assertTrue(window)
                self.assertEqual(dashboard.page_window(), counts, kind)
                user32.DestroyWindow(window)
            self.assertFalse(dashboard.page_window())

    def test_life_of_the_window(self):
        left, window = [0], [False]
        life = dashboard.Life(lambda: True, lambda: left[0], lambda: window[0], lambda: 0)
        def at(seconds, there):
            left[0], window[0] = seconds, there
            return life.over()
        self.assertEqual([at(0, True), at(0, False), at(4, False), at(600, True)], [False] * 4)     # 600: the browser has put the page to sleep
        self.assertTrue(at(5, False))
        self.assertEqual(life.why, "the window was closed")

    def test_title_of_the_window(self):
        for title in ("Live Stats Dashboard (Tango)", "Live Stats Dashboard (Tango) 1.2.0", "Porto – Vento – Live Stats Dashboard (Tango) 1.2.0"):
            self.assertTrue(dashboard.WINDOW.fullmatch(title), title)
        for title in ("Live Stats Dashboard (Tango) for Anno 117 - mod.io - Google Chrome", "Live Stats Dashboard (Tango) 1.2.0 - Google Chrome", "x Live Stats Dashboard (Tango)"):
            self.assertFalse(dashboard.WINDOW.fullmatch(title), title)

    def test_mod_that_is_too_old(self):
        app = mock.Mock(old_mod=None)
        for version, old in ("1.0.0", "1.0.0"), ("1.2.0", None):                    # updated in between
            with mock.patch.object(dashboard.mods, "versions", return_value=["live-stats-dashboard-tango@" + version]):
                dashboard.App.on_load(app)
            self.assertEqual(app.old_mod, old)
        self.assertEqual(app.mods.loaded.call_count, 2)

    def test_old_mod_counts_only_while_the_game_runs(self):
        """Else the hint would still be there after the mod was updated: the last log tells of the last game."""
        app = mock.Mock(old_mod="1.0.0", ready=False, found=True, args=mock.Mock(no_watch=False), _sent_at=0)
        app.life.game = True
        dashboard.App.step(app)
        self.assertEqual(app.old_mod, "1.0.0")
        app.life.game = False
        dashboard.App.step(app)
        self.assertIsNone(app.old_mod)

    def test_page_that_finds_the_new_program_by_itself(self):
        """A tab in Firefox has no window of its own, see page_window(): it connects again some seconds after an update."""
        events = Events()
        with mock.patch.object(dashboard, "BACK_S", 0.5):
            self.assertFalse(dashboard.comes_back(events))
            threading.Timer(0.2, events.open).start()
            self.assertTrue(dashboard.comes_back(events))

    def test_life(self):
        now, there = [0], [False]
        life = dashboard.Life(lambda: there[0], lambda: 0, lambda: False, lambda: now[0])
        def at(t, running):
            now[0], there[0] = t, running
            return life.over()
        self.assertEqual([at(1, False), at(1799, False)], [False, False])
        self.assertTrue(at(1800, False))
        self.assertEqual([at(1801, True), at(1815, False), at(1816, False)], [False, False, True])
        self.assertEqual([at(5000, True), at(5010, False), at(5011, True), at(5025, False)], [False] * 4)     # game was restarted


if __name__ == "__main__":
    unittest.main()
