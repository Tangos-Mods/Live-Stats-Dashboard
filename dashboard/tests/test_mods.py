"""Goods and workshops of other mods: what is kept of the live mod's descriptions, and where their pictures come from."""
import json, tempfile, time, unittest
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
        for text in "{", "{}", "[]", '{"goods":{}}', '{"goods":[],"buildings":{}}':
            with self.subTest(text=text):
                (self.folder / "own/mods.json").write_text(text, "utf-8")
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

    def test_old_missing_icons_are_retried_with_relative_mod_folders(self):
        game, log = self.folder / "game", self.folder / "mod-loader.log"
        image = game / "mods/a/data/other/pitch.png"
        image.parent.mkdir(parents=True)
        Image.new("RGBA", (128, 128), "red").save(image)
        log.write_text('] Search mods...\n] Load "A" a@1 (from "mods/a")\n', "utf-8")
        old = {"mods": ["a@1"], "goods": {
            "900201": {"name": "Pech", "path": PITCH[1], "icon": None},
            "900202": {"name": "Teer", "path": "data/other/missing.png", "icon": None},
            "900203": {"name": "Öl", "path": "data/other/oil.png", "icon": "mod-900203.png"},
        }, "buildings": {}}
        (self.folder / "own/mods.json").write_text(json.dumps(old), "utf-8")
        (self.folder / "own/icons/mod-900203.png").write_bytes(b"existing")

        known = self.start()
        self.assertFalse(known.changed)                                    # the game may still be loading its mods: the log tells only some of them
        known.loaded(["a@1"])
        known.hear("G", PITCH)
        self.assertTrue(known.changed)
        known.settle([], None)                                             # the game is not known yet
        self.assertFalse(known.changed)                                    # looked for again at the next load, not every minute
        known = self.start()
        known.loaded(["a@1"])
        known.hear("G", PITCH)
        self.settle(known, mods.folders(log, game))
        self.assertEqual(known.merged(GAME)["goods"]["900201"]["icon"], "mod-900201.png")
        self.assertIsNone(known.merged(GAME)["goods"]["900202"]["icon"])
        self.assertEqual((self.folder / "own/icons/mod-900203.png").read_bytes(), b"existing")
        known = self.start()
        known.hear("G", ["900202", "data/other/missing.png", "Teer"])
        self.assertFalse(known.changed)                                    # only once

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

    def test_amounts_no_recipe_has(self):
        for amount in "nan", "inf", "1e999", "9" * 400, "-1":
            self.mods.hear("F", ["900301", "45000", "900201:" + amount, "", "0", "x"])
        for fields in ["900301", "9" * 400, "900201:1", "", "0", "x"], ["900301", "45000", f"{2 ** 63}:1", "", "0", "x"], ["-5", "45000", "", "", "0", "x"], [str(2 ** 63), "45000", "", "", "0", "x"]:
            self.mods.hear("F", fields)
        self.assertFalse(self.mods.changed)

    def test_file_with_numbers_no_recipe_has(self):
        """As version 1.2.0 may have saved it. Everything is told anew then."""
        (self.folder / "own/mods.json").write_text('{"mods":[],"goods":{},"buildings":{"1":{"name":"x","out":{"2137":Infinity}}}}', "utf-8")
        self.assertEqual(self.start().merged(GAME), GAME)

    def test_endless_descriptions(self):
        for i in range(2500):
            self.mods.hear("G", [str(900000 + i), "", "x"])
        self.assertEqual(len(self.mods.data["goods"]), 2000)
        self.mods.hear("G", ["900000", "", "y"])                            # those that are known can still change
        self.assertEqual(self.mods.data["goods"]["900000"]["name"], "y")

    def test_pictures_that_are_no_longer_needed(self):
        icons, colours = self.folder / "own/icons", self.folder / "a/data/other"
        colours.mkdir(parents=True)
        Image.new("RGBA", (128, 128), "red").save(colours / "pitch.png")
        for name in "mod-900999.png", "2137.png":
            (icons / name).write_bytes(b"x")
        self.mods.hear("G", PITCH)
        self.settle(places=[self.folder / "a"])
        self.assertEqual({p.name for p in icons.iterdir()}, {"2137.png", "mod-900201.png"})
        self.mods.loaded([])
        self.settle()
        self.assertEqual({p.name for p in icons.iterdir()}, {"2137.png"})

    def test_folders_only_on_this_pc(self):
        """A text of a mod may stand in the log as well. A folder on another computer would send it the user's sign-in."""
        log = self.folder / "mod-loader.log"
        start, load = "[2026-12-26 23:21:31.811] [info] Search mods...\n", '[2026-12-26 23:21:31.812] [info] Load "{}" {} (from "{}")\n'
        for name, version, folder in (("A", "a@1", "//203.0.113.5/share"), ("A", "a@1", r"\\203.0.113.5\share"), ("A", "a@1", r"\\?\C:\x"), ("A", "a@1", "mods/../../x"), ("A", "a@1", "C:/mods/../../x"),
                                      ('x\n] Load "a" b@1 (from "//203.0.113.5/s")\n', "a@1", "C:/mods/a"), ('x\r] Load "a" b@1 (from "//203.0.113.5/s")\r', "a@1", "C:/mods/a"),
                                      ("A", '1 (from "//203.0.113.5/s")', "C:/mods/a")):
            with self.subTest(name=name, version=version, folder=folder):
                log.write_text(start + load.format("Good", "good@1.0", "C:/mods/good") + load.format(name, version, folder), "utf-8")
                self.assertEqual([f for f in mods.folders(log, Path("D:/Anno")) if f not in (Path("C:/mods/good"), Path("C:/mods/a"))], [])
                self.assertIn(Path("C:/mods/good"), mods.folders(log, Path("D:/Anno")))

    def test_relative_mod_folders_require_the_game_and_stay_inside_it(self):
        log = self.folder / "mod-loader.log"
        line = '] Load "X" x@1 (from "{}")\n'.format
        log.write_text("] Search mods...\n" + "".join(map(line, ["mods/a", r"mods\b", "mods/../outside", "other/x"])), "utf-8")
        game = Path("D:/Anno")
        self.assertEqual(mods.folders(log, game), [game / "mods/b", game / "mods/a"])
        self.assertEqual(mods.folders(log, None), [])

    def test_folders_where_the_game_is_anyway(self):
        """Documents may be on a server in the user's own network, and so may the game."""
        log = self.folder / "mod-loader.log"
        line = '[2026-12-26 23:21:31.8{}] [info] {}\n'.format
        inside = ["//nas/home/Documents/Anno 117 - Pax Romana/mods/a", r"\\nas\games\Anno\mods\b"]
        outside = ["//nas/home/other/c", "//nas/home/Documents/Anno 117 - Pax Romana/../../x"]
        log.write_text(line(1, "Search mods...") + "".join(line(2, f'Load "X" x@1 (from "{f}")') for f in inside + outside), "utf-8")
        with mock.patch.object(mods.places, "GAME_FILES", Path("//nas/home/Documents/Anno 117 - Pax Romana")):
            self.assertEqual(mods.folders(log, Path("//nas/games/Anno")), [Path(f) for f in reversed(inside)])
            self.assertEqual(mods.folders(log, None), [Path(inside[0])])

    def test_log_that_was_made_to_be_slow(self):
        log = self.folder / "mod-loader.log"
        log.write_text("] Search mods...\n" + "".join('] Load "' + '" x (from "' * n + "\n" for n in [150] * 200 + [20_000]), "utf-8")
        start = time.perf_counter()
        self.assertEqual(mods.folders(log, None), [])
        self.assertLess(time.perf_counter() - start, 0.5)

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
