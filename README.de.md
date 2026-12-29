# Live Stats Dashboard (Tango)

Die Waren deiner Insel aus Anno 117 auf dem zweiten Monitor: Produktion, Verbrauch, Bilanz, Importe, Lager und Verlauf. *[English](README.md)*

![Das Dashboard: links die Waren einer Insel, rechts Verlauf und Herstellung einer Ware](docs/dashboard-deutsch.png)

- Folgt der Insel, die du im Spiel gerade ansiehst, oder bleibt auf der, die du auswählst.
- Zeigt Waren mit Mangel zuerst.
- Ein Klick auf eine Ware zeigt Verlauf, Herstellungskette und den Engpass darin.
- Deutsch und Englisch. Die Namen der Waren erscheinen in der Sprache, die in Ubisoft Connect für das Spiel eingestellt ist.

![Alle Waren einer Insel auf einen Blick, Mangel zuerst](docs/goods-deutsch.png)

## Installation

Du brauchst Windows 10 oder 11 und zwei Teile:

1. **Die Mod** liefert die Zahlen. Hol dir „Live Stats Dashboard (Tango)“ für Anno 117 von [mod.io](https://mod.io/g/anno-117-pax-romana/m/live-stats-dashboard-tango) und starte das Spiel danach neu.
2. **Das Dashboard** zeigt sie an. Lade **Live-Stats-Dashboard.zip** aus den [Releases](../../releases/latest), entpacke sie (Rechtsklick › *Alle extrahieren*) und starte im entpackten Ordner **Live-Stats-Dashboard.exe**.

Lass die Dateien in diesem Ordner zusammen und leg ihn dorthin, wo er bleiben kann, zum Beispiel in *Dokumente*. Für den Desktop kannst du eine Verknüpfung zur EXE anlegen.

Mehr musst du nicht installieren. Beim ersten Start warnt Windows vielleicht, weil das Programm nicht signiert ist: *Weitere Informationen* › *Trotzdem ausführen*. Ist in Windows 11 die „Smart App Control“ an, sperrt sie das Programm ohne diese Auswahl.

Der erste Start dauert ein paar Sekunden länger, weil das Dashboard Namen, Icons und Schrift aus deinem installierten Spiel liest. Das Fenster öffnet sich auf dem zweiten Monitor, wenn es einen gibt. Ist Chrome, Edge oder ein anderer Chromium-Browser dein Standardbrowser, ist es ein eigenes Fenster, sonst ein Tab im Browser.

Starte es vor dem Spiel oder währenddessen. Es endet, wenn du sein Fenster schließt oder das Spiel beendest, und ohne Spiel nach 30 Minuten. Nach einer Pause füllt es die Kurven aus deinen Spielständen, die etwa zwei Stunden zurückreichen.

## Gut zu wissen

- Produktion, Verbrauch und Lager sind live. **Importe und Verkauf kommen aus den Autosaves** und sind deshalb nur so aktuell wie dein letzter Autosave. Importe zählen deine Handelsrouten in t pro Minute. Verkauf ist, was in den letzten 30 Minuten an andere ging, als Menge in t; er zählt nicht in die Bilanz und löst keinen Mangel aus. Im Lagerverlauf markiert eine Raute jeden Kauf und Verkauf; beim Darüberfahren steht, mit wem, wie viel und für wie viel Geld.
- Alle Raten sind Tonnen pro Minute. „4,0/5,6“ heißt: jetzt 4,0, bei voller Leistung aller Betriebe 5,6. Pausierte Betriebe und Betriebe ohne Arbeiter zählen bei der zweiten Zahl mit.
- Waren, Betriebe und Wohnhäuser anderer Mods sind dabei, mit Namen und Bildern. Dafür braucht es die Mod zum Dashboard ab Version 1.2.0. Starte das Spiel neu, wenn du andere Mods ein- oder ausgeschaltet hast.
- Boni, die den Verbrauch der Wohnhäuser ändern, und Zusatzwaren aus Boni sind nicht enthalten.
- Ohne die Mod kennt das Dashboard nur die Zahlen aus deinen Autosaves.
- **Mehrspieler:** Anno 117 verlangt, dass alle Spieler dieselben Mods in derselben Version nutzen. Das Programm braucht nur, wer das Dashboard sehen will. Im Mehrspieler ist es noch nicht getestet.
- Mit GeForce NOW geht es nicht, weil das Spiel dann auf einem anderen Rechner läuft.

## Datenschutz

Das Dashboard liest nur: die Logs des Spiels und seines Mod-Laders, deine Spielstände, die installierten Spieldateien, die Liste und die Bilder deiner installierten Mods und den Inselnamen oben im Spielfenster. Um das Spiel zu finden, sieht es die laufenden Programme und offenen Fenster durch. Es ändert davon nichts. Seine Seite lässt sich nur auf diesem PC öffnen, von jedem, der dort bei Windows angemeldet ist. Bei jedem Start fragt es GitHub nach der Versionsnummer des neuesten Releases, dabei sieht GitHub wie bei jeder Webseite deine IP-Adresse. Über dich oder dein Spiel wird nichts gesendet, und heruntergeladen wird erst, wenn du auf *Aktualisieren* klickst. Das Fenster ist dein eigener Browser mit einem getrennten Profil, und der Browser kann wie sonst auch seinen Hersteller kontaktieren.

Verlauf, Log, die Liste deiner Mods, Namen, Icons und Schrift aus dem Spiel, das Browserprofil und ein Schlüssel, an dem das Dashboard sich selbst erkennt, liegen in `%LOCALAPPDATA%\Live Stats Dashboard`.

Zum **Aktualisieren** klickst du auf *Aktualisieren*, sobald das Dashboard eine neue Version meldet. Es lädt die neue ZIP von GitHub, vergleicht ihre SHA-256 mit der Angabe von GitHub, ersetzt die Dateien im Ordner und startet neu. Klappt das nicht, kommt die alte Version zurück. Du kannst das Dashboard auch schließen und die neue ZIP von Hand entpacken. Der Verlauf bleibt erhalten. **Version 1.2.0 und ältere können diesen Schritt nicht selbst:** Lade die ZIP einmal von Hand und lösch die alte EXE. Die Mod aktualisierst du über mod.io, und das Dashboard sagt dir, wenn deine zu alt ist. Zum **Entfernen** schließt du das Dashboard, löschst seinen Ordner und `%LOCALAPPDATA%\Live Stats Dashboard` und nimmst die Mod heraus.

## Wenn etwas nicht klappt

- *Nichts ist live:* Ist die Mod aktiv, und wurde das Spiel nach der Installation neu gestartet? Rechts auf Höhe des Inselnamens steht, woher die Zahlen kommen.
- *Dein Virenscanner meldet sich:* Bis Version 1.2.0 war das Programm eine einzelne EXE, die sich selbst entpackt hat, und manche Scanner hielten das für Schadsoftware. Nimm die ZIP der neuesten Version. Wie du prüfst, ob sie das Original ist, steht unter [Sicherheit](SECURITY.md#sicherheit).
- *Es startet nicht:* Hast du die ganze ZIP entpackt? Sonst steht der Grund in `%LOCALAPPDATA%\Live Stats Dashboard\dashboard.log`. Darin stehen auch Namen von Ordnern und Spielständen, schau die Datei also durch, bevor du sie irgendwo hochlädst.

## Siehe auch

[QOL Stats](https://github.com/Tangos-Mods/QOL-Stats) zeigt Produktion, Verbrauch und Bilanz direkt im Spiel, wenn du mit der Maus über eine Ware fährst.

## Lizenz

[GPL-3.0](LICENSE), Copyright (c) 2026 Pankraz01 (Tango_CGN). Du darfst das Projekt nutzen, ändern und weitergeben. Wer es weitergibt, ob geändert oder nicht, muss das unter derselben Lizenz tun und den Quellcode zugänglich machen.

Die ZIP enthält außerdem [Python](https://www.python.org) und [Pillow](https://python-pillow.org). Beide sind unverändert, nur ungenutzte Teile fehlen und die Bibliothek ist in Bytecode übersetzt. Ihre Lizenzen liegen im Ordner `Live-Stats-Dashboard-files\runtime`.

Das ist ein Fanprojekt, nicht von Ubisoft hergestellt, unterstützt oder empfohlen. Anno und die Bilder daraus, auch in den Screenshots, gehören Ubisoft und fallen nicht unter diese Lizenz. Weder dieses Projekt noch der Download enthält Spieldateien.
