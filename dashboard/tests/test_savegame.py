"""Tests for savegame.py: small made-up cases plus copies of real savegames (skipped when the copies are gone)."""
import collections
import ctypes
import json
import os
import pathlib
import statistics
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import savegame                                                                                         # noqa: E402

COPIES = pathlib.Path(os.environ.get('ANNO_REF', 'no-reference-files')) / 'build/savegame'
GAMEDATA = COPIES / 'gamedata.json'
SAVES = ('p160', 'p159', 'p110', 'p62', 'demi', 'tango', 'marcia')      # four of the co-op match, three other playthroughs
BUILDING_MATERIAL = {'2171', '2172', '2173', '2174', '2175', '2176', '2178', '2179', '151704', '151705'}


def setUpModule():
    ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x4000)


def number(n):
    return struct.pack('<i', n)


def factory(guid, now=None, average=None, reasons=b'', **more):
    out = {'guid': number(guid), 'Pausable/PausedReasons': reasons}
    if now is not None:
        out['Factory7/CurrentProductivity'] = struct.pack('<f', now)
    if average is not None:
        out['Factory7/ProductionState/Productivity'] = struct.pack('<f', average)
    if more.get('in_progress'):
        out['Factory7/ProductionState/InProgress'] = b'\1'
    if more.get('plan'):
        out['StateBits'] = number(102)
    return out


