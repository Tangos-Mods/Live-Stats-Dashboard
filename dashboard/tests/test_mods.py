"""Goods and workshops of other mods: what is kept of the live mod's descriptions, and where their pictures come from."""
import json, tempfile, unittest
from pathlib import Path
from unittest import mock

from PIL import Image, UnidentifiedImageError

import mods

GAME = {"goods": {"2137": {"name": "Brot", "icon": "2137.png"}, "2119": {"name": "Mehl", "icon": "2119.png"}}, "texts": {"1": "Porto"},
        "buildings": {"3174": {"name": "Bäckerei", "cycle_ms": 60000, "out": {"2137": 1.0}, "in": {"2119": 1.0}, "fuel": {"2085": 0.5}, "regions": ["Roman"]}}}
BAKERY = ["3174", "60000", "2137:1", "2119:1", "1", "Bäckerei"]
PITCH, BOILER = ["900201", "data/other/pitch.png", "Pech"], ["900301", "45000", "900201:2", "2137:0.125", "1", "Pechsiederei"]


class ModsTest(unittest.TestCase):
    def settle(self, known=None, places=()):
        """With the game installed, but without the picture in its archives."""
        with mock.patch.object(mods.gamedata, "_find_files", return_value={}), mock.patch.object(mods.gamedata, "_archives"), \
                mock.patch.object(mods.gamedata, "_icon", return_value=None):
            (known or self.mods).settle(places, self.folder / "game")

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "own/icons").mkdir(parents=True)
        self.mods = self.start()

    def start(self):
        known = mods.Mods(self.folder / "own")
        known.game = GAME
        return known

    def test_new_goods_and_workshops(self):
        self.mods.hear("G", PITCH)
        self.mods.hear("F", BOILER)
        self.assertTrue(self.mods.changed)
        self.settle()
        self.assertFalse(self.mods.changed)
        for known in self.mods, self.start():                               # also after a restart
            data = known.merged(GAME)
            self.assertEqual(data["goods"]["900201"], {"name": "Pech", "icon": None})
            self.assertEqual(data["buildings"]["900301"], {"name": "Pechsiederei", "cycle_ms": 45000, "out": {"900201": 2}, "in": {"2137": 0.125}, "fuel": {"2085": 0.5}})
            self.assertEqual((data["goods"]["2137"], data["buildings"]["3174"], data["texts"]), (GAME["goods"]["2137"], GAME["buildings"]["3174"], GAME["texts"]))
            known.hear("G", PITCH)
            known.hear("F", BOILER)
            self.assertFalse(known.changed)

    def test_nothing_is_kept_of_the_plain_game(self):
        self.mods.hear("G", ["2137", "data/ui/fhd/bread.png", "Br\u00adot"])
        self.mods.hear("F", BAKERY)
        self.assertFalse(self.mods.changed)
        self.assertEqual(self.mods.merged(GAME), GAME)

    def test_changed_recipe_of_the_game_and_back(self):
        self.mods.hear("F", ["3174", "30000", "2137:1", "2119:1,900201:1", "0", "Bäckerei"])
        self.mods.settle([], None)
        self.assertEqual(self.mods.merged(GAME)["buildings"]["3174"], {"name": "Bäckerei", "cycle_ms": 30000, "out": {"2137": 1}, "in": {"2119": 1, "900201": 1}, "fuel": {}, "regions": ["Roman"]})
        self.mods.hear("F", BAKERY)                                         # the other mod is gone
        self.assertTrue(self.mods.changed)
        self.assertEqual(self.mods.merged(GAME), GAME)

    def test_damaged_descriptions_and_file(self):
        for kind, fields in (("G", ["x", "", ""]), ("F", ["1", "x", "", "", "0", ""]), ("F", ["1", "1", "2137", "", "0", ""]),
                             ("F", ["3174", "0", "2137:1", "2119:1", "1", "Bäckerei"])):       # a planned building has no cycle time
            self.mods.hear(kind, fields)
        self.assertFalse(self.mods.changed)
        (self.folder / "own/mods.json").write_text("{", "utf-8")
        self.assertEqual(self.start().merged(GAME), GAME)

    def test_pictures(self):
        first, second, game = self.folder / "mods/a", self.folder / "mods/b", self.folder / "game"
        for place, name, colour in (first, "pitch", "red"), (second, "pitch", "blue"), (second, "tar", "blue"):
            (place / "data/other").mkdir(parents=True, exist_ok=True)
            Image.new("RGBA", (128, 128), colour).save(place / f"data/other/{name}.png")
        (self.folder / "secret.png").write_bytes((first / "data/other/pitch.png").read_bytes())
        for fields in PITCH, ["900202", "data/other/tar.png", "Teer"], ["900203", "data/ui/fhd/oil.png", "Öl"], ["900204", "data/../../../secret.png", "x"], ["900205", "data/other/none.png", "y"]:
            self.mods.hear("G", fields)
        with mock.patch.object(mods.gamedata, "_find_files", return_value={}), mock.patch.object(mods.gamedata, "_archives"), \
                mock.patch.object(mods.gamedata, "_icon", side_effect=lambda files, path: Image.new("RGBA", (64, 64)) if "oil" in path else None):
            self.mods.settle([first, second], game)
        icon = {g: v["icon"] for g, v in self.mods.merged(GAME)["goods"].items()}
        self.assertEqual({g for g, i in icon.items() if i}, {"2137", "2119", "900201", "900202", "900203"})
        with Image.open(self.folder / "own/icons" / icon["900201"]) as image:
            self.assertEqual((image.size, image.getpixel((9, 9))), ((64, 64), (255, 0, 0, 255)))     # of the mod that comes first

    def test_a_picture_nobody_can_read(self):
        (self.folder / "a/data/other").mkdir(parents=True)
        (self.folder / "a/data/other/pitch.png").write_bytes(b"")
        self.mods.hear("G", PITCH)
        self.mods.hear("F", BOILER)
        with mock.patch.object(mods.gamedata, "picture", side_effect=NotImplementedError("Unimplemented DXGI format 78")):
            self.settle(places=[self.folder / "a"])
        self.assertEqual(self.start().merged(GAME)["goods"]["900201"], {"name": "Pech", "icon": None})

    def test_picture_in_use_is_looked_for_again(self):
        self.mods.hear("G", PITCH)
        (self.folder / "a/data/other").mkdir(parents=True)
        Image.new("RGBA", (128, 128), "red").save(self.folder / "a/data/other/pitch.png")
        with mock.patch.object(mods.gamedata, "picture", side_effect=PermissionError):      # a virus scanner or an update
            self.settle(places=[self.folder / "a"])
        self.assertFalse(self.mods.changed)
        again = self.start()
        again.hear("G", PITCH)                                              # the next load
        self.assertTrue(again.changed)
        self.settle(again, [self.folder / "a"])
        self.assertEqual(again.merged(GAME)["goods"]["900201"]["icon"], "mod-900201.png")

    def test_only_kinds_of_pictures_the_game_uses(self):
        file = self.folder / "pitch.png"
        file.write_bytes(b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 9 9\n%%EndComments\nshowpage\n%%EOF\n")   # Pillow would start Ghostscript
        with self.assertRaises(UnidentifiedImageError):
            mods.gamedata.picture(file)

    def test_picture_is_looked_for_again_once_the_game_is_known(self):
        self.mods.hear("G", PITCH)
        self.mods.settle([], None)
        self.assertFalse(self.mods.changed)
        self.mods.hear("G", PITCH)
        self.assertTrue(self.mods.changed)
        self.settle()
        self.mods.hear("G", PITCH)
        self.assertFalse(self.mods.changed)

    def test_file_in_use(self):
        self.mods.hear("G", PITCH)
        with mock.patch.object(mods.os, "replace", side_effect=PermissionError):
            self.settle()
        self.assertGreater(self.mods.changed, mods.time.monotonic() + 30)    # tried again later
        self.assertEqual(self.mods.merged(GAME)["goods"]["900201"]["name"], "Pech")
        self.settle()
        self.assertFalse(self.mods.changed)
        self.assertIn("900201", self.start().merged(GAME)["goods"])

    def test_other_mods_than_last_time(self):
        self.mods.loaded(["pharos@2.0"])
        self.assertFalse(self.mods.changed)
        self.mods.hear("G", PITCH)
        self.mods.hear("F", ["3174", "30000", "2137:1", "2119:1", "1", "Bäckerei"])
        self.settle()
        known = self.start()
        known.loaded(["pharos@2.0"])
        self.assertFalse(known.changed)
        self.assertEqual(known.merged(GAME)["buildings"]["3174"]["cycle_ms"], 30000)
        known.loaded([])                                                    # all mods are gone, so nothing is told any more
        self.assertTrue(known.changed)
        self.settle(known)
        for after in known, self.start():
            self.assertEqual(after.merged(GAME), GAME)

    def test_folders_of_the_last_start(self):
        log = self.folder / "mod-loader.log"
        self.assertEqual(mods.folders(log, None), [])
        line = '[2026-12-26 23:21:31.8{}] [info] {}\n'.format
        log.write_text(line(1, "Search mods...") + line(2, 'Load "[Old] Gone" gone@1 (from "C:/gone")') + line(3, "Search mods...")
                       + line(4, 'Load "[A] B" a@1.0.0 (from "C:/mods/[a] (b)")') + line(5, 'Load "X" x@1.0.1 (from "<game dir>/mods/.ubi/x")'), "utf-8")
        self.assertEqual(mods.folders(log, Path("D:/Anno")), [Path("D:/Anno/mods/.ubi/x"), Path("C:/mods/[a] (b)")])
        self.assertEqual(mods.folders(log, None)[-1:], [Path("C:/mods/[a] (b)")])
        self.assertEqual(mods.versions(log), ["a@1.0.0", "x@1.0.1"])
        self.assertEqual(mods.versions(self.folder / "none"), [])
