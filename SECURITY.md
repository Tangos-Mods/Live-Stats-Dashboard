# Security

*[Deutsch weiter unten](#sicherheit)*

## Is the download safe?

Nobody certifies a program as safe, not even GitHub. But you can check that your file is the original, where it comes from and what is in it:

- **It is the original.** Only the files on the [releases page](https://github.com/Tangos-Mods/Live-Stats-Dashboard/releases) are. Every release states the SHA-256 of the download. GitHub also signs each release, and its files cannot be exchanged afterwards. The [GitHub CLI](https://cli.github.com) checks your file against that signature:

  ```
  gh release verify-asset v1.2.1 Live-Stats-Dashboard.zip -R Tangos-Mods/Live-Stats-Dashboard
  ```

- **It is built from this source.** Releases after 1.2.1 are built [by GitHub](https://github.com/Tangos-Mods/Live-Stats-Dashboard/actions/workflows/build.yml), not on our PC, and GitHub signs which version of the source a file was built from:

  ```
  gh attestation verify Live-Stats-Dashboard.zip -R Tangos-Mods/Live-Stats-Dashboard
  ```

  Version 1.2.1 was still built on our PC. This check does not work for it.

- **You can look inside.** The ZIP holds all files openly, and the program itself is readable text in `Live-Stats-Dashboard-files\app`.

## What the program does and does not do

- It needs no administrator rights and no installation, and does not start with Windows.
- It only reads from your game and savegames and changes neither.
- It sends nothing about you or your game. At every start it asks GitHub for the version number of the latest release, and it downloads an update only after you click *Update*.
- Its page can only be opened on your own PC.

The details are under [Privacy](https://github.com/Tangos-Mods/Live-Stats-Dashboard#privacy).

## Your virus scanner complains

Up to version 1.2.0 the program was a single EXE that unpacked itself, and Microsoft Defender and others took that for malware ([#2](https://github.com/Tangos-Mods/Live-Stats-Dashboard/issues/2)). Since 1.2.1 it is a plain ZIP, in which Defender found nothing on our PC when it was released. The program is not signed yet, so a scanner may still be wrong about it.

Do not add an exception and do not switch your scanner off. Check your file as above and [open an issue](https://github.com/Tangos-Mods/Live-Stats-Dashboard/issues/new) with the version, the name of the scanner and what it reports.

## Report a vulnerability

Please do not open a public issue for it. Use [Report a vulnerability](https://github.com/Tangos-Mods/Live-Stats-Dashboard/security/advisories/new); only we can read that. Fixes come in a new version, older ones get none.

---

# Sicherheit

## Ist der Download sicher?

Niemand bescheinigt einem Programm, dass es sicher ist, auch GitHub nicht. Du kannst aber prüfen, ob deine Datei das Original ist, woher sie kommt und was darin steckt:

- **Sie ist das Original.** Das sind nur die Dateien auf der [Release-Seite](https://github.com/Tangos-Mods/Live-Stats-Dashboard/releases). In jedem Release steht die SHA-256-Prüfsumme des Downloads. Außerdem signiert GitHub jedes Release, und die Dateien darin lassen sich danach nicht mehr austauschen. Mit der [GitHub CLI](https://cli.github.com) prüfst du deine Datei gegen diese Signatur:

  ```
  gh release verify-asset v1.2.1 Live-Stats-Dashboard.zip -R Tangos-Mods/Live-Stats-Dashboard
  ```

- **Sie ist aus diesem Quellcode gebaut.** Releases nach 1.2.1 baut [GitHub](https://github.com/Tangos-Mods/Live-Stats-Dashboard/actions/workflows/build.yml) und nicht unser PC, und GitHub signiert, aus welchem Stand des Quellcodes eine Datei gebaut ist:

  ```
  gh attestation verify Live-Stats-Dashboard.zip -R Tangos-Mods/Live-Stats-Dashboard
  ```

  Version 1.2.1 ist noch auf unserem PC gebaut. Für sie geht diese Prüfung nicht.

- **Du kannst hineinsehen.** In der ZIP liegen alle Dateien offen, und das Programm selbst ist lesbarer Text in `Live-Stats-Dashboard-files\app`.

## Was das Programm tut und was nicht

- Es braucht keine Administratorrechte und keine Installation und startet nicht mit Windows.
- Es liest dein Spiel und deine Spielstände nur und ändert beide nicht.
- Es sendet nichts über dich oder dein Spiel. Bei jedem Start fragt es GitHub nach der Versionsnummer des neuesten Releases, und ein Update lädt es erst, wenn du auf *Aktualisieren* klickst.
- Seine Seite lässt sich nur auf deinem eigenen PC öffnen.

Die Einzelheiten stehen unter [Datenschutz](https://github.com/Tangos-Mods/Live-Stats-Dashboard/blob/main/README.de.md#datenschutz).

## Dein Virenscanner schlägt an

Bis Version 1.2.0 war das Programm eine einzelne EXE, die sich selbst entpackt hat. Microsoft Defender und andere hielten das für Schadsoftware ([#2](https://github.com/Tangos-Mods/Live-Stats-Dashboard/issues/2)). Seit 1.2.1 ist es eine einfache ZIP, in der Defender auf unserem PC beim Release nichts gefunden hat. Signiert ist das Programm noch nicht, ein Scanner kann sich also weiterhin irren.

Lege keine Ausnahme an und schalte den Scanner nicht ab. Prüfe deine Datei wie oben und [öffne ein Issue](https://github.com/Tangos-Mods/Live-Stats-Dashboard/issues/new) mit der Version, dem Namen des Scanners und seiner Meldung.

## Sicherheitslücke melden

Öffne dafür bitte kein öffentliches Issue. Nimm [Report a vulnerability](https://github.com/Tangos-Mods/Live-Stats-Dashboard/security/advisories/new), das können nur wir lesen. Behoben wird eine Lücke in einer neuen Version, ältere bekommen keine Korrekturen.
