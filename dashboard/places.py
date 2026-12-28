"""Where things are on this PC: the game's folder in Documents, its installation, and the language it is played in."""
import ctypes
import locale
import os
import re
import winreg
from pathlib import Path

INSTALLS = r"SOFTWARE\Ubisoft\Launcher\Installs"
# languages of the game: Windows' name (or its beginning) -> texts_<name>.xml
LANGUAGES = {"de": "german", "en": "english", "fr": "french", "it": "italian", "es": "spanish", "pl": "polish", "ru": "russian",
             "pt": "brazilian", "ja": "japanese", "ko": "korean", "zh-tw": "traditional_chinese", "zh-hk": "traditional_chinese",
             "zh-hant": "traditional_chinese", "zh": "simplified_chinese"}


def documents():
    """The Documents folder, also if it was moved to another drive or to OneDrive."""
    shell32, ole32, path = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32"), ctypes.c_wchar_p()
    folder = (ctypes.c_ubyte * 16).from_buffer_copy(bytes.fromhex("d09ad3fd8f23af46adb46c85480369c7"))     # FOLDERID_Documents
    failed = shell32.SHGetKnownFolderPath(folder, 0, None, ctypes.byref(path))
    found = None if failed else path.value
    ole32.CoTaskMemFree(path)
    return Path(found) if found else Path.home() / "Documents"


GAME_FILES = documents() / "Anno 117 - Pax Romana"      # savegames, logs, mods
# history, log, browser window; not in Documents, which OneDrive may copy to the internet, and kept when the program is replaced
OWN_FILES = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "Live Stats Dashboard"


def _installs():
    """(folder, language) of everything Ubisoft Connect has installed. Every user of the PC can add an entry, so only folders on
    a drive count: Windows signs in to other computers by itself."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, INSTALLS, access=winreg.KEY_READ | winreg.KEY_WOW64_32KEY) as key:
            for i in range(winreg.QueryInfoKey(key)[0]):
                with winreg.OpenKey(key, winreg.EnumKey(key, i)) as entry:
                    values = {name.lower(): value for name, value, _ in map(lambda n: winreg.EnumValue(entry, n),
                                                                            range(winreg.QueryInfoKey(entry)[1]))}
                if re.match(r"[A-Za-z]:[\\/]", str(values.get("installdir"))):
                    yield Path(values["installdir"]), str(values.get("language") or "")
    except OSError:                                     # no Ubisoft Connect
        return


def is_game(folder):
    return (folder / "maindata").is_dir() and any((folder / "Bin/Win64").glob("Anno117*.exe"))


def game_folder(program=None):
    """Where the game is installed, or None. program: path of the running game. It tells which one is played if there are two, or where
    it is if Ubisoft Connect does not know it. In that case it comes last because any program can call itself so."""
    installed, running = [folder for folder, _ in _installs()], Path(program).parents if program else ()
    return next((f for f in [*(f for f in installed if f in running), *installed, *running] if is_game(f)), None)


def game_language(name=None):
    """The game's language as in texts_<language>.xml. name: Windows' name for it, default: as installed, else as Windows."""
    if name is None:
        name = next((language for folder, language in _installs() if language and is_game(folder)), "")
        name = name or locale.windows_locale.get(ctypes.WinDLL("kernel32").GetUserDefaultUILanguage(), "")
    name = name.lower().replace("_", "-")
    return next((LANGUAGES[k] for k in sorted(LANGUAGES, key=len, reverse=True) if name == k or name.startswith(k + "-")), "english")
