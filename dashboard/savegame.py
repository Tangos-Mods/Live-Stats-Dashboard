"""Reads the figures of the own islands out of an Anno 117 savegame (.a8s).

read(path, gamedata) -> dict          newest(accounts_dir) -> [Path, ...] newest first
python savegame.py <file.a8s> <gamedata.json> <out.json>

The game may be writing at the same time: files are copied first and never changed or locked.
"""
import collections
import ctypes
import json
import msvcrt
import os
import pathlib
import shutil
import struct
import sys
import tempfile
import time
import zlib

from gamedata import entries, read as read_entry, unpack
from mods import Mods

OWN = 41                # OwnerProfile of the player and the co-op partners
MONEY = 1010017
COAL_TECHS = {71202: 0.2, 71204: 0.3}       # empire-wide discoveries: fuel lasts that much longer
HARVEST_SEASON = 155616                     # on the Nile: one more ton per cycle from every riverbank building
RIVERBANK = {151997, 151998, 151999, 152000, 152064, 155404, 155405, 155406, 155407, 155408, 155409}

# Storage per good (StorageMax in assets.xml / templates.xml); a ruined trading post still holds 25.
POSTS = {3402: 75, 3403: 150, 3406: 250, 7037: 75, 7038: 150, 7039: 250, 149683: 75, 150642: 150, 150645: 250}
DEPOTS = {4115: 100, 29663: 50, 159123: 100}
GRANARIES = {152969: 100, 153059: 200, 153060: 300}
GRANARY_GOODS = (2068, 31694, 2069, 2119, 2071, 2072, 2070, 2063, 2103, 2093, 2131, 2094, 7985, 31703, 31701, 151680, 151678)
RUINED_POST = 25
CERES, CERES_STORAGE = 43603, 300           # religion effect on the trading post
MYTHIC_KEEPER = 160494                      # specialist that enlarges the depots in his radius: amount unknown

POINT_MS, MINUTE = 10_000, 60_000           # spacing of the points in StorageTrends

# Savegames are passed around, so one may have been made to do harm. A large real one stays far below these limits:
# 27 levels, 12 snapshots, 223 goods per island, 150 KB of figures.
DEPTH, SNAPSHOTS, GOODS, RESULT = 200, 500, 1000, 5_000_000


# --- file access ------------------------------------------------------------------------------------------------

def _copy(source, target):
    """Copies with full sharing, so the game can write, rename or delete the file meanwhile."""
    create = ctypes.WinDLL('kernel32', use_last_error=True).CreateFileW
    create.restype = ctypes.c_void_p
    handle = create(str(source), 0x80000000, 7, None, 3, 0, None)       # GENERIC_READ, share all, OPEN_EXISTING
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    with open(msvcrt.open_osfhandle(handle, os.O_RDONLY), 'rb') as src, open(target, 'wb') as dst:
        shutil.copyfileobj(src, dst, 1 << 20)


def _unpack(path):
    """The needed parts of a savegame archive and its modification time."""
    saved = os.path.getmtime(path)
    with tempfile.TemporaryDirectory(prefix='anno-save-') as folder:
        copy = os.path.join(folder, 'copy.a8s')
        _copy(path, copy)
        parts = {}
        for entry in entries(copy):
            if entry[0] in ('data.a7s', 'gamesetup.a7s'):
                data = read_entry(entry)
                parts[entry[0]] = unpack(data) if data[:1] == b'\x78' else data
    return parts['data.a7s'], parts['gamesetup.a7s'], saved


def _open(path, tries=5):
    for attempt in range(tries):
        try:
            return _unpack(path)
        except FileNotFoundError:
            raise
        except (OSError, KeyError, AssertionError, struct.error, zlib.error, ValueError):   # still being written
            if attempt == tries - 1:
                raise
            time.sleep(2)


# --- binary format (FileDB) -------------------------------------------------------------------------------------

