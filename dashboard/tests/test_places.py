"""Finding the game, its files and its language, with invented folders and names."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import places


class Places(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def game(self, name, program="Anno117.exe"):
        folder = self.root / name
        (folder / "maindata").mkdir(parents=True)
        (folder / "Bin/Win64").mkdir(parents=True)
        (folder / "Bin/Win64" / program).write_bytes(b"")
        return folder

    def test_documents_exist(self):
        self.assertTrue(places.documents().is_dir())

    def test_installed_game_comes_first(self):
        store, steam = self.game("store"), self.game("steam", "Anno117_plus.exe")
        with mock.patch.object(places, "_installs", lambda: iter([(self.root / "other game", "fr-FR"), (store, "en-US")])):
            self.assertEqual(places.game_folder(), store)
            self.assertEqual(places.game_folder(str(steam / "Bin/Win64/Anno117_plus.exe")), store)      # any program can call itself so
            self.assertEqual(places.game_language(), "english")             # not that of the other game
            demo = self.game("demo")
        with mock.patch.object(places, "_installs", lambda: iter([(demo, "en-US"), (store, "en-US")])):
            self.assertEqual(places.game_folder(), demo)
            self.assertEqual(places.game_folder(str(store / "Bin/Win64/anno117.exe").upper()), store)   # the one that runs
        with mock.patch.object(places, "_installs", lambda: iter(())):
            self.assertEqual(places.game_folder(str(steam / "Bin/Win64/Anno117_plus.exe")), steam)      # another store
            self.assertIsNone(places.game_folder())
            self.assertIn(places.game_language(), places.LANGUAGES.values())

    def test_folders_only_on_this_pc(self):
        """Every user of the PC can add an entry. A folder on another computer would send it the user's sign-in."""
        entries = [r"\\203.0.113.5\share", "//203.0.113.5/share", r"\\?\C:\x", r"\\.\C:\x", "games/anno", "C:/games/anno", ""]
        registry = mock.Mock(KEY_READ=1, KEY_WOW64_32KEY=2, QueryInfoKey=lambda key: (len(entries), 0) if key == "all" else (0, 2), EnumKey=lambda key, i: str(i),
                             EnumValue=lambda key, n: [("InstallDir", entries[int(key)], 1), ("Language", "de-DE", 1)][n])
        registry.OpenKey.side_effect = lambda key, name, **_: mock.MagicMock(__enter__=lambda _: "all" if key is registry.HKEY_LOCAL_MACHINE else name)
        with mock.patch.object(places, "winreg", registry):
            self.assertEqual([str(folder) for folder, _ in places._installs()], [str(Path("C:/games/anno"))])

    def test_languages(self):
        for name, language in {"de-DE": "german", "de-AT": "german", "en-GB": "english", "pt-BR": "brazilian", "zh-TW": "traditional_chinese",
                               "zh-Hant-HK": "traditional_chinese", "zh-CN": "simplified_chinese", "ja_JP": "japanese", "cs-CZ": "english"}.items():
            self.assertEqual(places.game_language(name), language, name)


if __name__ == "__main__":
    unittest.main()
