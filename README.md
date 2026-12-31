# BAL Game Times Nigeria

A small website that shows every Basketball Africa League game in Nigerian time (WAT).
You keep the games in one data file, and a Python script builds the whole website from it.

## What's in the folder

| Path | What it is |
|---|---|
| `data/season-2027.json` | The REAL data. This is the file you edit when the BAL announces teams and games. |
| `data/demo.json` | Fake teams and games for testing the look of the site. Never publish this. |
| `build.py` | The script that builds the website. |
| `static/style.css`, `static/site.js` | The look and the small bits of JavaScript. Copied into the site on every build. |
| `docs/` | The finished website (made by `build.py`). This is the folder GitHub Pages publishes. |

## Build the site

1. Install Python 3.9 or newer. On Windows, also run once: `pip install tzdata`
2. In a terminal inside this folder:

```
python build.py
```

3. Open `docs/index.html` (right-click it in VS Code, then "Open with Live Server") to look at it.

To preview with fake games instead:  `python build.py --data data/demo.json --out demo-site`

## Add the games when the BAL announces them

Open `data/season-2027.json`. Put the teams in `"teams"` and the games in `"games"`:

```json
"teams": [
  { "name": "Team Name", "country": "Nigeria" }
],
"games": [
  {
    "id": "k-01",
    "date": "2027-03-19",
    "local_time": "16:00",
    "timezone": "Africa/Johannesburg",
    "team_a": "Team Name",
    "team_b": "Other Team",
    "venue": "SunBet Arena",
    "city": "Pretoria",
    "stage": "Kalahari Conference group phase"
  }
]
```

Rules:
- `date` is the date at the venue, written YEAR-MONTH-DAY.
- `local_time` is the tip-off time at the venue on a 24-hour clock. Copy it from the official BAL schedule.
- `timezone` is the venue's time zone: `Africa/Johannesburg` (Pretoria), `Africa/Kigali` (Kigali), `Africa/Casablanca` (Rabat), `Africa/Cairo`, `Africa/Dakar`, `Africa/Lagos`.
- Team names in `team_a` and `team_b` must match a name in `"teams"` exactly.
- Every `id` must be different.
- Put a comma between entries, but none after the last one. A missing comma is the most common mistake.

The script checks everything and tells you exactly what is wrong, for example `game 'k-03': 'Nobody FC' isn't in the teams list.`

Always compare a few converted times against the official BAL site before publishing.

## Add results, standings and top performers

The standings page, the team stats and the bar charts are worked out automatically from scores. You never type a standing.

1. In `"teams"`, give each team its conference (the names must match the `"conferences"` list at the top of the file). A `"short"` code like `"LAG"` is optional; without it the site makes one from the name.
2. After a game is played, add the score to that game. Both scores, whole numbers, no quotes:

```json
{ "id": "k-01", "...": "...", "score_a": 78, "score_b": 71 }
```

3. Optional: add the best players of that game. `pts` is required, the others are optional:

```json
"stat_lines": [
  { "player": "Player Name", "team": "Team Name", "pts": 26, "reb": 9, "ast": 4, "stl": 2, "blk": 1 }
]
```

4. Playoff games need `"type": "knockout"` so they don't count in the group standings (the default is `"group"`).
5. Optional: put `"advance": 4` next to a conference name to draw a line under the places that advance. Leave it out until you have checked the real rule on the BAL site.

Run `python build.py` again and publish. Copy scores and stats by hand from the official BAL box scores. Only facts, no logos or photos.

## Publish it (GitHub Pages)

1. Make a new public GitHub repository called `bal-game-times`. If you pick another name, change `BASE_URL` at the top of `build.py` to match.
2. In a terminal in this folder:

```
git init
git add .
git commit -m "First version of BAL Game Times Nigeria"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/bal-game-times.git
git push -u origin main
```

3. On GitHub: Settings, Pages, Source "Deploy from a branch", Branch `main`, folder **/docs**, Save.
4. Your site will be at `https://YOUR-USERNAME.github.io/bal-game-times/`

## Updating later

```
python build.py
git add .
git commit -m "Add games"
git push
```