def _names(data, offset):
    count = struct.unpack_from('<i', data, offset)[0]
    ids = struct.unpack_from(f'<{count}H', data, offset + 4)
    pos, names = offset + 4 + 2 * count, {}
    for i in ids:
        end = data.index(b'\0', pos)
        names[i] = data[pos:end].decode()
        pos = end + 1
    return names


def walk(data):
    """Yields (path, bytes) for every value and (path, None) for every opened tag; list items are called T1 / A32768."""
    tag_table, value_table = struct.unpack_from('<ii', data, len(data) - 16)
    tags, values = _names(data, tag_table), _names(data, value_table)
    pos, path, head = 0, [], struct.Struct('<ii').unpack_from
    while pos < tag_table:
        size, i = head(data, pos)
        pos += 8
        if i <= 0:
            if not path:
                break
            path.pop()
        elif size < 0 or len(path) > DEPTH:
            raise ValueError('damaged')
        elif i < 0x8000:
            path.append(tags.get(i, f'T{i}'))
            yield path, None
        else:
            yield path + [values.get(i, f'A{i}')], data[pos:pos + size]
            pos += (size + 7) // 8 * 8


def _id(value):
    return int.from_bytes(value[:8], 'little', signed=True)


# numbers no game has become 0: a single one would spoil the history for good

def _int(value):
    number = _id(value)
    return number if abs(number) < 1 << 53 else 0


def _float(value):
    number = struct.unpack('<f', value)[0]
    return number if abs(number) < 1e9 else 0.0             # not true for NaN either


# --- outer part: clock, sessions, statistics --------------------------------------------------------------------

def _outer(data):
    clock, sessions, history, techs = None, [], {}, set()
    guid = snapshots = snapshot = effect = good = None
    for p, v in walk(data):
        if len(p) < 2 or p[0] != 'MetaGameManager':
            continue
        if p[1] == 'GameTotal':
            clock = _int(v)
        elif p[1] == 'GameSessions' and v is not None:
            if p[-1] == 'SessionGUID':
                guid = _int(v)
            elif p[-1] == 'BinaryData' and v:
                sessions.append((guid, v))
        elif p[1] == 'MetaEffectManager' and v is not None and p[2:4] == ['Effects', 'T1']:
            if p[-1] == 'Guid':
                effect = _int(v)
            elif p[-1] == 'TargetParticipant' and _int(v) == OWN:
                techs.add(effect)
        elif p[1] == 'EconomyStatisticManager' and p[3:4] == ['areaHistory']:
            k = p[4:]
            if k == ['A32768']:
                snapshots = history[int.from_bytes(v[:4], 'little')] = []
            elif k == ['T1', 'Snapshots', 'T1']:
                snapshot = {}
                snapshots.append(snapshot)
            elif len(k) == 4 and v is not None:
                snapshot[k[3]] = _int(v)
            elif len(k) == 4:
                snapshot[k[3]], good = {}, None
            elif len(k) == 5:                       # alternating: good, amount
                if good is None:
                    good = _int(v)
                else:
                    snapshot[k[3]][good] = _int(v) if k[3] == 'AmountPerProduct' else _float(v)
                    good = None
    return clock, sessions, history, techs


def _snapshots(raw):
    """[[t, {good: [production, consumption, stock]}]]; stock is None in saves from before the game recorded it."""
    raw = [s for s in raw if 'CreationTime' in s]
    kinds = ('GenerationPerProduct', 'ConsumptionPerProduct', 'AmountPerProduct')
    goods = sorted({g for s in raw for k in kinds for g, n in s.get(k, {}).items() if n})
    if len(raw) > SNAPSHOTS or len(goods) > GOODS:          # every good is listed in every snapshot
        raise ValueError('too many snapshots')
    out = []
    for s in sorted(raw, key=lambda s: s['CreationTime']):
        gen, con, stock = (s.get(k, {}) for k in kinds)
        out.append([s['CreationTime'], {str(g): [round(gen.get(g, 0), 3), round(con.get(g, 0), 3),
                                                 stock.get(g, 0) if stock else None] for g in goods}])
    return out


