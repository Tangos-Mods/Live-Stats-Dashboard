"""Static game data (goods, recipes, default island names, provinces, icons, a font) read from the installed Anno 117.

load() reads the game's .rda archives (never writes to them) and caches the result in <data_dir>: gamedata.json,
icons/<good>.png and fonts. None of it comes with this program, it belongs to the game. entries()/read() also serve savegame.py: a savegame (.a8s) is the same kind of archive.
"""
import ctypes
import hashlib
import io
import json
import logging
import os
import re
import struct
import sys
import time
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

FORMAT = 5                      # raise it when the content of gamedata.json changes, so old caches are rebuilt
ICON_SIZE = 64
LIMIT = 1 << 30                 # nothing larger is unpacked; a large savegame has 90 MB

ASSETS = "data/base/config/export/assets.xml"
TEMPLATES = "data/base/config/export/templates.xml"
PROPERTIES = "data/base/config/export/properties.xml"
TEXTS = "data/base/config/gui/texts_{}.xml"               # one per language
TEXT_NAMES = "data/base/config/gui/texts_metadata.xml"
FONT = "data/fonts/albertusnova-regular.otf"

MONEY = "1010017"
KEEP = {"Standard", "Text", "Product", "FactoryBase", "Session", "Building", "Region", "Participant"}    # the parts of an asset used below
NAME_TAGS = {"FirstHumanCityName", "PredefinedCityName", "NewIslandName"}   # single default island names in assets


# --- .rda archives -------------------------------------------------------------------------------------------------

def unpack(data, limit=None):
    """zlib.decompress() with a limit: a few kilobytes could fill the whole memory."""
    stream = zlib.decompressobj()
    content = stream.decompress(data, limit or LIMIT)
    if not stream.eof:
        raise ValueError("cut off, or too large")
    return content


def entries(path):
    """Yields (name, flags, offset, packed size, size, archive path, memory block) for every file in the archive."""
    size, seen = os.path.getsize(path), set()
    with open(path, "rb") as f:
        head = f.read(792)
        if head[:18] != b"Resource File V2.2":
            raise ValueError(f"not an Anno archive: {path}")
        offset = struct.unpack("<Q", head[784:792])[0]
        while 0 < offset < size:
            if offset in seen:
                raise ValueError(f"the archive leads in a circle: {path}")
            seen.add(offset)
            f.seek(offset)
            flags, count, packed, _, following = struct.unpack("<IIQQQ", f.read(32))
            if count and not flags & (8 | 2):                               # 8 deleted, 2 encrypted
                extra = 16 if flags & 4 else 0
                f.seek(offset - packed - extra)
                table = f.read(packed)
                block = None
                if flags & 4:                                               # all files packed into one block
                    sizes = struct.unpack("<QQ", f.read(16))
                    block = (offset - packed - extra - sizes[0], sizes)
                if flags & 1:
                    table = unpack(table)
                step = len(table) // count
                for i in range(0, count * step, step):
                    name = table[i:i + 520].decode("utf-16le").split("\0")[0]
                    yield (name, flags, *struct.unpack("<QQQ", table[i + 520:i + 544]), path, block)
            offset = following


def read(entry):
    """The content of one file found by entries()."""
    _, flags, offset, packed, size, path, block = entry
    with open(path, "rb") as f:
        if block:
            f.seek(block[0])
            data = f.read(block[1][0])
            return (unpack(data) if flags & 1 else data)[offset:offset + size]
        f.seek(offset)
        data = f.read(packed)
        return unpack(data) if flags & 1 else data


# --- game data -----------------------------------------------------------------------------------------------------

def _archives(game_dir):
    """In load order: a file in a later archive replaces the same file in an earlier one (zz_patchfiles_* are last)."""
    return sorted((Path(game_dir) / "maindata").glob("*.rda"), key=lambda p: p.name.lower())


def _key(archives, language):
    stats = [(p.name, p.stat()) for p in archives]
    return hashlib.sha1(repr((FORMAT, ICON_SIZE, language, [(n, s.st_size, s.st_mtime_ns) for n, s in stats])).encode()).hexdigest()


def _find_files(archives, language="german"):
    """name -> entry of the winning version, for the config files, the font and all icons."""
    configs, found = {ASSETS, TEMPLATES, PROPERTIES, TEXTS.format(language), TEXT_NAMES}, {}
    for path in archives:
        for entry in entries(path):
            name = entry[0].replace("\\", "/").lower()
            if name in configs or name == FONT or (name.startswith("data/ui/") and "/icon_content/" in name and name.endswith(".dds")):
                found[name] = entry
    missing = configs - found.keys()
    if missing:
        raise FileNotFoundError(f"not in the game archives: {sorted(missing)}")
    return found


