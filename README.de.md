<p align="center">
  <img src=".sunerhegy/banner.svg" alt="Clash of Clans Bot" width="100%" />
</p>

<p align="center"><samp>Windows 10/11 · Python 3.12 · MuMu Player 12 · nur CPU · MIT · 100% vibe coded</samp></p>
<p align="center"><samp><a href="README.md">English</a> · <b>Deutsch</b></samp></p>

Ein Bot für Clash of Clans auf dem MuMu Player. Er hält die Bauarbeiter beschäftigt, startet Forschung im Labor und farmt Beute mit der Armee, die im Spiel gespeichert ist. Beim ersten Start installiert er das Spiel selbst und fragt dich nur nach dem, was ein Bot nicht tun darf, etwa der Google-Anmeldung. Gesteuert wird er über das [Bot Control Center](https://github.com/Sunerhegy/bot-control-center); fehlt das Dashboard, richtet der Installer es zuerst ein.

> [!NOTE]
> This project is not affiliated with, endorsed or sponsored by Supercell. Clash of Clans is a trademark of Supercell. Ein Spiel zu automatisieren kann gegen die Nutzungsbedingungen verstoßen und zu Kontosperren führen. Nutzung auf eigenes Risiko.

## Was er macht

- **Sammeln.** Tippt alle 30 Minuten volle Goldminen, Elixierpumpen und Bohrer an.
- **Upgrades.** Öffnet das Bauen-Menü, überspringt rote (zu teure) Kosten und startet das nächste bezahlbare Upgrade. Du kannst eine Gruppe vorziehen (Lager, Verteidigung, Ressourcen, Armee, Helden) und je Ressource eine Reserve festlegen.
- **Labor.** Startet die erste bezahlbare Forschung, wenn das Labor frei ist.
- **Farmen.** Wählt auf Wunsch zuerst eine gespeicherte Armee-Vorlage. Sucht Gegner, bis die Beute dein Ziel erreicht, setzt an den oberen Kanten der Karte ab, löst Heldenfähigkeiten und Zauber aus und beendet den Kampf, sobald keine Beute mehr kommt.
- **Mauern.** Steckt überschüssiges Gold oder Elixier in Mauern, solange dein Mindestvorrat bleibt. Standardmäßig aus.
- **Nachtdorf.** Sucht die Meisterhütte und die rote Absetzgrenze, greift von der nächsten Seite an, leert die Elixierkarre und kann Nachtdorf-Elixier in Mauern stecken. Hört auf, wenn Gold- und Elixierlager voll sind. Standardmäßig aus.
- **Steuerung im Dashboard.** Start und Stopp, Livebild, Log, Ablaufgrafik und jede Einstellung je Dorf. Änderungen gelten ohne Neustart.
- **Gibt nichts aus.** Keine Edelsteine, kein Shop, keine magischen Gegenstände, kein Gold Pass. Das Rathaus wird nie verbessert, außer du schaltest „Rathaus erlauben“ ein, und auch dann erst, wenn sonst nichts mehr übrig ist.

## So funktioniert es

Der Bot holt das Bild direkt aus dem MuMu-Renderer (etwa 60 ms, sonst `adb screencap`), liest den Bildschirm mit RapidOCR auf der CPU und tippt über ADB. Bildschirme erkennt er an ihrem Text, kleine Verschiebungen im Layout stören deshalb nicht. Ein paar kleine Vorlagen finden das Boot und die Elixierkarre.

### Was der Bot sieht

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".sunerhegy/sees-de.svg" />
    <img src=".sunerhegy/sees-de-light.svg" alt="Ein stilisiertes Dorf mit nummerierten Punkten: Ressourcen, Bauarbeiter, Zeilen im Bauen-Menü, Beute, Kartenleiste, Dorftyp" width="100%" />
  </picture>
</p>

<details><summary>Als Tabelle</summary>

| Element | Erkennung | Ort |
|:--|:--|:--|
| Ressourcen | OCR-Zahlen, fest nach Zeile zugeordnet (Gold, Elixier, Dunkles Elixier) | oben rechts |
| Bauarbeiter | OCR-Bruch wie `3/5` über dem Bauen-Knopf | unten rechts |
| Zeilen im Bauen-Menü | OCR-Namen und -Kosten; rote Pixel im Kostenfeld = zu teuer | rechte Leiste |
| Beute des Gegners | OCR-Zahlen während der Suche | oben links |
| Kartenleiste | `xN` für Truppen und Zauber, Levelzahl für Helden | unterer Rand |
| Dorftyp | grüner Edelstein-Balken (Nachtdorf) statt Dunklem Elixier; Boot und Karre per Vorlage | oben rechts, Karte |
| Volle Sammler | beige Blase mit Gold-, Elixier- oder Dunkel-Tropfen, per Farbe | Karte |
| Spielsprache | deutsche Wörter wie Kampf oder Bauen gegen englische | ganzer Bildschirm |

</details>

### Ein Angriff Schritt für Schritt

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".sunerhegy/turn-attack-de.svg" />
    <img src=".sunerhegy/turn-attack-de-light.svg" alt="Ein Angriff in sieben Schritten: Lager, Armee, Suche, Kamera, Absetzen, Fähigkeiten und Zauber, Ende" width="100%" />
  </picture>
</p>

<details><summary>Als Text</summary>

1. Prüfen, dass nicht alle Lager voll sind.
2. Kampfmenü öffnen, die eingestellte Vorlage wählen (falls gesetzt) und das Armeelager lesen (`320/320`); ist es nicht voll, warten.
3. Suche: Beute des Gegners lesen und weiterklicken, bis sie das Ziel erreicht (oder die Höchstzahl an Suchen).
4. Die Karte ganz nach unten ziehen, damit die obere Spitze der Basis immer an derselben Stelle liegt.
5. Truppenkarten an der oberen linken und rechten Kante absetzen, Helden in der Mitte.
6. Heldenfähigkeiten und Zauber nach der eingestellten Zeit auslösen.
7. Den Kampf beenden, wenn sich die Beute nicht mehr ändert (oder die Zeit um ist), dann nach Hause.

</details>

### Eine Upgrade-Runde Schritt für Schritt

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".sunerhegy/turn-upgrade-de.svg" />
    <img src=".sunerhegy/turn-upgrade-de-light.svg" alt="Eine Upgrade-Runde in sieben Schritten: Bauarbeiter, Bauen-Menü, filtern, Vorrang, Dialog, bestätigen, prüfen" width="100%" />
  </picture>
</p>

<details><summary>Als Text</summary>

1. Freie Bauarbeiter lesen; sind nur noch die reservierten frei, aufhören.
2. Bauen-Menü öffnen und jede Zeile lesen: Name, Kosten, Ressource.
3. Rote Kosten, Edelstein-Kosten, ausgeschlossene Namen und Zeilen, die eine Reserve angreifen, überspringen.
4. Weiterscrollen, bis eine Zeile der Vorrang-Gruppe auftaucht, sonst die erste bezahlbare nehmen.
5. Zeile antippen; der Bestätigungsdialog geht auf.
6. Nur den grünen Knopf drücken, dessen Kosten zur Zeile passen. Blaue Magie-Knöpfe und Kaufwörter werden nie bestätigt.
7. Danach den Dialog prüfen; ein Edelstein- oder Kauffenster wird sofort geschlossen.

</details>

## Einrichtung

Nötig sind Windows 10/11 und der [MuMu Player 12](https://www.mumuplayer.com/). Den Rest richtet der Bot ein.

1. Dieses Repository als ZIP herunterladen und entpacken.
2. `Install.bat` starten. Der Installer prüft Python und das Dashboard, findet MuMu, installiert die Pakete und meldet den Bot an.
3. Dem Dorf einen Namen geben und seine MuMu-Instanz wählen. Instanzen, auf denen das Spiel schon ist, sind markiert. Mit `n` gibt es eine neue Instanz. Weitere Dörfer lassen sich direkt mit anlegen.
4. Im Dashboard die Kachel Clash of Clans öffnen, das Dorf wählen und Start drücken.

Beim ersten Start richtet der Bot alles selbst ein:

| Schritt | Was der Bot macht | Was du machst |
|:--|:--|:--|
| MuMu-Instanz | legt eine an (860 × 732, DPI 160, 2 Kerne, 3 GB), wenn du `n` gewählt hast | nichts |
| Sprache | stellt Android auf seiner eigenen Instanz auf Deutsch, damit das Spiel deutsch startet | nichts |
| Spiel | öffnet die Play-Store-Seite und drückt Installieren | einmal mit Google anmelden |
| Erster Start | wartet bei Alters-, Supercell-ID- oder Tutorial-Fenstern | sie im Emulator beantworten |

Jede Frage erscheint im Dashboard im Reiter **Live** des Dorfs, mit einem Bild des Emulators und einem Weiter-Knopf. Nach der Google-Anmeldung merkt der Bot selbst, dass du fertig bist. Läuft das Spiel später auf Englisch, stellt der Bot es zurück oder bittet dich darum.

Ohne Tippen testen:

```powershell
.venv\Scripts\python.exe -B main.py --account village-1 --dry-run
```

Der Testlauf zeigt die Einstellungen, das Gerät, was die Einrichtung tun würde und was er auf dem Bildschirm liest.

`config.local.json` im Bot-Ordner enthält den MuMu-Ordner, die App und die Dörfer. Die Datei bleibt auf deinem PC.

## Einstellungen

Jedes Modul lässt sich im Dashboard einzeln schalten. Die wichtigsten Felder:

| Bereich | Einstellung | Standard |
|:--|:--|:--|
| Allgemein | Spiel auf Deutsch halten | an |
| Sammeln | Ressourcen einsammeln, alle | an, 30 min |
| Upgraden | Upgraden an | an |
| | Vorrang | Reihenfolge der Liste |
| | Reserve Gold / Elixier / Dunkles Elixier | 0 |
| | Labor: Forschung starten | an |
| | Mauern, bezahlen mit, Mindestvorrat | aus, beides, 2.000.000 |
| | Rathaus erlauben | aus |
| Angreifen | Angreifen an | an |
| | Armee-Vorlage | leer = aktuelle Armee |
| | Beute-Ziel | 300.000 Gold oder Elixier |
| | Pause, wenn alle Lager voll sind | an |
| | Höchstens Angriffe pro Stunde / pro Tag | keine Grenze |
| | Truppen absetzen | beide oberen Kanten |
| | Ranglistenkampf | aus |
| Nachtdorf | Nachtdorf spielen | aus |
| | Mauern, Sternenlabor | aus |
| Reise | Mit dem Boot fahren | an |

Der Bot trainiert keine einzelnen Truppen. Er nutzt die im Spiel eingestellte Armee, die sich nach jedem Kampf selbst wieder auffüllt, oder die Vorlage, die du nennst.

## Sicherheit

- Edelstein-, Shop- und Kauffenster werden nur geschlossen, nie bestätigt. Dafür gibt es keinen Schalter.
- Magische Gegenstände (Armee-Schub, Helden-Trank, Hämmer, Bücher) werden nie benutzt.
- Nichts startet von selbst. Stopp beendet den Bot sofort; Spiel und Emulator bleiben offen.
- Meldest du dich auf dem Handy an, wartet der Bot (standardmäßig 30 Minuten) und geht dann wieder rein.
- Alters- oder Anmeldeabfragen bleiben bei dir; der Bot fragt im Dashboard nach und wartet.

## Danksagung

- [RapidOCR](https://github.com/RapidAI/RapidOCR) (Apache-2.0) für die Texterkennung
- [OpenCV](https://opencv.org/) (Apache-2.0) für die Bildverarbeitung

## Lizenz

MIT, siehe [LICENSE](LICENSE).
