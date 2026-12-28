"""Run from the project folder: python -m unittest tests.test_gamedata

Fake archives check the rules (load order, inheritance, cache); the installed game and the reference save and
recordings (skipped where missing) check the real data.
"""
import base64
import io
import json
import logging
import os
import re
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

from PIL import Image

import gamedata
import places

REF = Path(os.environ.get("ANNO_REF", "no-reference-files"))
GAME = places.game_folder()
TEXTS = gamedata.TEXTS.format("german")


def make_rda(path, files, flags=0):
    """A small archive like the game's: flags 1 = compressed, 4 = all files in one block."""
    body, rows, block = b"", b"", b""
    for name, data in files.items():
        packed = zlib.compress(data) if flags == 1 else data
        offset = len(block) if flags & 4 else 792 + len(body)
        rows += name.encode("utf-16le").ljust(520, b"\0") + struct.pack("<QQQQQ", offset, len(packed), len(data), 0, 0)
        body, block = body + packed, block + data
    tail = b""
    if flags & 4:
        body = zlib.compress(block) if flags & 1 else block
        tail = struct.pack("<QQ", len(body), len(block))
    table = zlib.compress(rows) if flags & 1 else rows
    start = 792 + len(body) + len(table) + len(tail)
    header = b"Resource File V2.2".ljust(784, b"\0") + struct.pack("<Q", start)
    path.write_bytes(header + body + table + tail + struct.pack("<IIQQQ", flags, len(files), len(table), len(rows), 0))


def asset(guid, inner, template="Production", base=None):
    kind = f"<BaseAssetGUID>{base}</BaseAssetGUID>" if base else f"<Template>{template}</Template>"
    return (f"<Asset>{kind}<Values><Standard><GUID>{guid}</GUID><Name>N{guid}</Name><IconFilename>data/ui/fhd/base/icon_content/"
            f"g{guid}.png</IconFilename></Standard>{inner}</Values></Asset>")


def dds(color):
    out = io.BytesIO()
    Image.new("RGBA", (128, 128), color).save(out, "DDS")
    return out.getvalue()


ITEM = "<Item><Product>{}</Product><Amount>{}</Amount></Item>"
FAKE = {
    gamedata.ASSETS: "<AssetList>" + "".join([
        "<Asset><Template>X</Template><Values><Standard><GUID>1</GUID></Standard><Fuel><Products><Item><FuelProduct>11</FuelProduct>"
        "<ProductionTime>120000</ProductionTime></Item></Products></Fuel><Other><Asset>10</Asset></Other></Values></Asset>",
        asset(10, "<Text><OasisId>-10</OasisId></Text><Product><StorageLevel>Building</StorageLevel></Product>", "Product"),
        asset(11, "<Text><OasisId>-11</OasisId></Text><Product><StorageLevel>Building</StorageLevel></Product>", "Product"),
        asset(12, "<Product><StorageLevel>Building</StorageLevel><IsAbstract>1</IsAbstract></Product>", "Product"),
        asset(13, "<Product />", "Product"),
        asset(20, f"<FactoryBase><FactoryInputs>{ITEM.format(11, 2)}</FactoryInputs><FactoryOutputs>{ITEM.format(10, 1)}</FactoryOutputs>"
                  "<NeedsFuelInput>1</NeedsFuelInput></FactoryBase>"),
        asset(21, "<FactoryBase><CycleTime>90</CycleTime></FactoryBase>", base=20),
        asset(22, f"<FactoryBase><FactoryOutputs>{ITEM.format(10, 1)}</FactoryOutputs></FactoryBase>", "Slow"),
        asset(23, "<FactoryBase />"),
        asset(30, "<Region><CityNames><Item><Name>-30</Name></Item></CityNames><CityNamesFolder>-99</CityNamesFolder></Region>", "Region"),
        asset(40, "<Session /><Text><OasisId>-40</OasisId></Text>", "Session")]) + "</AssetList>",
    gamedata.TEMPLATES: "<T><Template><Name>Slow</Name><Properties><FactoryBase><CycleTime>45</CycleTime></FactoryBase></Properties></Template>"
                        "<Template><Name>Production</Name><Properties><FactoryBase /></Properties></Template></T>",
    gamedata.PROPERTIES: "<P><DefaultValues><FactoryBase><CycleTime>30</CycleTime></FactoryBase>"
                         "<Product><StorageLevel>Meta</StorageLevel></Product></DefaultValues></P>",
    TEXTS: "<TextExport><Texts>" + "".join(f"<Text><LineId>-{i}</LineId><Text>{t}</Text></Text>" for i, t in [
        (10, "Oliven\u00adöl"), (11, "Kohle"), (30, "Zycada "), (31, "Sepat &amp; Söhne"), (32, "Musaru"), (33, "Sonstiges"),
        (40, "Latium")]) + "</Texts></TextExport>",
    gamedata.TEXTS.format("english"): "<TextExport><Texts><Text><LineId>-11</LineId><Text>Coal</Text></Text></Texts></TextExport>",
    gamedata.TEXT_NAMES: "<TextExport><Texts>" + "".join(
        f"<Text><LineId>-{i}</LineId><Name>{n}</Name><FolderId>-{f}</FolderId></Text>" for i, n, f in [
            (31, "x", 99), (32, "Island Names Zara 02", 1), (33, "Incident with Island Name", 1)]) + "</Texts></TextExport>",
}