# --- sessions: islands and their buildings ----------------------------------------------------------------------

OBJECT_FIELDS = {'guid', 'StateBits', 'Pausable/PausedReasons', 'Health/IsDead', 'Factory7/CurrentProductivity',
                 'Factory7/ProductionState/Productivity', 'Factory7/ProductionState/InProgress'}


def _session(data):
    """Raw data of the own islands (key -> dict) and the effects on the whole province."""
    islands, effects = {}, set()
    island = key = good = visit = partner = None
    for p, v in walk(data):
        if len(p) < 3 or p[0] != 'GameSessionManager':
            continue
        if p[1] == 'AreaInfo':
            k = p[3:]
            if p[2] == 'A32768':
                key = int.from_bytes(v[:4], 'little')
                island = {'trends': {}, 'visits': [], 'objects': [], 'effects': set(), 'stock': {}}
            elif not k:
                continue
            elif k == ['OwnerProfile']:             # stands before everything that matters
                if _int(v) == OWN:
                    islands[key] = island
            elif len(k) == 1:
                island[k[0]] = v
            elif key not in islands:
                continue
            elif k in (['AreaEconomy', 'StrgLrg'], ['AreaEconomy', 'StrgSmll']):
                island['stock'] = _stock(v, k[1] == 'StrgSmll')
            elif k[:2] == ['AreaEconomy', 'StorageTrends'] and v is not None:
                if len(k) == 3:
                    good = island['trends'][_int(v)] = []
                elif k[3:] == ['Points', 'A32768']:
                    good.append(_int(v))
                elif k[3:] == ['LastPointTime']:
                    island['last_point'] = _int(v)
            elif k[:2] == ['PassiveTrade', 'History'] and len(k) > 3:
                # own routes (by route) and foreign traders (by trader); no delivery is in both lists
                if k[3:] == ['A32768']:
                    partner = ('r' if k[2] == 'TradeRouteEntries' else 't') + str(_int(v))
                elif k[3:] == ['T1', 'T1']:
                    if v is None:
                        visit = {'id': partner, 'goods': []}
                        island['visits'].append(visit)
                elif v is not None:
                    if k[-1] == 'GoodGuid':
                        visit['goods'].append([_int(v), 0])
                    elif k[-1] == 'GoodAmount':
                        visit['goods'][-1][1] = _int(v)
                    elif k[-1] == 'TotalPrice' and 'TradedGoods' in k:
                        visit['goods'][-1].append(_int(v))
                    elif k[-1] in ('ExecutionTime', 'Finalized'):
                        visit[k[-1]] = _int(v)
        elif p[1] == 'AreaManagers' and p[2].startswith('AreaManager_') and len(p) > 5:
            own = islands.get(int(p[2][12:]))
            if own is None:
                continue
            if p[3] == 'AreaObjectManager' and p[5] == 'objects' and len(p) > 6:
                if len(p) == 7 and v is None:
                    own['objects'].append({})
                elif v is not None and '/'.join(p[7:]) in OBJECT_FIELDS:
                    own['objects'][-1]['/'.join(p[7:])] = v
            elif p[3] == 'AreaEffectManager' and p[4] == 'Effects' and p[-1] == 'Guid':
                own['effects'].add(_int(v))
        elif p[1:3] == ['SessionEffectManager', 'Effects'] and p[-1] == 'Guid':
            effects.add(_int(v))
    return islands, effects


def _stock(raw, small):
    """First half the goods (each as distance to the previous one, minus 1), second half the amounts.

    32 bits each; in the small form (few goods, small numbers) only the first good, the rest are bytes.
    """
    numbers = [int.from_bytes(raw[:4], 'little'), *raw[4:]] if small else struct.unpack(f'<{len(raw) // 4}I', raw)
    half, good, stock = len(numbers) // 2, -1, {}
    if half > GOODS:
        raise ValueError('too many goods')
    for step, amount in zip(numbers[:half], numbers[half:]):
        good += step + 1
        stock[good] = amount
    return stock


