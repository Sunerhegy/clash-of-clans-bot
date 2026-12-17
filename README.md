<p align="center">
  <img src=".sunerhegy/banner.svg" alt="Clash of Clans Bot" width="100%" />
</p>

<p align="center"><samp>Windows 10/11 · Python 3.12 · MuMu Player 12 · CPU only · MIT · 100% vibe coded</samp></p>
<p align="center"><samp><b>English</b> · <a href="README.de.md">Deutsch</a></samp></p>

A bot for Clash of Clans on MuMu Player. It keeps your builders busy, starts lab research and farms loot with the army you saved in the game. On the first start it installs the game by itself and only asks you for what a bot must not do, such as the Google sign-in. You control it from the [Bot Control Center](https://github.com/Sunerhegy/bot-control-center); if the dashboard is missing, the installer sets it up first.

> [!NOTE]
> This project is not affiliated with, endorsed or sponsored by Supercell. Clash of Clans is a trademark of Supercell. Automating a game can break its terms of service and lead to account restrictions. Use it at your own risk.

## What it does

- **Collecting.** Taps full gold mines, elixir collectors and drills every 30 minutes.
- **Upgrades.** Opens the build menu, skips red (unaffordable) costs and starts the next affordable upgrade. You can pick a priority group (storages, defenses, resources, army, heroes) and keep a reserve per resource.
- **Lab.** Starts the first affordable research when the lab is free.
- **Farming.** Optionally picks a saved army template first. Searches for opponents until the loot reaches your goal, deploys along the top edges of the map, fires hero abilities and spells, and ends the battle once no more loot comes in.
- **Walls.** Spends surplus gold or elixir on walls above a minimum stock you set. Off by default.
- **Builder base.** Finds the Builder Hall and the red no-deploy line, attacks from the nearest side, empties the elixir cart and can put builder base elixir into walls. Stops when gold and elixir storages are full. Off by default.
- **Dashboard control.** Start and stop, live image, log, flow graph and every setting per village. Changes apply without a restart.
- **Never spends.** No gems, no shop, no magic items, no Gold Pass. The town hall is never upgraded unless you turn on "Rathaus erlauben", and even then only when nothing else is left.

## How it works

The bot takes a frame straight from the MuMu renderer (about 60 ms, `adb screencap` as fallback), reads the screen with RapidOCR on the CPU and taps through ADB. Screens are recognised by their text, so small layout shifts do not break it. A few small templates find the boat and the elixir cart.

### What it sees

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".sunerhegy/sees.svg" />
    <img src=".sunerhegy/sees-light.svg" alt="A stylised village with numbered markers: resources, builders, build menu rows, opponent loot, card bar, village type" width="100%" />
  </picture>
</p>

<details><summary>As a table</summary>

| Screen element | How it is recognised | Where |
|:--|:--|:--|
| Resources | OCR numbers, assigned by fixed row (gold, elixir, dark elixir) | top right |
| Builders | OCR fraction such as `3/5` above the build button | bottom right |
| Build menu rows | OCR names and costs; red pixels in the cost box mean not affordable | right panel |
| Opponent loot | OCR numbers during the search | top left |
| Card bar | `xN` counts for troops and spells, level numbers for heroes | bottom edge |
| Village type | green gem bar (builder base) instead of dark elixir; boat and cart by template matching | top right, map |
| Full collectors | beige bubble with a gold, elixir or dark drop, found by colour | map |
| Game language | German words such as Kampf or Bauen against English ones | whole screen |

</details>

### One attack, step by step

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".sunerhegy/turn-attack.svg" />
    <img src=".sunerhegy/turn-attack-light.svg" alt="One attack in seven steps: storages, army, search, camera, deploy, abilities and spells, end and home" width="100%" />
  </picture>
</p>

<details><summary>As text</summary>

1. Check that the storages are not all full.
2. Open the battle menu, pick the saved template if one is set, and read the army camp (`320/320`); wait if it is not full.
3. Search: read the opponent's loot and skip until it meets the loot goal (or the skip limit is reached).
4. Drag the map all the way down so the top tip of the base is always in the same place.
5. Deploy troop cards along the top left and top right edges, heroes in the middle.
6. Fire hero abilities and spells after the set delays.
7. End the battle when the loot stops changing (or at the time limit) and go home.

</details>

### One upgrade round, step by step

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".sunerhegy/turn-upgrade.svg" />
    <img src=".sunerhegy/turn-upgrade-light.svg" alt="One upgrade round in seven steps: builders, build menu, filter, priority, open, confirm, check" width="100%" />
  </picture>
</p>

<details><summary>As text</summary>

1. Read free builders; stop if they are at the builder reserve.
2. Open the build menu and read every row: name, cost, resource.
3. Skip red costs, gem costs, skipped names and rows that would touch a reserve.
4. Scroll on until a row of the priority group shows up, or take the first affordable one.
5. Tap the row; the confirm dialog opens.
6. Press only the green button whose cost matches the row. Blue magic buttons and purchase words are never confirmed.
7. Check the dialog afterwards; a gem or purchase screen is closed at once.

</details>

## Setup

Needs Windows 10/11 and [MuMu Player 12](https://www.mumuplayer.com/). The bot sets up the rest.

1. Download this repository as a ZIP and unzip it.
2. Run `Install.bat`. It checks Python and the dashboard, finds MuMu, installs the packages and registers the bot.
3. Name your village and pick its MuMu instance. Instances that already have the game are marked. Type `n` for a new instance. Add more villages if you have them.
4. In the dashboard, open the Clash of Clans tile, pick the village and press Start.

On the first start the bot gets everything ready by itself:

| Step | What the bot does | What you do |
|:--|:--|:--|
| MuMu instance | creates one (860 × 732, DPI 160, 2 cores, 3 GB) if you chose `n` | nothing |
| Language | sets Android on its own instance to German, so the game starts in German | nothing |
| Game | opens the Play Store page and presses Install | sign in with Google once |
| First launch | waits on age, Supercell ID or tutorial screens | answer them in the emulator |

Each question shows up in the dashboard under the village's **Live** tab, with a screenshot of the emulator and a Continue button. After the Google sign-in the bot notices on its own that you are done. If the game later runs in English, the bot switches it back or asks you to.

To test without taps:

```powershell
.venv\Scripts\python.exe -B main.py --account village-1 --dry-run
```

It prints the settings, the device, what the setup would do and what it reads on screen.

`config.local.json` in the bot folder holds the MuMu folder, the app and the villages. It never leaves your PC.

## Settings

Every module can be switched on its own in the dashboard. The most important fields:

| Section | Setting | Default |
|:--|:--|:--|
| General | Keep the game in German | on |
| Collecting | Collect resources, every | on, 30 min |
| Upgrades | Upgrades on | on |
| | Priority | list order |
| | Reserve gold / elixir / dark elixir | 0 |
| | Lab research | on |
| | Walls, paid with, minimum stock | off, both, 2,000,000 |
| | Allow town hall | off |
| Attack | Attack on | on |
| | Army template | empty = current army |
| | Loot goal | 300,000 gold or elixir |
| | Pause when all storages are full | on |
| | Max attacks per hour / per day | no limit |
| | Deploy side | both top edges |
| | Ranked battles | off |
| Builder base | Play the builder base | off |
| | Walls, star laboratory | off |
| Travel | Use the boat | on |

The bot does not train troops one by one. It uses the army set in the game, which refills itself after each battle, or the saved template you name.

## Safety

- Gem, shop and purchase screens are only closed, never confirmed. There is no switch for this.
- Magic items (army boost, hero potion, hammers, books) are never used.
- Nothing starts on its own. Stop ends the bot at once; the game and the emulator stay open.
- If you log in on your phone, the bot waits (default 30 minutes) and then goes back in.
- Age or login prompts are left to you; the bot asks in the dashboard and waits.

## Acknowledgements

- [RapidOCR](https://github.com/RapidAI/RapidOCR) (Apache-2.0) for text recognition
- [OpenCV](https://opencv.org/) (Apache-2.0) for image processing

## License

MIT, see [LICENSE](LICENSE).