class FakeGame(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.main = self.root / "maindata"
        self.main.mkdir()
        make_rda(self.main / "config.rda", {k: v.encode() for k, v in FAKE.items()}, 5)
        make_rda(self.main / "ui.rda", {"data/ui/4k/base/icon_content/g10_0.dds": dds("red"), gamedata.FONT: b"font"}, 1)
        make_rda(self.main / "zz_patchfiles_150.rda", {"data/ui/4k/base/icon_content/g10_0.dds": dds("green")})
        make_rda(self.main / "zz_patchfiles_300.rda", {"data/ui/4k/base/icon_content/g10_0.dds": dds("blue")}, 4)

    def load(self, language="german"):
        return gamedata.load(self.root, self.root / "data", language)

    def test_content(self):
        d = self.load()
        self.assertEqual(d["goods"], {"10": {"name": "Olivenöl", "icon": "10.png"}, "11": {"name": "Kohle", "icon": None}})
        self.assertEqual(d["buildings"]["20"], {"name": "N20", "cycle_ms": 30000, "out": {"10": 1}, "in": {"11": 2}, "fuel": {"11": 0.5}, "regions": []})
        self.assertEqual(d["buildings"]["21"], {"name": "N21", "cycle_ms": 90000, "out": {"10": 1}, "in": {"11": 2}, "fuel": {"11": 0.5}, "regions": []})
        self.assertEqual(d["buildings"]["22"]["cycle_ms"], 45000)
        self.assertNotIn("23", d["buildings"])
        self.assertEqual(d["texts"], {"-30": "Zycada", "-31": "Sepat & Söhne", "-32": "Musaru"})
        self.assertEqual(d["sessions"], {"40": "Latium"})

    def test_newest_patch_wins(self):
        self.load()
        with Image.open(self.root / "data" / "icons" / "10.png") as icon:
            self.assertEqual((icon.size, icon.mode, icon.getpixel((32, 32))), ((64, 64), "RGBA", (0, 0, 255, 255)))

    def test_cache(self):
        first = self.load()
        cache = self.root / "data" / "gamedata.json"
        cache.write_text(json.dumps({**first, "mark": 1}), encoding="utf-8")
        self.assertEqual(self.load().get("mark"), 1)                        # unchanged archives: cache is used
        texts = FAKE[TEXTS].replace("Kohle", "Holzkohle").encode()
        make_rda(self.main / "zz_patchfiles_301.rda", {TEXTS: texts}, 1)
        self.assertEqual(self.load()["goods"]["11"]["name"], "Holzkohle")   # a new patch: rebuilt
        cache.write_text("{broken", encoding="utf-8")
        self.assertEqual(self.load()["goods"]["11"]["name"], "Holzkohle")

    def test_language_and_font(self):
        self.assertEqual(self.load()["goods"]["11"]["name"], "Kohle")
        self.assertEqual(self.load("english")["goods"]["11"]["name"], "Coal")   # not from the cache
        self.assertEqual((self.root / "data" / "fonts" / "albertusnova-regular.otf").read_bytes(), b"font")

    def test_ids_are_never_paths(self):
        """They name the files of the icons."""
        product = "<Product><StorageLevel>Building</StorageLevel></Product>"
        config = {k: v.encode() for k, v in FAKE.items()}
        ids = [str(self.root / "planted"), "../planted", "", "1" * 40]
        config[gamedata.ASSETS] = FAKE[gamedata.ASSETS].replace("</AssetList>", "".join(
            asset(i, product, "Product").replace(f"g{i}.png", "g10.png") for i in ids) + "</AssetList>").encode()
        make_rda(self.main / "config.rda", config, 5)
        self.assertEqual(set(self.load()["goods"]), {"10", "11"})
        self.assertEqual([p.name for p in self.root.rglob("*.png")], ["10.png"])

    def test_huge_picture(self):
        """A small file can hold a picture that fills the memory."""
        file = io.BytesIO()
        Image.new("1", (5000, 10)).save(file, "PNG")
        with self.assertRaises(ValueError):
            gamedata.picture(file)

    def test_unreadable_game(self):
        good = self.load()
        (self.main / "zz_patchfiles_302.rda").write_bytes(b"half copied")
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.assertEqual(self.load(), good)                                 # keeps the last known data
        self.assertEqual(gamedata.load(None, self.root / "data"), good)      # game not found
        (self.root / "data" / "gamedata.json").unlink()
        self.assertRaises(ValueError, self.load)


@unittest.skipUnless(GAME, "game not installed here")
class RealGame(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.icons = Path(cls.folder.name) / "icons"
        cls.d = gamedata.load(GAME, cls.folder.name)

    def test_size(self):
        self.assertGreaterEqual(len(self.d["goods"]), 143)
        self.assertGreaterEqual(len(self.d["buildings"]), 248)
        self.assertGreaterEqual(sum(1 for b in self.d["buildings"].values() if b["fuel"] == {"2085": 0.5}), 41)
        self.assertEqual(self.d["sessions"], {"3245": "Latium", "6627": "Albion", "149679": "Aegyptus"})

    def test_english(self):
        with tempfile.TemporaryDirectory() as folder:
            d = gamedata.load(GAME, folder, "english")
        for part in ("goods", "buildings", "texts"):
            self.assertEqual(d[part].keys(), self.d[part].keys(), part)
        self.assertLessEqual(self.d["sessions"].keys(), d["sessions"].keys())   # test maps have names here
        self.assertEqual((d["goods"]["2137"]["name"], d["sessions"]["6627"]), ("Bread", "Albion"))

    def test_recipes(self):
        """Read by hand from the raw XML."""
        for guid, *expected in [
                ("3174", "Bäckerei", 60, "2137", ["2119"], True), ("3177", "Winzer", 45, "2138", ["2070", "2076"], False),
                ("5947", "Ziegelei", 60, "2176", ["2102"], True), ("3091", "Ziegelei", 60, "2176", ["2086"], True),
                ("2880", "Köhler", 30, "2085", [], False), ("144810", "Kohlemine", 30, "2085", [], False),
                ("3089", "Sägewerk", 30, "2174", ["2077"], False), ("5959", "Salsicium", 60, "8405", ["2074", "31701"], True),
                ("55963", "Horner", 120, "55954", ["2105", "2100"], False), ("31753", "Goldwäscher", 240, "31697", [], False),
                ("152731", "Lampenformer", 90, "151700", ["2102", "151687"], True), ("152389", "Brauerei", 60, "2154", ["2131"], False),
                ("152649", "Kollyrist", 90, "151694", ["2132", "2085"], False), ("145229", "Caelator", 180, "145220", ["145102", "2084"], False)]:
            name, seconds, out, used, fuel = expected
            self.assertEqual({k: v for k, v in self.d["buildings"][guid].items() if k != "regions"}, {
                "name": name, "cycle_ms": seconds * 1000, "out": {out: 1}, "in": dict.fromkeys(used, 1),
                "fuel": {"2085": 0.5} if fuel else {}}, guid)
        self.assertEqual(self.d["buildings"]["153793"]["in"], {"2178": 3, "2179": 4, "2152": 2, "2127": 4, "8562": 5, "2123": 5})
        self.assertEqual([self.d["buildings"][g]["regions"] for g in ("3199", "55962")], [["Roman"], ["Celtic"]])
        self.assertEqual([self.d["regions"][s] for s in ("3245", "6627")], ["Roman", "Celtic"])

    def test_names_and_icons(self):
        for b in self.d["buildings"].values():
            self.assertTrue(b["name"] and b["name"].isprintable() and b["cycle_ms"] > 0, b)
            self.assertLessEqual(b["out"].keys() | b["in"].keys() | b["fuel"].keys(), self.d["goods"].keys())
        for guid, good in self.d["goods"].items():
            self.assertTrue(good["name"].isprintable() and not good["name"].startswith("Good "), good)
            with Image.open(self.icons / good["icon"]) as icon:
                self.assertEqual((icon.size, icon.mode), ((64, 64), "RGBA"))
                low, high = icon.getchannel("A").getextrema()
                self.assertTrue(low == 0 and high > 240, good)              # transparent around, solid inside

    def test_patched_versions_win(self):
        files = gamedata._find_files(gamedata._archives(GAME))
        copies = REF / "rda/cfg/config"
        if copies.is_dir():
            for name in (gamedata.ASSETS, gamedata.TEMPLATES, gamedata.PROPERTIES, TEXTS):
                self.assertEqual(gamedata.read(files[name]), (copies / name).read_bytes(), name)
        kohl = files["data/ui/4k/dlc03/icon_content/production_goods/icon_3d_kohl_goods_0.dds"]
        self.assertGreaterEqual(Path(kohl[5]).name, "zz_patchfiles_300.rda")    # also in ui.rda and zz_patchfiles_200

    @unittest.skipUnless((REF / "save/sess2.bin").exists(), "reference save missing")
    def test_covers_reference_save(self):
        sys.path.insert(0, str(REF / "ref"))
        self.addCleanup(sys.path.remove, str(REF / "ref"))
        from walk import walk
        number = lambda b: str(int.from_bytes(b, "little", signed=True))
        stock, traded, names = set(), set(), set()
        for n in range(3):
            for path, value in walk((REF / f"save/sess{n}.bin").read_bytes()):
                if value and path[-1] == "CityNameGuid":
                    names.add(number(value))
                elif value and path[-1] == "GoodGuid":
                    traded.add(number(value))
                elif value and path[-1] == "A32768" and path[-2] == "StorageTrends":
                    stock.add(number(value))
        self.assertGreater(len(stock), 100)
        self.assertLessEqual(stock, self.d["goods"].keys())
        # money, "all goods" of traders and two ship/villa items are no goods
        self.assertLessEqual(traded - self.d["goods"].keys(), {"1010017", "32025", "71554", "144850"})
        self.assertGreater(len(names), 60)
        self.assertLessEqual(names, self.d["texts"].keys())
        self.assertLessEqual({"Silvanium", "Capitoline", "Mistletown", "Nilopolis", "Sepat der Sterne"}, {self.d["texts"][n] for n in names})

    @unittest.skipUnless((REF / "save/data.a7s.bin").exists(), "reference save missing")
    def test_covers_snapshots(self):
        """Snapshots hold product, value, product, value ... as 4-byte numbers; product 0 stands for "no good"."""
        sys.path.insert(0, str(REF / "ref"))
        self.addCleanup(sys.path.remove, str(REF / "ref"))
        from walk import walk
        keys, lists = set(), []
        for path, value in walk((REF / "save/data.a7s.bin").read_bytes()):
            if "areaHistory" in path:
                if value is None and path[-1].endswith("PerProduct"):
                    lists.append([])
                elif value is not None and path[-1] == "A32768" and path[-2].endswith("PerProduct"):
                    lists[-1].append(value)
        for values in lists:
            keys.update(str(int.from_bytes(v, "little")) for v in values[::2])
        self.assertGreater(len(keys), 50)
        self.assertLessEqual(keys - {"0"}, self.d["goods"].keys())

    @unittest.skipUnless((REF / "pipesrc/censio").is_dir(), "recordings missing")
    def test_covers_recordings(self):
        goods, buildings = set(), set()
        for file in (REF / "pipesrc/censio").glob("*.jsonl"):
            for frame in re.findall(r'"frame":"(.*?)"', file.read_text(encoding="utf-8")):
                b = base64.b64decode(frame)
                if b[0] != 3:
                    continue
                at = 9 + b[8] + 8
                count, at = struct.unpack_from("<i", b, at)[0], at + 4
                for _ in range(count):
                    goods.add(str(struct.unpack_from("<i", b, at)[0]))
                    at += 48
                    for target in (set(), buildings):
                        pairs = struct.unpack_from("<i", b, at)[0]
                        target.update(str(g) for g in struct.unpack_from(f"<{2 * pairs}i", b, at + 4)[::2])
                        at += 4 + 8 * pairs
        self.assertGreater(len(goods), 100)
        self.assertLessEqual(goods - {"0"}, self.d["goods"].keys())         # 0 stands for "no good"
        self.assertLessEqual(buildings, self.d["buildings"].keys())


if __name__ == "__main__":
    unittest.main()
