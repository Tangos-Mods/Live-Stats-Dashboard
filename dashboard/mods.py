"""Goods and workshops of other mods: the live mod tells their names and recipes, their pictures are in the folders of the mods.

What differs from the plain game is kept in <data_dir>/mods.json and laid over the game data, for the page and for savegame.py."""
import json
import os
import re
import threading
import time
from pathlib import Path

import gamedata

LIVE_MOD, NEEDED = "live-stats-dashboard-tango", (1, 2, 0)          # the oldest version that tells this dashboard everything
PAGE = "https://mod.io/g/anno-117-pax-romana/m/live-stats-dashboard-tango"
RETRY_S = 60                        # until the next attempt if the file could not be saved


def _last_start(log):
    """(name@version, folder) of each mod in the last start of the game, in the order they were loaded."""
    try:
        text = Path(log).read_text("utf-8", "replace")
    except OSError:
        return []
    return re.findall(r"\] Load \".*\" (\S+) \(from \"(.+)\"\)$", text[text.rfind("] Search mods..."):], re.M)


def versions(log):
    return [name for name, _ in _last_start(log)]


def outdated(versions):
    """The version of the live mod if it is too old for this dashboard, else None."""
    for name, _, version in (entry.rpartition("@") for entry in versions):
        if name == LIVE_MOD and tuple(map(int, re.findall(r"\d+", version))) < NEEDED:
            return version
    return None


def folders(log, game):
    """The folders of the mods, the one that was loaded last first."""
    return [Path(folder.replace("<game dir>", str(game))) for _, folder in reversed(_last_start(log))]


def _amounts(text):
    return {str(int(g)): float(n) for g, n in (item.split(":") for item in text.split(",") if item)}


class Mods:
    def __init__(self, own):
        self.own, self.file = Path(own), Path(own) / "mods.json"
        self.game = {"goods": {}, "buildings": {}}          # the plain game, see gamedata.py
        self.changed = 0                                    # when something new was heard, 0: all of it has been settled
        self.lock = threading.Lock()                        # the log is read by more than one thread
        try:
            self.data = json.loads(self.file.read_text("utf-8"))
        except (OSError, ValueError):
            self.data = {"goods": {}, "buildings": {}}

    def loaded(self, versions):
        """A savegame has been loaded. With other mods than last time everything is told anew, as some of it may be gone."""
        with self.lock:
            if self.data.get("mods") != versions:
                if self.data["goods"] or self.data["buildings"]:
                    self.changed = time.monotonic()
                self.data = {"mods": versions, "goods": {}, "buildings": {}}

    def hear(self, kind, fields):
        """A description out of the game's log, see island.GameLog.NEWS."""
        try:
            if kind == "G":
                guid, path, name = fields
                part, new = "goods", {"name": gamedata._clean(name), "path": path}
            else:
                guid, cycle, made, used, coal, name = fields
                part, new = "buildings", {"name": gamedata._clean(name), "cycle_ms": int(cycle), "out": _amounts(made), "in": _amounts(used),
                                          "coal": coal == "1"}
                if new["cycle_ms"] <= 0:
                    return
            guid = str(int(guid))
        except ValueError:
            return
        with self.lock:
            plain, old = self.game[part].get(guid), self.data[part].get(guid)
            if plain and new["name"] == plain["name"] and (kind == "G" or new["coal"] == bool(plain["fuel"]) and all(
                    new[k] == plain[k] for k in ("cycle_ms", "out", "in"))):
                if old:
                    del self.data[part][guid]
                    self.changed = time.monotonic()
            elif not old or any(old[k] != v for k, v in new.items()) or kind == "G" and "icon" not in old:
                self.data[part][guid], self.changed = new, time.monotonic()

    def settle(self, places, game):
        """Finds the pictures of new goods in the folders of the mods (places) or in the game's archives, and saves everything."""
        with self.lock:
            new, self.changed = {g: v for g, v in self.data["goods"].items() if "icon" not in v}, 0
        files = None
        for guid, good in new.items():
            image = None
            try:
                if re.fullmatch(r"data/[^:*?\"<>|\\]+\.(png|dds)", good["path"], re.I) and ".." not in good["path"]:
                    stem = good["path"][:-4]
                    names = good["path"], f"{stem}_0.dds", f"{stem.replace('/fhd/', '/4k/')}_0.dds"
                    if file := next((p / n for p in places for n in names if (p / n).is_file()), None):
                        image = gamedata.picture(file)
                    elif game and guid not in self.game["goods"]:
                        files = files if files is not None else gamedata._find_files(gamedata._archives(game))
                        image = gamedata._icon(files, good["path"])
                if image:
                    image.save(self.own / "icons" / f"mod-{guid}.png", optimize=True)
            except PermissionError:                         # in use, looked for again at the next load
                continue
            except Exception:                               # damaged, or a kind of picture Pillow cannot read
                image = None
            if image or game:                               # else it is looked for again at the next load
                good["icon"] = f"mod-{guid}.png" if image else None
        with self.lock:
            text = json.dumps(self.data, ensure_ascii=False, separators=(",", ":"))
        part = self.file.with_suffix(".part")
        try:
            part.write_text(text, "utf-8")
            os.replace(part, self.file)
        except OSError:                                     # savegame.py or a virus scanner is reading it
            self.changed = time.monotonic() + RETRY_S

    def merged(self, game):
        """The game data with the goods and workshops of the mods in it."""
        coal = next((b["fuel"] for b in game["buildings"].values() if b["fuel"]), {})
        goods, buildings = dict(game["goods"]), dict(game["buildings"])
        with self.lock:
            for guid, good in self.data["goods"].items():
                old = goods.get(guid, {})
                goods[guid] = {"name": good["name"] or old.get("name"), "icon": good.get("icon") or old.get("icon")}
            for guid, building in self.data["buildings"].items():
                old = buildings.get(guid, {})
                buildings[guid] = {**old, **{k: v for k, v in building.items() if k != "coal"}, "fuel": (old.get("fuel") or coal) if building["coal"] else {}}
        return {**game, "goods": goods, "buildings": buildings}