class MadeUp(unittest.TestCase):
    BUILDINGS = {'1': {'name': 'x', 'cycle_ms': 30000, 'out': {'7': 1}, 'in': {'8': 2}, 'fuel': {'9': 0.5}},
                 '151997': {'name': 'reed', 'cycle_ms': 60000, 'out': {'7': 1}, 'in': {'8': 1}}}

    def rates(self, *objects, fuel_factor=1, harvest=False):
        return savegame._factories(objects, self.BUILDINGS, fuel_factor, harvest)

    def test_stock_large_and_small_form(self):
        self.assertEqual(savegame._stock(struct.pack('<6I', 2063, 4, 0, 353, 0, 21), False), {2063: 353, 2068: 0, 2069: 21})
        self.assertEqual(savegame._stock(struct.pack('<I5B', 2077, 16, 3, 251, 24, 46), True), {2077: 251, 2094: 24, 2098: 46})
        self.assertEqual(savegame._stock(b'', False), {})

    def test_stock_history_has_full_minutes(self):
        points = list(range(13))                                    # 10 s apart, the newest (12) at 125 s
        history = savegame._stock_history({5: points, 6: [0] * 13}, 125_000)
        self.assertEqual([t for t, _ in history], [60_000, 120_000])
        self.assertEqual([goods for _, goods in history], [{'5': 6}, {'5': 12}])
        self.assertEqual(savegame._stock_history({6: [0, 0]}, 125_000), [])

    def test_deals(self):
        raw = [{'id': 'r3', 'goods': [[7, -5]], 'ExecutionTime': 20, 'Finalized': 1},          # own route: no money
               {'id': 't8', 'goods': [[savegame.MONEY, 90], [7, -4, 60], [6, -1, 30]], 'ExecutionTime': 10, 'Finalized': 1},
               {'id': 't8', 'goods': [[savegame.MONEY, 15], [7, -1, 15]], 'ExecutionTime': 10, 'Finalized': 1},
               {'id': 't9', 'goods': [[7, 4, 80]], 'ExecutionTime': 30, 'Finalized': 0}]       # still going on
        self.assertEqual(savegame._deals(raw), [[10, 't8', {'7': 75, '6': 30}]])

    def test_visits(self):
        raw = [{'id': 'r3', 'goods': [[7, -5], [savegame.MONEY, 90]], 'ExecutionTime': 20, 'Finalized': 1},
               {'id': 'r3', 'goods': [[7, 9]], 'ExecutionTime': 20, 'Finalized': 1},        # second ship, same moment
               {'id': 't8', 'goods': [[7, 4], [6, -1]], 'ExecutionTime': 10, 'Finalized': 1},
               {'id': 't8', 'goods': [[7, 4]], 'ExecutionTime': 30, 'Finalized': 0},        # still going on
               {'id': 't9', 'goods': [[savegame.MONEY, 4]], 'ExecutionTime': 40, 'Finalized': 1}]
        self.assertEqual(savegame._visits(raw), [[10, 't8', {'7': 4, '6': -1}], [20, 'r3', {'7': 4}]])

    def test_capacity(self):
        def limit(*objects, effects=()):
            return savegame._capacity({'objects': objects, 'effects': set(effects)})
        self.assertEqual(limit(factory(3406), factory(4115), factory(4115)), (450, {}))
        self.assertEqual(limit(factory(3406), factory(4115, plan=True)), (250, {}))
        self.assertEqual(limit(factory(3402, reasons=b'000000001000')), (25, {}))
        self.assertEqual(limit(factory(3406), effects=[savegame.CERES]), (550, {}))
        self.assertEqual(limit(factory(4115)), (None, {}))
        normal, granary = limit(factory(150645), factory(153059))
        self.assertEqual((normal, granary['2103'], '2085' in granary), (250, 450, False))

    def test_running_and_boosted_building(self):
        r = self.rates(factory(1, 1, 1), factory(1, .5, .6), factory(1, 1.5, 1.5))
        self.assertEqual((r['out_now'], r['out_max']), ({'7': 6}, {'7': 7}))
        self.assertAlmostEqual(r['in_now']['8'], 12)
        self.assertAlmostEqual(r['in_now']['9'], .5 + .25 + .5 / 1.5, 3)
        self.assertEqual((r['paused_out'], r['paused_in'], r['buildings']), ({}, {}, {'1': 3}))

    def test_fuel_technology(self):
        self.assertAlmostEqual(self.rates(factory(1, 1, 1), fuel_factor=1 / 1.2)['in_max']['9'], .417)

    def test_standing_still(self):
        self.assertEqual(self.rates(factory(1, 0, 0))['paused_out'], {})                        # no material
        for halted in (factory(1, 0, 0, in_progress=True), factory(1, 0, 0, b'000000000001')):  # no workers, paused
            r = self.rates(halted)
            self.assertEqual((r['out_now']['7'], r['out_max']['7'], r['paused_out'], r['paused_in']), (0, 2, {'7': 2}, {'8': 4, '9': .5}))

    def test_ruins_and_plans_do_not_count(self):
        r = self.rates(factory(1, 0, 0, b'000000001000'), factory(1, plan=True), factory(1, 1, 1, plan=True), factory(4711, 1, 1), {})
        self.assertEqual((r['out_max'], r['buildings']), ({}, {}))

    def test_harvest_season_doubles_riverbank_output(self):
        self.assertEqual(self.rates(factory(151997, 1, 1))['out_now'], {'7': 1})
        r = self.rates(factory(151997, 1, 1), factory(1, 1, 1), harvest=True)
        self.assertEqual((r['out_now']['7'], r['in_now']['8']), (2 + 2, 1 + 4))

    def test_newest(self):
        with tempfile.TemporaryDirectory() as folder:
            for i, name in enumerate(('a/old.a8s', 'b/new.a8s', 'accountdata.a8s', 'a/note.txt')):
                path = pathlib.Path(folder, name)
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(b'')
                os.utime(path, (1000 + i, 1000 + i))
            self.assertEqual([p.name for p in savegame.newest(folder)], ['new.a8s', 'old.a8s'])
            self.assertEqual(savegame.newest(folder + '/missing'), [])


