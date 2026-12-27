# Live Stats Dashboard (Tango)

The goods of your Anno 117 island on your second monitor: production, consumption, balance, imports, storage and history. *[Deutsche Anleitung](README.de.md)*

![The dashboard: goods of an island on the left, history and production chain of one good on the right](docs/dashboard-english.png)

- Follows the island you are looking at in the game, or stays on the one you pick.
- Lists shortages first.
- Click a good for its history, its production chain and the bottleneck in it.
- English and German. The names of the goods come in the language set for the game in Ubisoft Connect.

![All goods of an island at a glance, shortages first](docs/goods-english.png)

## Installation

You need Windows 10 or 11 and two parts:

1. **The mod** sends the figures. Get “Live Stats Dashboard (Tango)” for Anno 117 from [mod.io](https://mod.io/g/anno-117-pax-romana/m/live-stats-dashboard-tango), then restart the game.
2. **The dashboard** shows them. Download **Live-Stats-Dashboard.exe** from the [releases](../../releases/latest) and start it. It is a single file, there is nothing to extract.

Nothing else has to be installed. Windows may warn you at the first start because the program is not signed: *More info* › *Run anyway*. If Smart App Control is switched on in Windows 11, it blocks the program without that choice.

The first start takes about ten seconds because the program unpacks itself and the dashboard reads the names, icons and font from your installed game. The window opens on your second monitor if there is one. With Chrome, Edge or another Chromium browser as the default it is a window of its own, otherwise a tab in your browser.

Start it before the game or while you play. It ends when you close its window or quit the game, and after 30 minutes without the game. After a break it fills the curves from your savegames, which reach back about two hours.

## Good to know

- Production, consumption and storage are live. **Imports and sales come from the autosaves**, so they are only as recent as your last autosave. Imports count your own trade routes in t per minute. Sales are what went to others in the last 30 minutes, as tons; they are not part of the balance and never cause a shortage. In the storage curve a diamond marks every purchase and sale; hover it to see with whom, how much and for how much money.
- Rates are in tonnes per minute. “4.0/5.6” means 4.0 now, 5.6 with every building at full output. Paused buildings and buildings without workers count towards the second number.
- Goods, workshops and residences of other mods are included, with their names and pictures. This needs version 1.2.0 or newer of the mod of the dashboard. Restart the game after switching other mods on or off.
- Boosts that change what residences consume, and extra goods from boosts, are not included.
- Without the mod, the dashboard only has the figures from your autosaves.
- **Multiplayer:** Anno 117 requires all players to use the same mods in the same version. Only those who want to see the dashboard need the program. Not yet tested in multiplayer.
- It does not work with GeForce NOW, because the game then runs on another computer.

## Privacy

The dashboard only reads: the logs of the game and of its mod loader, your savegames, the installed game files, the list and the pictures of your installed mods and the island name shown at the top of the game window. It changes none of them, and its page can only be opened on your own PC. At every start it asks GitHub for the version number of the latest release; as with every web page, GitHub sees your IP address. Nothing about you or your game is sent, and nothing is downloaded until you click *Update*. The window is your own browser with a separate profile, and the browser may contact its maker as usual.

History, log, the list of your mods, browser profile and the unpacked program are in `%LOCALAPPDATA%\Live Stats Dashboard`.

To **update**, click *Update* when the dashboard says that a new version is available (from version 1.2.0 on). It downloads the new EXE from GitHub, compares its SHA-256 with the one GitHub states, puts it in the place of the old one and starts it. You can also replace the EXE by hand; the new one takes the place of a dashboard that is still running. Your history stays. The mod is updated on mod.io, and the dashboard tells you if yours is too old. To **uninstall**, close the dashboard, delete the EXE and `%LOCALAPPDATA%\Live Stats Dashboard`, and remove the mod.

## Problems

- *Nothing is live:* is the mod active, and was the game restarted after installing it? On the right, level with the island's name, it says where the figures come from.
- *It does not start:* the reason is in `%LOCALAPPDATA%\Live Stats Dashboard\dashboard.log`. The file contains names of folders and savegames, look through it before you post it.

## Build it yourself

With Python 3.12 (64 bit, from python.org) and Pillow on Windows:

```
python dashboard/dashboard.pyw            # run it
python tools/build.py 1.2.0               # build the EXE into dist/
cd dashboard && python -m unittest discover -s tests
```

The first part of the Lua file in `mod` is `src/calc.lua` from [QOL Stats](https://github.com/Tangos-Mods/QOL-Stats), and its `src/build.py <assets.xml> --live <this repository>` writes it there, together with the mod's `assets.xml`. The rest is written by hand.

Tests that need the game or recorded savegames are skipped if those are missing. An EXE you build yourself offers the releases of this repository as updates.

## See also

[QOL Stats](https://github.com/Tangos-Mods/QOL-Stats) shows production, consumption and balance inside the game when you hover a good.

## Licence

[GPL-3.0](LICENSE), copyright (c) 2026 Pankraz01 (Tango_CGN). You may use, change and share it. Whoever shares it, changed or not, has to do so under the same licence and make the source code available.

The EXE also contains [Python](https://www.python.org) and [Pillow](https://python-pillow.org). Both are unchanged, except that unused parts are left out and the library is compiled to byte code. Their licences are unpacked with them into `%LOCALAPPDATA%\Live Stats Dashboard\program`.

This is a fan project, not made, supported or endorsed by Ubisoft. Anno and its pictures, including those in the screenshots, belong to Ubisoft and are not covered by this licence. Neither this repository nor the download contains game files.
