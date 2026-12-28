<p align="center">
  <img src="assets/banner.webp" width="100%" alt="UrbanDev">
</p>

<p align="center">
  <a href="https://github.com/UrbanSphereLab"><img src="https://raw.githubusercontent.com/UrbanSphereLab/.github/main/brand/b-projects.png" height="40" alt="All projects"></a>
  <a href="docs/README_zh.md"><img src="https://raw.githubusercontent.com/UrbanSphereLab/.github/main/brand/b-lang.png" height="40" alt="简体中文"></a>
</p>

**UrbanDev grows a 3D city on an empty island, month by month, and then lets AI agents live and trade in it.** Rule-based planning agents lay roads, choose sites and put up buildings on hilly ground. The finished plan is a set of plain records: every road, lot, height and completion month can be read by a program. The same records drive the 3D site and a twelve-month market game for language model agents.

This repository holds the core code of the technical report *UrbanDev: Growing 3D Cities into Worlds for Multi-Agent Play*.

<p align="center"><img src="assets/growth.webp" width="100%" alt="Island 1 at months 0, 46, 97 and 184: from bare hills to 233 roads and 884 buildings"></p>
<p align="center"><sub>Island 1 at months 0, 46, 97 and 184, drawn by the demo below.</sub></p>

## Quick start

You need 64-bit Python 3.12 and nothing else. No API key, download or game engine is involved.

```sh
python urbandev.py demo
python urbandev.py serve
```

- `demo` grows Island 1, plays a scripted match, and exports the terrain as a height map and the roads, foundations and footpaths as GLB files, all under `.local/demo/`.
- `serve` puts the result on a local web page at <http://127.0.0.1:18841/pipelines/island/812/>, with a timeline, map layers and match ledger. The page is in Chinese. It shows an earlier version of the game, in which each player runs a team of 20 residents.

`python urbandev.py test` runs the tests.

## Let your own model play

In the game of the report, 36 residents each decide for themselves. `play` hands you the text for one resident at a time and settles every month from the replies.

```python
from island_harness.land import generate
from residents.match import make, play

def answer(resident, prompt):
    # Send the prompt to a model and return its reply.
    return '{"action": 0, "message": "hello"}'

results, months = play(make(generate(812), 812), answer)
```

## Rerun the results

These three need no language model and take a few seconds each on a laptop.

| Result | Command |
|---|---|
| All 23 islands pass the audit of slopes, entrances and overlaps | `python -m experiments.islands` |
| What the slope and land-use rules contribute (Table 5) | `python -m experiments.ablation` |
| Rule-based players on two maps (Table 7) | `python -m experiments.rule_players` |

The code names islands by seed. Seeds 812, 813 and 814 are Islands 1, 2 and 3 in the report, and seeds 900 to 919 are Islands 4 to 23.

## Find your way around

| Folder | Contents |
|---|---|
| `island_harness` | `land.py` plans the city month by month and `audit.py` checks it. `terrain.py`, `grading.py`, `watershed.py` and `site.py` build the ground, drainage and site meshes. `game.py` and `evaluate.py` hold the earlier team game shown on the demo page |
| `residents` | The game of the report: `game.py` has the market rules, `match.py` the seats, prompt and monthly steps, `policies.py` the rule-based players |
| `experiments` | The three reruns above |
| `web` | The page opened by `serve` |
| `tests` | Tests |

The replies of the language models, the building models and the Unreal Engine scenes are not part of this repository.

## Licence

No licence has been chosen for the code yet.

<p align="center"><sub>Banner based on open map data © OpenStreetMap contributors and public bodies, see <a href="https://github.com/UrbanSphereLab/Code2City/blob/main/docs/CREDITS.md">sources and licences</a>.</sub></p>

<!-- family -->
---

<p align="center">
  <a href="https://github.com/UrbanSphereLab"><img src="https://raw.githubusercontent.com/UrbanSphereLab/.github/main/brand/mark-small.svg" height="34" alt="UrbanSphere"></a><br>
  <b><a href="https://github.com/UrbanSphereLab">UrbanSphere</a></b><br>
  <sub><a href="https://github.com/UrbanSphereLab/Code2City">Code2City</a> · <a href="https://github.com/UrbanGround/UrbanGround">UrbanGround</a> · <a href="https://github.com/UrbanSphereLab/UrbanDev">UrbanDev</a> · <a href="https://github.com/UrbanSphereLab/UrbanOdyssey">UrbanOdyssey</a> · <a href="https://github.com/UrbanSphereLab/UrbanBlender">UrbanBlender</a> · <a href="https://github.com/UrbanSphereLab/UrbanSimulation">UrbanSimulation</a> · <a href="https://github.com/UrbanSphereLab/Urban-Last-Exam">Urban Last Exam</a></sub>
</p>