def database(rows):
    """Bytes as in a savegame. rows: a name opens a tag, None closes it, (name, bytes) is a value; a third entry is a false size."""
    names, body = {}, b''
    for row in rows:
        if row is None:
            body += struct.pack('<ii', 0, 0)
        elif isinstance(row, str):
            body += struct.pack('<ii', 0, names.setdefault(row, len(names) + 2))
        else:
            name, value, *size = row
            body += struct.pack('<ii', size[0] if size else len(value), names.setdefault(name, 0x8000 + len(names) + 1)) + value.ljust((len(value) + 7) // 8 * 8, b'\0')
    tables = []
    for part in [{n: i for n, i in names.items() if i < 0x8000}, {n: i for n, i in names.items() if i > 0x8000}]:
        tables.append(struct.pack(f'<i{len(part)}H', len(part), *part.values()) + b''.join(n.encode() + b'\0' for n in part))
    return body + b''.join(tables) + struct.pack('<iiii', len(body), len(body) + len(tables[0]), 0, 0)


class Untrusted(unittest.TestCase):
    """Savegames are passed around: a prepared one must neither fill the memory or the disk nor spoil the history."""

    def test_reads_what_the_helper_writes(self):
        self.assertEqual([(list(path), value) for path, value in savegame.walk(database(['A', ('B', b'123'), None]))], [(['A'], None), (['A', 'B'], b'123')])

    def test_size_below_zero(self):
        with self.assertRaises(ValueError):                         # it would go backwards and hand out the same bytes again and again
            list(savegame.walk(database(['A', ('B', bytes(8)), ('B', b'', -24), None])))

    def test_endless_nesting(self):
        with self.assertRaises(ValueError):
            list(savegame.walk(database(['A'] * 5000)))

    def test_large_file(self):
        import gamedata
        self.assertEqual(gamedata.unpack(zlib.compress(b'abc')), b'abc')
        self.assertEqual(gamedata.unpack(zlib.compress(bytes(1000)), 1000), bytes(1000))
        for data, error in (zlib.compress(bytes(1001)), ValueError), (zlib.compress(b'abc' * 99)[:-9], ValueError), (b'xyz', zlib.error):
            with self.assertRaises(error):
                gamedata.unpack(data, 1000)

    def test_both_layers_are_limited(self):
        import gamedata
        from tests.test_gamedata import make_rda
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(gamedata, 'LIMIT', 1000), mock.patch.object(savegame.time, 'sleep'):
            path = pathlib.Path(folder, 'x.a8s')
            for flags, content in (0, zlib.compress(bytes(2000))), (1, bytes(2000)), (5, bytes(2000)):
                with self.subTest(flags=flags):
                    make_rda(path, {'data.a7s': content, 'gamesetup.a7s': b''}, flags)
                    with self.assertRaises(ValueError):
                        savegame._open(path)

    def test_archive_that_leads_back_to_its_start(self):
        import gamedata
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder, 'x.a8s')
            path.write_bytes(b'Resource File V2.2'.ljust(784, b'\0') + struct.pack('<QIIQQQ', 792, 0, 0, 0, 0, 792))
            with self.assertRaises(ValueError):
                list(gamedata.entries(path))

    def test_too_many_goods(self):
        self.assertEqual(len(savegame._stock(struct.pack('<2000I', *[1] * 2000), False)), 1000)
        with self.assertRaises(ValueError):
            savegame._stock(bytes(80_000), False)
        with self.assertRaises(ValueError):
            savegame._stock(bytes(80_000), True)

    def test_too_many_snapshots(self):
        for snapshots, goods in (2, 1500), (600, 2):
            with self.assertRaises(ValueError):
                savegame._snapshots([{'CreationTime': t, 'GenerationPerProduct': {g: 1.0 for g in range(goods)}} for t in range(snapshots)])

    def test_numbers_no_game_has(self):
        for value in float('nan'), float('inf'), float('-inf'), 3e38:
            self.assertEqual(savegame._float(struct.pack('<f', value)), 0)
        self.assertEqual(savegame._float(struct.pack('<f', -2.5)), -2.5)
        self.assertEqual([savegame._int(b) for b in (number(-7), struct.pack('<q', 1 << 52), struct.pack('<q', 1 << 62), b'\xff' * 5000 + b'\1')], [-7, 1 << 52, 0, -1])

    def test_ids_use_all_their_bits(self):
        """Those of the texts have 64: with the limit for figures, islands would lose their names."""
        self.assertEqual([savegame._id(struct.pack('<q', i)) for i in (-6902531618228918375, 5, 1 << 62)], [-6902531618228918375, 5, 1 << 62])
        self.assertEqual((savegame._id(number(841069267)), savegame._id(b'')), (841069267, 0))

    def test_large_result_is_not_written(self):
        with tempfile.TemporaryDirectory() as folder:
            known, target = pathlib.Path(folder, 'gamedata.json'), pathlib.Path(folder, 'out.json')
            known.write_text('{"goods": {}, "buildings": {}}')
            for result in {'islands': ['x' * 6_000_000]}, {'islands': [float('nan')]}:
                with mock.patch.object(savegame, 'read', return_value=result), self.assertRaises(ValueError):
                    savegame.main('x.a8s', str(known), str(target))
            self.assertEqual([p.name for p in pathlib.Path(folder).iterdir()], ['gamedata.json'])