def _stock_history(trends, last):
    """One point per full minute of the save clock, so that points of overlapping saves have the same time."""
    points = {g: pts for g, pts in trends.items() if any(pts)}
    if not points:
        return []
    count, out = max(map(len, points.values())), []
    first = last - (count - 1) * POINT_MS
    for t in range(-(-first // MINUTE) * MINUTE, last + 1, MINUTE):
        back = round((last - t) / POINT_MS) + 1         # points are stored oldest first
        out.append([t, {str(g): pts[-back] for g, pts in points.items() if back <= len(pts)}])
    return out


def _visits(raw):
    """[[t, 'r<route>' or 't<trader>', {good: net amount}]], two ships in the same moment are added up."""
    merged = {}
    for visit in raw:
        if visit.get('Finalized') and 'ExecutionTime' in visit:
            goods = merged.setdefault((visit['ExecutionTime'], visit['id']), collections.Counter())
            for good, amount, *_ in visit['goods']:
                if good != MONEY:
                    goods[str(good)] += amount
    return [[t, partner, {g: n for g, n in goods.items() if n}] for (t, partner), goods in sorted(merged.items()) if any(goods.values())]


def _deals(raw):
    """[[t, 't<trader>', {good: money}]]: what was paid for the goods of each visit by another participant."""
    merged = {}
    for visit in raw:
        if visit['id'].startswith('t') and visit.get('Finalized') and 'ExecutionTime' in visit:
            money = merged.setdefault((visit['ExecutionTime'], visit['id']), collections.Counter())
            for good, _, *price in visit['goods']:
                if price:
                    money[str(good)] += price[0]
    return [[t, partner, dict(money)] for (t, partner), money in sorted(merged.items()) if money]


def _is_plan(obj):
    return 'StateBits' in obj                           # blueprints, not built yet


def _is_ruin(obj):
    return 'Health/IsDead' in obj or obj.get('Pausable/PausedReasons', b'')[-4:-3] == b'1'


def _capacity(island):
    """(limit per good or None, {good: other limit} for the goods a granary takes)"""
    buildings = [(_int(o['guid']), _is_ruin(o)) for o in island['objects'] if 'guid' in o and not _is_plan(o)]
    posts = [RUINED_POST if ruin else POSTS[g] for g, ruin in buildings if g in POSTS]
    if not posts or MYTHIC_KEEPER in island['effects']:
        return None, {}
    limit = sum(posts) + sum(DEPOTS.get(g, 0) for g, ruin in buildings if not ruin)
    limit += CERES_STORAGE if CERES in island['effects'] else 0
    granary = sum(GRANARIES.get(g, 0) for g, ruin in buildings if not ruin)
    return limit, {str(g): limit + granary for g in GRANARY_GOODS} if granary else {}


def _factories(objects, buildings, fuel_factor, harvest):
    """Rates per minute. PausedReasons is a row of 0/1, last = paused by the player, fourth last = ruin.

    A building that has its materials (InProgress) but stands still without being paused has no workers.
    """
    sums = {k: collections.Counter() for k in ('out_now', 'in_now', 'out_max', 'in_max', 'paused_out', 'paused_in')}
    count = collections.Counter()
    for o in objects:
        guid = _int(o.get('guid', b''))
        building = buildings.get(str(guid))
        if not building or _is_plan(o) or _is_ruin(o) or 'Factory7/CurrentProductivity' not in o:
            continue
        count[str(guid)] += 1
        now = max(0.0, _float(o['Factory7/CurrentProductivity']))       # includes boosts, workers, trees, fields
        average = _float(o.get('Factory7/ProductionState/Productivity', bytes(4)))
        full = max(1.0, now, average)
        stopped = b'1' in o.get('Pausable/PausedReasons', b'') or (now == 0 and 'Factory7/ProductionState/InProgress' in o)
        cycles = MINUTE / building['cycle_ms']
        for side in ('out', 'in'):
            extra = 1 if side == 'out' and harvest and guid in RIVERBANK else 0
            rates = [(g, (n + extra) * cycles * now, (n + extra) * cycles * full) for g, n in building.get(side, {}).items()]
            if side == 'in':
                # as the game's statistics book it: less fuel per building the higher its boost (it really burns min(1, now))
                rates += [(g, n * fuel_factor * (min(now, 1 / now) if now else 0), n * fuel_factor / full)
                          for g, n in building.get('fuel', {}).items()]
            for good, rate, most in rates:
                sums[side + '_now'][good] += rate
                sums[side + '_max'][good] += most
                if stopped:
                    sums['paused_' + side][good] += most
    return {**{k: {g: round(n, 3) for g, n in c.items()} for k, c in sums.items()}, 'buildings': dict(count)}


# --- interface --------------------------------------------------------------------------------------------------

def read(path, gamedata):
    data, setup, saved = _open(path)
    info = {p[-1]: v for p, v in walk(setup) if v is not None and p[-1] in ('GameSeed', 'CreationTimeStamp', 'SavegameProfileDisplayName')}
    clock, sessions, history, techs = _outer(data)
    del data
    fuel_factor = 1 / (1 + sum(COAL_TECHS.get(t, 0) for t in techs))
    islands = []
    while sessions:
        session, blob = sessions.pop(0)
        own, effects = _session(blob)
        for key, raw in own.items():
            name = raw['CityName'][:200].decode('utf-16le', 'replace') if raw.get('CityName') else \
                gamedata['texts'].get(str(_id(raw.get('CityNameGuid', b'')))) or f'#{key}'
            capacity, capacity_goods = _capacity(raw)
            stock = dict.fromkeys(raw['trends'], 0)
            for good, amount in raw['stock'].items():       # listed with 0 = storage full: take the newest trend point
                stock[good] = amount or (raw['trends'].get(good) or [0])[-1]
            islands.append({
                'key': key, 'session': session, 'name': name.strip(),
                'capacity': capacity, 'capacity_goods': capacity_goods,
                'stock': {str(g): n for g, n in stock.items()},
                'stock_history': _stock_history(raw['trends'], raw.get('last_point', clock)),
                'visits': _visits(raw['visits']),
                'deals': _deals(raw['visits']),
                'history': _snapshots(history.get(key, [])),
                'factories': _factories(raw['objects'], gamedata['buildings'], fuel_factor, HARVEST_SEASON in effects)})
    return {'play': {'id': f"{_id(info['GameSeed'])}-{_id(info['CreationTimeStamp'])}",
                     'name': info.get('SavegameProfileDisplayName', b'').decode('utf-16le', 'replace') or pathlib.Path(path).parent.name},
            'file': pathlib.Path(path).name, 'saved': saved, 'clock': clock, 'islands': islands}


def newest(accounts_dir):
    """All savegames below the accounts folder, newest first."""
    found = []
    for path in pathlib.Path(accounts_dir).glob('**/*.a8s'):
        if path.name.lower() != 'accountdata.a8s':
            try:
                found.append((path.stat().st_mtime, path))
            except OSError:                 # replaced by the game right now
                pass
    return [path for _, path in sorted(found, reverse=True)]


def main(source, gamedata_file, target):
    kernel = ctypes.WinDLL('kernel32')
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.SetPriorityClass(ctypes.c_void_p(kernel.GetCurrentProcess()), 0x4000)       # below normal: the game goes first
    with open(gamedata_file, encoding='utf-8') as f:
        result = read(source, Mods(pathlib.Path(gamedata_file).parent).merged(json.load(f)))
    text = json.dumps(result, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    if len(text) > RESULT:
        raise ValueError('too many figures')
    with open(target + '.tmp', 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(target + '.tmp', target)


if __name__ == '__main__':
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