def _clean(text):
    return " ".join((text or "").replace("\u00ad", "").replace("\u200b", "").split())       # soft hyphens, zero-width spaces, line breaks


class _Assets:
    """The needed parts of assets.xml, with values inherited from base asset, template and property defaults."""

    def __init__(self, files):
        self.values, self.base, self.template = {}, {}, {}
        self.name_ids, self.name_folders, self.fuel = set(), set(), None
        for _, e in ET.iterparse(io.BytesIO(read(files[ASSETS]))):
            if e.tag in NAME_TAGS:
                self.name_ids.add(e.text)
            elif e.tag == "CityNames":
                self.name_ids.update(i.text for i in e.iterfind("Item/Name"))
            elif e.tag == "CityNamesFolder":
                self.name_folders.add(e.text)
            elif e.tag == "Fuel" and e.find("Products/Item/FuelProduct") is not None:
                item = e.find("Products/Item")
                self.fuel = (item.findtext("FuelProduct"), 60000 / float(item.findtext("ProductionTime")))
            elif e.tag == "Asset" and (values := e.find("Values")) is not None:     # nested <Asset>123</Asset> has none
                guid = values.findtext("Standard/GUID")
                self.values[guid] = {c.tag: c for c in values if c.tag in KEEP}
                self.base[guid], self.template[guid] = e.findtext("BaseAssetGUID"), e.findtext("Template")
                e.clear()                                                   # keeps memory low
        self.templates = {t.findtext("Name"): {c.tag: c for c in t.iterfind("Properties/*") if c.tag in KEEP}
                          for t in ET.fromstring(read(files[TEMPLATES])).iter("Template")}
        self.defaults = {c.tag: c for d in ET.fromstring(read(files[PROPERTIES])).iter("DefaultValues")
                         for c in d if c.tag in KEEP}

    def _sources(self, guid):
        """Where a value of this asset may come from, nearest first."""
        seen = set()
        while guid in self.values and guid not in seen:
            seen.add(guid)
            yield self.values[guid]
            if not self.base[guid]:
                yield self.templates.get(self.template[guid], {})
            guid = self.base[guid]
        yield self.defaults

    def has(self, guid, prop):
        return any(prop in s for s in self._sources(guid) if s is not self.defaults)

    def find(self, guid, prop, path):
        for source in self._sources(guid):
            if prop in source and (e := source[prop].find(path)) is not None:
                return e
        return None

    def text(self, guid, prop, path):
        e = self.find(guid, prop, path)
        return None if e is None else e.text

    def amounts(self, guid, path):
        """{good: tons per cycle} of a recipe list."""
        items = self.find(guid, "FactoryBase", path)
        result = {}
        for i in items if items is not None else ():
            good, amount = i.findtext("Product"), float(i.findtext("Amount") or 0)
            if good and amount > 0:
                result[good] = result.get(good, 0) + amount
        return result


def picture(file):
    from PIL import Image                                                   # only needed here, savegame.py does without
    with Image.open(file, formats=("PNG", "DDS")) as image:                  # no others: for some, Pillow starts another program
        if max(image.size) > 4096:                                          # only read here, the memory is taken by convert()
            raise ValueError(f"picture too large: {image.size}")
        return image.convert("RGBA").resize((ICON_SIZE, ICON_SIZE), Image.Resampling.LANCZOS)


def _icon(files, filename):
    """The game's icon as a small picture, or None. Assets name fhd .png files, the archives hold 4k .dds files."""
    stem = (filename or "").lower().removesuffix(".png") + "_0.dds"
    entry = files.get(stem.replace("/fhd/", "/4k/")) or files.get(stem)
    if not entry:
        return None
    return picture(io.BytesIO(read(entry)))