@unittest.skipUnless(GAMEDATA.exists() and all((COPIES / f'{s}.a8s').exists() for s in SAVES), 'copies of real savegames not there')
class RealSaves(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gamedata = json.loads(GAMEDATA.read_text(encoding='utf-8'))
        cls.saves = {name: savegame.read(COPIES / f'{name}.a8s', cls.gamedata) for name in SAVES}

    def islands(self, *names):
        for name in names or SAVES:
            for island in self.saves[name]['islands']:
                yield self.saves[name], island

    def test_identity_and_islands(self):
        save = self.saves['p160']
        self.assertRegex(save['play']['id'], r'^\d+-\d+$')
        self.assertEqual({(i['key'], i['session'], i['name']) for i in save['islands']}, {
            (8644, 3245, 'Silvanium'), (9476, 3245, 'Capitoline'), (9540, 3245, 'Modicum'), (8386, 6627, 'Mistletown'),
            (18241, 149679, 'Nilopolis'), (26305, 149679, 'Sepat der Sterne'), (32961, 149679, 'Sepat des sonnigen Obelisken')})
        self.assertEqual(len({s['play']['id'] for s in self.saves.values()}), 4)

    def test_result_is_plain_json(self):
        for save, island in self.islands():
            self.assertEqual(json.loads(json.dumps(island)), island)
            f = island['factories']
            for side in ('out', 'in'):
                for good, most in f[side + '_max'].items():
                    self.assertLessEqual(f[side + '_now'][good], most + .5 if good == '2085' else most + .002)
                    self.assertLessEqual(f['paused_' + side].get(good, 0), most + .002)

    def test_production_from_buildings_equals_snapshot(self):
        """Snapshots are momentary values, so only buildings that changed since then may differ."""
        for name in ('p159', 'p110', 'tango', 'demi'):
            for side, column in (('out_now', 0), ('in_now', 1)):
                same = total = 0
                for save, island in self.islands(name):
                    if not island['history']:
                        continue
                    t, goods = island['history'][-1]
                    self.assertLess(save['clock'] - t, 200_000)
                    for good, rate in island['factories'][side].items():
                        booked = goods.get(good, [0, 0, 0])[column]
                        if (rate or booked) and (side == 'out_now' or good in goods):
                            total += 1
                            # consumption also has the residents' share, so it may be higher
                            same += abs(rate - booked) < .02 or side == 'in_now' and booked > rate
                with self.subTest(save=name, side=side):
                    self.assertGreater(same / total, .85, f'{same} of {total}')

    def test_harvest_season_is_recognised(self):
        """Riverbank buildings of one island: season running in p110 and p159, not in p62."""
        for name, factor in (('p110', 2), ('p159', 2), ('p62', 1)):
            island = next(i for _, i in self.islands(name) if i['key'] == 26305)
            for guid in ('151997', '151998', '151999'):         # reed, mud, geese: made nowhere else on this island
                building = self.gamedata['buildings'][guid]
                (good, amount), = building['out'].items()
                booked = island['history'][-1][1][good][0]
                with self.subTest(save=name, good=good):
                    self.assertAlmostEqual(island['factories']['out_now'][good], booked, delta=.02)
                    most = island['factories']['buildings'][guid] * factor * amount * 60_000 / building['cycle_ms']
                    self.assertGreaterEqual(island['factories']['out_max'][good], most - .01)

    def test_stock_change_equals_balance_plus_visits(self):
        errors = collections.defaultdict(list)
        for save, island in self.islands('p160', 'p110'):
            for (t0, a), (t1, b) in zip(island['history'], island['history'][1:]):
                trade = collections.Counter()
                for t, _, goods in island['visits']:
                    if t0 < t <= t1:
                        trade.update(goods)
                for good, net in trade.items():
                    (p0, c0, s0), (p1, c1, s1) = a.get(good, [0] * 3), b.get(good, [0] * 3)
                    steady = abs(p0 - p1) < .3 and abs(c0 - c1) < .3
                    if net and steady and good not in BUILDING_MATERIAL and 15 < min(s0, s1) and max(s0, s1) < 240:
                        rest = s1 - s0 - ((p0 + p1) - (c0 + c1)) / 2 * (t1 - t0) / 60_000
                        for sign in (1, 0, -1):
                            errors[sign].append(abs(rest - sign * net))
        self.assertGreater(len(errors[1]), 50)
        self.assertLess(statistics.median(errors[1]), 2)
        self.assertGreater(statistics.median(errors[0]), 10)
        self.assertGreater(statistics.median(errors[-1]), 20)

    def test_stock_history_fits_snapshots(self):
        for name in ('p160', 'p159', 'p110'):
            errors = collections.defaultdict(list)
            for save, island in self.islands(name):
                history = island['stock_history']
                self.assertGreater(len(history), 15)
                self.assertTrue(all(b[0] - a[0] == 60_000 for a, b in zip(history, history[1:])))
                self.assertLess(save['clock'] - history[-1][0], 75_000)
                for t, goods in island['history']:
                    for shift in (0, 180_000):
                        near = [h for h in history if abs(h[0] - t - shift) <= 30_000]
                        if near:
                            errors[shift] += [abs(near[0][1].get(g, 0) - v[2]) for g, v in goods.items()]
            with self.subTest(save=name):
                self.assertLess(statistics.mean(errors[0]), 2)
                self.assertGreater(statistics.mean(errors[180_000]), 2 * statistics.mean(errors[0]))

    def test_stock_now(self):
        for save, island in self.islands():
            if not island['stock_history']:
                continue
            gaps = [abs(island['stock'][g] - n) for g, n in island['stock_history'][-1][1].items()]
            with self.subTest(file=save['file'], island=island['name']):
                self.assertLess(statistics.median(gaps), 6)
                # a full storage is listed with 0 in the file
                self.assertFalse([g for g, n in island['stock_history'][-1][1].items() if n > 100 and not island['stock'][g]])

    def test_capacity(self):
        limits = {i['name']: i['capacity'] for _, i in self.islands('p160')}
        self.assertEqual([limits[n] for n in ('Silvanium', 'Capitoline', 'Mistletown', 'Nilopolis')], [550, 550, 500, 550])
        full = 0
        for save, island in self.islands():
            for good, amount in island['stock'].items():
                limit = island['capacity_goods'].get(good, island['capacity'])
                full += amount == limit
                delivered = any(visit[2].get(good, 0) > 0 for visit in island['visits'])
                if not delivered:
                    self.assertLessEqual(amount, limit, (save['file'], island['name'], good))
        self.assertGreater(full, 15)

    def test_no_delivery_in_both_lists(self):
        for save, island in self.islands():
            seen = collections.defaultdict(set)
            for t, partner, goods in island['visits']:
                seen[partner[0]].add((t, json.dumps(goods, sort_keys=True)))
                self.assertNotIn(str(savegame.MONEY), goods)
                self.assertLessEqual(t, save['clock'])
            self.assertFalse(seen['r'] & seen['t'])

    def test_retries_while_the_game_is_writing(self):
        whole = (COPIES / 'marcia.a8s').read_bytes()
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder, 'Autosave 1.a8s')
            path.write_bytes(whole[:len(whole) // 2])
            with open(path, 'r+b') as game, mock.patch.object(savegame.time, 'sleep') as sleep:
                def finish(_):
                    game.seek(0)
                    game.write(whole)
                    game.flush()
                sleep.side_effect = finish
                result = savegame.read(path, self.gamedata)
            self.assertEqual(result['islands'], self.saves['marcia']['islands'])
            self.assertEqual(sleep.call_count, 1)
            path.write_bytes(whole[:len(whole) // 2])
            with mock.patch.object(savegame.time, 'sleep') as sleep, self.assertRaises(Exception):
                savegame.read(path, self.gamedata)
            self.assertEqual(sleep.call_count, 4)

    def test_command_line_leaves_the_save_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target, temp = pathlib.Path(folder, 'x.a8s'), pathlib.Path(folder, 'out.json'), pathlib.Path(folder, 'temp')
            temp.mkdir()
            source.write_bytes((COPIES / 'marcia.a8s').read_bytes())
            before = source.stat().st_mtime_ns, source.read_bytes()
            subprocess.run([sys.executable, str(ROOT / 'savegame.py'), str(source), str(GAMEDATA), str(target)], check=True,
                           env={**os.environ, 'TEMP': str(temp), 'TMP': str(temp)}, creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual((source.stat().st_mtime_ns, source.read_bytes()), before)
            self.assertEqual(json.loads(target.read_text(encoding='utf-8'))['islands'], self.saves['marcia']['islands'])
            self.assertEqual((list(temp.iterdir()), sorted(p.name for p in pathlib.Path(folder).iterdir())), ([], ['out.json', 'temp', 'x.a8s']))


if __name__ == '__main__':
    unittest.main()
