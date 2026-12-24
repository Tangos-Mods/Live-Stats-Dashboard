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

    def test_running_program_comes_first(self):
        store, steam = self.game("store"), self.game("steam", "Anno117_plus.exe")
        with mock.patch.object(places, "_installs", lambda: iter([(self.root / "other game", "fr-FR"), (store, "en-US")])):
            self.assertEqual(places.game_folder(), store)
            self.assertEqual(places.game_folder(str(steam / "Bin/Win64/Anno117_plus.exe")), steam)
            self.assertEqual(places.game_language(), "english")             # not that of the other game
        with mock.patch.object(places, "_installs", lambda: iter(())):
            self.assertIsNone(places.game_folder())
            self.assertIn(places.game_language(), places.LANGUAGES.values())

    def test_languages(self):
        for name, language in {"de-DE": "german", "de-AT": "german", "en-GB": "english", "pt-BR": "brazilian", "zh-TW": "traditional_chinese",
                               "zh-Hant-HK": "traditional_chinese", "zh-CN": "simplified_chinese", "ja_JP": "japanese", "cs-CZ": "english"}.items():
            self.assertEqual(places.game_language(name), language, name)


if __name__ == "__main__":
    unittest.main()