def _build(archives, data_dir, language):
    files = _find_files(archives, language)
    assets = _Assets(files)
    local = {t.findtext("LineId"): t.findtext("Text")
              for t in ET.fromstring(read(files[TEXTS.format(language)])).iterfind("Texts/Text")}

    def name(guid):
        return _clean(local.get(assets.text(guid, "Text", "OasisId")))

    goods, buildings, sessions, regions, traders = {}, {}, {}, {}, {}
    icon_dir = data_dir / "icons"
    icon_dir.mkdir(parents=True, exist_ok=True)
    if FONT in files:
        (data_dir / "fonts").mkdir(exist_ok=True)
        (data_dir / "fonts" / Path(FONT).name).write_bytes(read(files[FONT]))
    if coin := _icon(files, assets.text(MONEY, "Standard", "IconFilename")):
        coin.save(icon_dir / f"{MONEY}.png", optimize=True)         # for what a trade cost
    for guid in assets.values:
        if not re.fullmatch(r"[0-9]{1,15}", guid or ""):                    # it names the file of the icon
            continue
        if (assets.has(guid, "Product") and assets.text(guid, "Product", "StorageLevel") == "Building"
                and assets.text(guid, "Product", "IsAbstract") != "1"):     # abstract: services such as "Markt"
            icon = _icon(files, assets.text(guid, "Standard", "IconFilename"))
            if icon:
                icon.save(icon_dir / f"{guid}.png", optimize=True)
            goods[guid] = {"name": name(guid) or assets.text(guid, "Standard", "Name"),
                           "icon": f"{guid}.png" if icon else None}
        if assets.has(guid, "FactoryBase"):
            made, used = assets.amounts(guid, "FactoryOutputs"), assets.amounts(guid, "FactoryInputs")
            if made or used:                                                # campaign ruins and temples have neither
                burns = assets.text(guid, "FactoryBase", "NeedsFuelInput") == "1"
                buildings[guid] = {
                    "name": name(guid) or assets.text(guid, "Standard", "Name"),
                    "cycle_ms": round(float(assets.text(guid, "FactoryBase", "CycleTime")) * 1000),
                    "out": made, "in": used, "fuel": dict([assets.fuel]) if burns else {},
                    "regions": re.findall(r"\w+", assets.text(guid, "Building", "AssociatedRegions") or "")}
        if assets.has(guid, "Participant") and name(guid):                  # who may come to a trading post
            traders[guid] = name(guid)
        if assets.has(guid, "Session") and name(guid):                      # most test maps have none
            sessions[guid] = name(guid)
            region = assets.text(guid, "Session", "Region")
            regions[guid] = assets.text(region, "Region", "RegionID") or "Roman"    # Latium's region names none

    # Default island names: listed in assets, or only recognisable by the text's folder or internal name.
    name_ids = set(assets.name_ids)
    for t in ET.fromstring(read(files[TEXT_NAMES])).iterfind("Texts/Text"):
        if t.findtext("FolderId") in assets.name_folders or re.match(r"Island Names? |\w*IslandName", t.findtext("Name") or ""):
            name_ids.add(t.findtext("LineId"))
    texts = {i: _clean(local[i]) for i in name_ids if _clean(local.get(i))}
    return {"language": language, "goods": goods, "buildings": buildings, "texts": texts, "sessions": sessions, "regions": regions, "traders": traders}


def _thread_priority(level):
    if sys.platform == "win32":
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentThread.restype = ctypes.c_void_p
        kernel.SetThreadPriority(ctypes.c_void_p(kernel.GetCurrentThread()), level)


def load(game_dir, data_dir, language="german"):
    """The game data; rebuilt (some seconds) only when the game's archives or its language changed. See the module docstring.

    game_dir may be None (not found): then the last known data, if there is any."""
    data_dir, old = Path(data_dir), None
    cache = data_dir / "gamedata.json"
    try:
        old = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    try:
        archives = _archives(game_dir) if game_dir else []
        if not archives:
            raise FileNotFoundError(f"no game archives below {game_dir}")
        key = _key(archives, language)
        if old and old.get("key") == key and all((data_dir / "icons" / g["icon"]).exists() for g in old["goods"].values() if g["icon"]):
            return old
        _thread_priority(-1)                                                # below normal: the game is running
        try:
            data = {"key": key, **_build(archives, data_dir, language)}
        finally:
            _thread_priority(0)
    except Exception:
        if not old:
            raise
        logging.getLogger(__name__).exception("game data not readable, using the last known data")
        return old
    cache.parent.mkdir(parents=True, exist_ok=True)
    part = cache.with_suffix(".part")
    part.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(part, cache)
    return data


if __name__ == "__main__":
    from places import OWN_FILES, game_folder, game_language
    start = time.time()
    sys.stdout.reconfigure(encoding="utf-8")
    d = load(sys.argv[1] if len(sys.argv) > 1 else game_folder(), OWN_FILES, game_language())
    print(f"{len(d['goods'])} goods ({sum(1 for g in d['goods'].values() if g['icon'])} with icon), "
          f"{len(d['buildings'])} production buildings ({sum(1 for b in d['buildings'].values() if b['fuel'])} need fuel), "
          f"{len(d['texts'])} island names, provinces {', '.join(d['sessions'].values())}; {time.time() - start:.1f} s")
