#!/usr/bin/env python3
"""
Builds the BAL Game Times Nigeria website.

It reads the games from a data file (JSON), converts every kick-off time to
Nigerian time (WAT) and writes a ready-to-publish website into the docs/ folder.

Usage:
    python build.py                                         # real data  -> docs/
    python build.py --data data/demo.json --out demo-site   # test data  -> demo-site/
"""

import argparse
import html
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# ---------- Settings you may want to change ----------
SITE_NAME = "Unofficial BAL"
BASE_URL = "https://mezue-engr.github.io/unofficial-bal"  # no slash at the end
NIGERIA_TZ = "Africa/Lagos"

ROOT = Path(__file__).resolve().parent
REQUIRED_GAME_FIELDS = ["id", "date", "local_time", "timezone", "team_a", "team_b", "venue", "city", "stage"]
GAME_TYPES = ("group", "knockout")
STAT_FIELDS = (("pts", "pts"), ("reb", "reb"), ("ast", "ast"), ("stl", "stl"), ("blk", "blk"))


class DataError(Exception):
    """Raised when the data file has a mistake. The message says how to fix it."""


# ---------- 1. Reading and checking the data ----------
def load_data(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise DataError(f"Can't find the data file: {path}")
    except json.JSONDecodeError as error:
        raise DataError(
            f"{path} isn't valid JSON (line {error.lineno}): {error.msg}. "
            "Check for a missing comma, quote or bracket near that line."
        )

    for key in ("season", "tipoff", "phases", "teams", "games"):
        if key not in data:
            raise DataError(f"The data file is missing '{key}'.")
    return data


def check_teams(data):
    conferences = data.get("conferences", [])
    conference_names = set()
    for conference in conferences:
        name = str(conference.get("name", "")).strip()
        if not name:
            raise DataError(f"A conference is missing 'name': {conference}")
        if name in conference_names:
            raise DataError(f"Two conferences have the same name: '{name}'.")
        conference_names.add(name)
        advance = conference.get("advance")
        if advance is not None and not is_count(advance, minimum=1):
            raise DataError(f"Conference '{name}': 'advance' must be a whole number such as 4, or left out.")

    seen_slugs = set()
    for team in data["teams"]:
        for field in ("name", "country"):
            if not str(team.get(field, "")).strip():
                raise DataError(f"A team is missing '{field}': {team}")
        slug = slugify(team["name"])
        if slug in seen_slugs:
            raise DataError(f"Two teams have the same name: '{team['name']}'.")
        seen_slugs.add(slug)

        conference = team.get("conference")
        if conference_names:
            if conference not in conference_names:
                raise DataError(
                    f"Team '{team['name']}' needs a 'conference' that matches one in the conferences list "
                    f"({', '.join(sorted(conference_names))})."
                )
        elif conference:
            raise DataError(f"Team '{team['name']}' has a conference, but the data file has no 'conferences' list.")


def is_count(value, minimum=0):
    """True for a whole number (not True/False and not 3.5) that is at least `minimum`."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def check_result(game, label):
    """Checks the optional score and stat_lines of one game. Returns True if the game has a result."""
    has_a, has_b = "score_a" in game, "score_b" in game
    if has_a != has_b:
        raise DataError(f"{label}: give both 'score_a' and 'score_b', or neither.")

    kind = game.get("type", "group")
    if kind not in GAME_TYPES:
        raise DataError(f"{label}: 'type' must be \"group\" or \"knockout\", not '{kind}'.")

    if not has_a:
        if game.get("stat_lines"):
            raise DataError(f"{label}: 'stat_lines' can only be added once the game has a score.")
        return False

    for field in ("score_a", "score_b"):
        if not is_count(game[field]):
            raise DataError(f"{label}: '{field}' must be a whole number like 78 (no quotes, not negative).")
    if game["score_a"] == game["score_b"]:
        raise DataError(f"{label}: a basketball game can't end in a tie ({game['score_a']}-{game['score_b']}). Check the scores.")

    lines = game.get("stat_lines", [])
    if not isinstance(lines, list):
        raise DataError(f"{label}: 'stat_lines' must be a list.")
    for line in lines:
        if not str(line.get("player", "")).strip():
            raise DataError(f"{label}: a stat line is missing 'player'.")
        if line.get("team") not in (game["team_a"], game["team_b"]):
            raise DataError(
                f"{label}: the stat line for '{line.get('player')}' needs a 'team' that is "
                f"'{game['team_a']}' or '{game['team_b']}'."
            )
        if "pts" not in line:
            raise DataError(f"{label}: the stat line for '{line['player']}' is missing 'pts'.")
        for field, _ in STAT_FIELDS:
            if field in line and not is_count(line[field]):
                raise DataError(f"{label}: '{field}' for '{line['player']}' must be a whole number.")
    return True


def prepare_games(data):
    """Checks every game and adds its time in the venue's zone, in WAT and in UTC."""
    team_names = {team["name"] for team in data["teams"]}
    nigeria = ZoneInfo(NIGERIA_TZ)
    seen_ids = set()
    games = []

    for game in data["games"]:
        label = f"game '{game.get('id', '?')}'"

        for field in REQUIRED_GAME_FIELDS:
            if not str(game.get(field, "")).strip():
                raise DataError(f"{label} is missing '{field}'.")

        if game["id"] in seen_ids:
            raise DataError(f"Two games share the id '{game['id']}'. Every id must be different.")
        seen_ids.add(game["id"])

        for field in ("team_a", "team_b"):
            if game[field] not in team_names:
                raise DataError(
                    f"{label}: '{game[field]}' isn't in the teams list. "
                    "Add the team there, or fix the spelling."
                )
        if game["team_a"] == game["team_b"]:
            raise DataError(f"{label}: a team can't play itself.")

        try:
            zone = ZoneInfo(game["timezone"])
        except (ZoneInfoNotFoundError, ValueError):
            raise DataError(
                f"{label}: unknown timezone '{game['timezone']}'. Use a name like Africa/Johannesburg. "
                "(On Windows you may also need to run: pip install tzdata)"
            )

        try:
            naive = datetime.strptime(f"{game['date']} {game['local_time']}", "%Y-%m-%d %H:%M")
        except ValueError:
            raise DataError(f"{label}: 'date' must look like 2027-03-19 and 'local_time' like 16:00 (24-hour clock).")

        played = check_result(game, label)

        local = naive.replace(tzinfo=zone)
        games.append({
            **game, "local": local, "wat": local.astimezone(nigeria), "utc": local.astimezone(timezone.utc),
            "played": played, "type": game.get("type", "group"),
        })

    games.sort(key=lambda g: g["utc"])
    return games


# ---------- 2. Small helpers ----------
def esc(text):
    return html.escape(str(text), quote=True)


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def fmt_date(dt):
    return f"{dt.strftime('%a')} {dt.day} {dt.strftime('%b %Y')}"


def fmt_time(dt):
    return dt.strftime("%I:%M %p").lstrip("0")


def team_href(slug, depth):
    return f"teams/{slug}.html" if depth == 0 else f"{slug}.html"


# ---------- 2b. Results, standings and team stats ----------
def short_name(team):
    """A short code for the badge: the 'short' field, or initials made from the name."""
    if str(team.get("short", "")).strip():
        return str(team["short"]).strip().upper()[:4]
    words = re.findall(r"[A-Za-z0-9]+", team["name"])
    if len(words) >= 2:
        return "".join(w[0] for w in words[:3]).upper()
    return (words[0][:3] if words else "?").upper()


def team_badge(team):
    """A coloured circle with the team's code. The colour comes from the name, so it never changes."""
    hue = sum(ord(c) for c in team["name"]) * 7 % 360
    return f'<span class="badge" style="--hue:{hue}" aria-hidden="true">{esc(short_name(team))}</span>'


def ordinal(n):
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def format_pct(wins, losses):
    played = wins + losses
    if played == 0:
        return "-"
    value = wins / played
    return "1.000" if wins == played else f"{value:.3f}".lstrip("0")


def format_signed(value, decimals=0):
    text = f"{value:+.{decimals}f}"
    return "0" if float(value) == 0 else text.replace("-", "\u2212")


def team_results(name, games, group_only=False):
    """Every finished game of one team, oldest first, from that team's point of view."""
    results = []
    for game in games:
        if not game["played"] or name not in (game["team_a"], game["team_b"]):
            continue
        if group_only and game["type"] != "group":
            continue
        is_a = game["team_a"] == name
        mine, theirs = (game["score_a"], game["score_b"]) if is_a else (game["score_b"], game["score_a"])
        results.append({
            "game": game, "opponent": game["team_b"] if is_a else game["team_a"],
            "pf": mine, "pa": theirs, "win": mine > theirs,
        })
    return results


def streak_text(results):
    if not results:
        return "-"
    last = results[-1]["win"]
    count = 0
    for result in reversed(results):
        if result["win"] != last:
            break
        count += 1
    return f"{'W' if last else 'L'}{count}"


def compute_standings(data, games):
    """Standings from group-phase results only. Returns a list of (heading, advance, rows)."""
    rows = {}
    for team in data["teams"]:
        results = team_results(team["name"], games, group_only=True)
        wins = sum(1 for r in results if r["win"])
        losses = len(results) - wins
        pf = sum(r["pf"] for r in results)
        pa = sum(r["pa"] for r in results)
        count = len(results)
        rows[team["name"]] = {
            "team": team, "gp": count, "w": wins, "l": losses,
            "pct": format_pct(wins, losses), "pct_value": wins / count if count else 0,
            "pf": pf, "pa": pa, "diff": pf - pa,
            "ppg": f"{pf / count:.1f}" if count else "-", "oppg": f"{pa / count:.1f}" if count else "-",
            "streak": streak_text(results),
        }

    def order(row):
        return (-row["pct_value"], -row["diff"], -row["pf"], row["team"]["name"])

    conferences = data.get("conferences", [])
    groups = (
        [(c["name"], c.get("advance"), [r for r in rows.values() if r["team"].get("conference") == c["name"]]) for c in conferences]
        if conferences else [("All teams", None, list(rows.values()))]
    )

    table = []
    for heading, advance, members in groups:
        members.sort(key=order)
        for rank, row in enumerate(members, start=1):
            row["rank"] = rank
            row["conference_size"] = len(members)
            row["conference"] = heading
        table.append((heading, advance, members))
    return table, rows


# ---------- 3. Building the HTML ----------
def page(title, description, body, depth, path, demo=False):
    prefix = "../" * depth
    url = f"{BASE_URL}/{path}"
    banner = (
        '<p class="demo-banner">SAMPLE DATA: fictional teams and games used for testing. '
        "This is not the real schedule.</p>"
        if demo else ""
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="google-site-verification" content="5nwiXmxoefCi6I3vLwyFKSCmsUCmTE26It58eW7jBIw" />
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(title)}</title>
  <meta name="description" content="{esc(description)}">
  <link rel="canonical" href="{esc(url)}">
  <meta property="og:title" content="{esc(title)}">
  <meta property="og:description" content="{esc(description)}">
  <meta property="og:type" content="website">
  <meta property="og:url" content="{esc(url)}">
  <meta property="og:image" content="{esc(BASE_URL)}/share-image.png">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta name="twitter:card" content="summary_large_image">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Rajdhani:wght@600;700&display=swap">
  <link rel="stylesheet" href="{prefix}style.css">
</head>
<body>
{banner}
<header class="site-header">
    <a class="brand" href="{prefix}index.html"><img src="{prefix}favicon.svg" alt="" width="34" height="34">{esc(SITE_NAME)}</a>
  <nav aria-label="Main">
    <a href="{prefix}index.html">Home</a>
    <a href="{prefix}schedule.html">Schedule</a>
    <a href="{prefix}standings.html">Standings</a>
  </nav>
</header>
<main>
{body}
</main>
<footer>
  <p>Unofficial fan site. Not affiliated with the Basketball Africa League, the NBA or FIBA.
  Times are converted to West Africa Time (WAT, UTC+1) and can change, so always confirm on the
  <a href="https://bal.nba.com">official BAL website</a>.</p>
</footer>
<script src="{prefix}site.js"></script>
</body>
</html>
"""


def stat_line_html(line, teams_by_name, game):
    team = teams_by_name[line["team"]]
    figures = "".join(
        f'<span class="figure"><b>{line[field]}</b> {label}</span>'
        for field, label in STAT_FIELDS if field in line
    )
    return (
        f'<li><span class="who">{esc(line["player"])} <span class="muted">{esc(short_name(team))}</span></span>'
        f'<span class="figures">{figures}</span></li>'
    )


def game_card(game, teams_by_name, depth):
    local_zone = game["local"].tzname() or ""
    local_label = f"{fmt_time(game['local'])} {local_zone}" if local_zone and local_zone[0].isalpha() else f"{fmt_time(game['local'])} local time"
    kickoff = game["utc"].strftime("%Y-%m-%dT%H:%M:%SZ")
    played = game["played"]

    def side(key):
        name = game[key]
        team = teams_by_name[name]
        score = game["score_" + key[-1]] if played else None
        other = game["score_b" if key == "team_a" else "score_a"] if played else None
        winner = ' win' if played and score > other else ""
        shown = score if played else "&ndash;"
        return (
            f'<li class="side{winner}">{team_badge(team)}'
            f'<a class="name" href="{team_href(slugify(name), depth)}">{esc(name)}</a>'
            f'<span class="score">{shown}</span></li>'
        )

    nigerian = any(teams_by_name[g]["country"].lower() == "nigeria" for g in (game["team_a"], game["team_b"]))
    tags = '<span class="tag nigeria">Nigerian team</span>' if nigerian else ""
    if played:
        tags += '<span class="tag final">Full-time</span>'
    else:
        tags += '<span class="tag next-tag" hidden>Next game</span>'

    stage = game["stage"]
    lines = ""
    if played and game.get("stat_lines"):
        ordered = sorted(game["stat_lines"], key=lambda l: -l["pts"])
        items = "".join(stat_line_html(l, teams_by_name, game) for l in ordered)
        lines = f'<ul class="statlines" aria-label="Top performers">{items}</ul>'

    # Only games without a result get data-kickoff, so only they can become the "next game"
    kickoff_attr = "" if played else f' data-kickoff="{kickoff}"'
    return f"""<article class="game{' played' if played else ''}"{kickoff_attr}>
  <p class="stage">{esc(stage)} {tags}</p>
  <ul class="matchup">{side('team_a')}{side('team_b')}</ul>
  <p class="time"><time datetime="{kickoff}">{esc(fmt_date(game['wat']))} &middot; {esc(fmt_time(game['wat']))} WAT</time></p>
  <p class="meta">{esc(local_label)} at the venue &middot; {esc(game['venue'])}, {esc(game['city'])}</p>
  {lines}
</article>"""


def group_by_wat_date(games):
    groups = {}
    for game in games:
        groups.setdefault(game["wat"].date(), []).append(game)
    return groups


FAQ_HTML = """<section class="card">
  <h2>How the times work</h2>
  <p><strong>What time zone is Nigeria in?</strong> Nigeria uses West Africa Time (WAT), which is UTC+1 all year.</p>
  <p><strong>Why do the times look different from the BAL website?</strong> The BAL lists game times in the local time of
  the host city. South Africa and Rwanda are on UTC+2, which means a game starts one hour earlier in Nigeria than at the venue.
  Every game here shows both times.</p>
  <p><strong>Where can I watch?</strong> Last season, games streamed on the NBA App, NBA.com and the BAL YouTube channel.
  Check the <a href="https://bal.nba.com">official BAL website</a> for the 2027 options in your area.</p>
</section>"""


def home_body(data, games, teams_by_name, now):
    tip = data["tipoff"]
    phases = "".join(
        f"<li><strong>{esc(p['name'])}</strong>: {esc(p['dates'])}, {esc(p['where'])}</li>" for p in data["phases"]
    )

    upcoming = [g for g in games if g["utc"] > now and not g["played"]][:6]
    latest = [g for g in games if g["played"]][-3:][::-1]
    results_html = ""
    if latest:
        cards = "\n".join(game_card(g, teams_by_name, 0) for g in latest)
        results_html = f"""<section>
  <h2>Latest results</h2>
  <div class="games">{cards}</div>
  <p><a class="button" href="standings.html">See the standings</a></p>
</section>"""

    if upcoming:
        cards = "\n".join(game_card(g, teams_by_name, 0) for g in upcoming)
        games_html = f"""<section>
  <h2>Next games in Nigerian time</h2>
  <div class="games">{cards}</div>
  <p><a class="button" href="schedule.html">See the full schedule</a></p>
</section>"""
    elif games:
        games_html = """<section class="card">
  <h2>Schedule</h2>
  <p>No upcoming games are on this schedule right now. See the full list on the <a href="schedule.html">schedule page</a>.</p>
</section>"""
    else:
        games_html = """<section class="card notice">
  <h2>Game schedule coming soon</h2>
  <p>The BAL has not yet published the teams and the game-by-game schedule for this season.
  As soon as it does, every game will appear here converted to Nigerian time (WAT).</p>
</section>"""

    team_list = ""
    if data["teams"]:
        items = "".join(
            f'<li><a href="{team_href(slugify(t["name"]), 0)}">{esc(t["name"])}</a> <span class="muted">({esc(t["country"])})</span></li>'
            for t in sorted(data["teams"], key=lambda t: t["name"])
        )
        team_list = f'<section class="card"><h2>Teams</h2><ul class="plain">{items}</ul></section>'

    return f"""<section class="hero">
  <p class="eyebrow">Basketball Africa League {esc(data['season'])}</p>
  <h1>BAL game times in Nigerian time</h1>
  <p class="lead">Every game, converted to West Africa Time (WAT), so you never have to do the maths.</p>
  <p class="countdown" data-countdown="{esc(tip['date'])}T00:00:00+01:00"><span class="count"></span></p>
  <p>Tip-off: <strong>{esc(tip['text'])}</strong>, {esc(tip['where'])}</p>
</section>
<section class="card">
  <h2>Key dates</h2>
  <ul class="plain">{phases}</ul>
</section>
{results_html}
{games_html}
{team_list}
{FAQ_HTML}"""


def schedule_body(data, games, teams_by_name):
    if not games:
        return """<h1>Schedule</h1>
<section class="card notice">
  <p>The BAL has not yet published the game-by-game schedule. It will appear here, in Nigerian time (WAT), as soon as it is announced.</p>
</section>"""

    sections = []
    for day, day_games in group_by_wat_date(games).items():
        heading = f"{day.strftime('%A')} {day.day} {day.strftime('%B %Y')}"
        cards = "\n".join(game_card(g, teams_by_name, 0) for g in day_games)
        sections.append(f'<section><h2 class="day">{esc(heading)}</h2><div class="games">{cards}</div></section>')

    return f"""<h1>BAL {esc(data['season'])} schedule in Nigerian time</h1>
<p class="lead">Dates and times below are in West Africa Time (WAT).</p>
{"".join(sections)}"""


def bar_chart(name, results):
    """Points scored in the team's last games, as plain HTML bars (no JavaScript needed)."""
    recent = results[-8:]
    top = max(r["pf"] for r in recent)
    summary = ", ".join(
        f"{'won' if r['win'] else 'lost'} {r['pf']}-{r['pa']} against {r['opponent']}" for r in recent
    )
    bars = "".join(
        f'<li class="bar {"win" if r["win"] else "loss"}" style="--h:{max(round(r["pf"] / top * 100), 6)}">'
        f'<span class="v">{r["pf"]}</span><span class="o">{esc(r["opponent"].split()[-1][:6])}</span></li>'
        for r in recent
    )
    return f"""<section class="card">
  <h2>Recent performances</h2>
  <p class="muted">Points scored in each game. <span class="key win">Win</span> <span class="key loss">Loss</span></p>
  <ol class="bars" role="img" aria-label="{esc(name)} points scored, oldest to newest: {esc(summary)}">{bars}</ol>
</section>"""


def team_body(team, games, teams_by_name, row):
    mine = [g for g in games if team["name"] in (g["team_a"], g["team_b"])]
    tag = ' <span class="tag nigeria">Nigerian team</span>' if team["country"].lower() == "nigeria" else ""
    results = team_results(team["name"], games)

    stats_html = ""
    if row["gp"]:
        tiles = [
            ("Record", f"{row['w']}-{row['l']}"),
            ("PPG", row["ppg"]),
            ("OPPG", row["oppg"]),
            ("Diff", format_signed(row["diff"])),
            ("Streak", row["streak"]),
            ("Rank", f"{ordinal(row['rank'])} of {row['conference_size']}"),
        ]
        tile_html = "".join(f'<div class="tile"><dt>{esc(k)}</dt><dd>{esc(v)}</dd></div>' for k, v in tiles)
        stats_html = (
            f'<section><h2>Group phase, {esc(row["conference"])}</h2><dl class="tiles">{tile_html}</dl></section>'
            if team_has_conference(team)
            else f'<section><h2>Group phase</h2><dl class="tiles">{tile_html}</dl></section>'
        )

    chart_html = bar_chart(team["name"], results) if results else ""

    performers = []
    for result in results:
        for line in result["game"].get("stat_lines", []):
            if line["team"] == team["name"]:
                performers.append((line, result))
    performers.sort(key=lambda item: -item[0]["pts"])
    performers_html = ""
    if performers:
        items = "".join(
            f'<li><span class="who">{esc(line["player"])} <span class="muted">vs {esc(result["opponent"])}, '
            f'{esc(fmt_date(result["game"]["wat"]))}</span></span>'
            f'<span class="figures">' + "".join(
                f'<span class="figure"><b>{line[f]}</b> {label}</span>' for f, label in STAT_FIELDS if f in line
            ) + "</span></li>"
            for line, result in performers[:5]
        )
        performers_html = f'<section class="card"><h2>Top performances</h2><ul class="statlines">{items}</ul></section>'

    if mine:
        cards = "\n".join(game_card(g, teams_by_name, 1) for g in mine)
        games_html = f'<h2>Games</h2><div class="games">{cards}</div>'
    else:
        games_html = '<section class="card notice"><p>No games have been scheduled for this team yet.</p></section>'

    return f"""<p class="eyebrow"><a href="../index.html">Home</a> / Teams</p>
<h1>{team_badge(team)} {esc(team['name'])}{tag}</h1>
<p class="lead">{esc(team['country'])} &middot; game times in Nigerian time (WAT)</p>
{stats_html}
{chart_html}
{performers_html}
{games_html}"""


def team_has_conference(team):
    return bool(team.get("conference"))


def standings_body(data, games, table, rows):
    if not any(row["gp"] for _, _, members in table for row in members):
        return """<h1>Standings</h1>
<section class="card notice">
  <p>No group-phase results yet. The standings appear here automatically after the first games are played.</p>
</section>"""

    sections = []
    for heading, advance, members in table:
        body = []
        for row in members:
            cut = ' class="cut"' if advance and row["rank"] == advance and row["rank"] < len(members) else ""
            team = row["team"]
            body.append(
                f'<tr{cut}><td class="rank">{row["rank"]}</td>'
                f'<th scope="row"><span class="teamcell">{team_badge(team)}<a href="{team_href(slugify(team["name"]), 0)}">{esc(team["name"])}</a></span></th>'
                f'<td>{row["w"]}-{row["l"]}</td><td>{row["pct"]}</td><td>{row["ppg"]}</td><td>{row["oppg"]}</td>'
                f'<td>{format_signed(row["diff"])}</td><td>{row["streak"]}</td></tr>'
            )
        note = f'<p class="muted">The line marks the top {advance} places that advance.</p>' if advance else ""
        sections.append(f"""<section>
  <h2>{esc(heading)}</h2>
  <div class="table-wrap">
    <table class="standings">
      <thead><tr><th scope="col">#</th><th scope="col">Team</th><th scope="col">W-L</th><th scope="col">PCT</th>
      <th scope="col">PPG</th><th scope="col">OPPG</th><th scope="col">DIFF</th><th scope="col">STRK</th></tr></thead>
      <tbody>{"".join(body)}</tbody>
    </table>
  </div>
  {note}
</section>""")

    return f"""<h1>BAL {esc(data['season'])} standings</h1>
<p class="lead">Group-phase results only. Worked out automatically from the scores on this site.</p>
{"".join(sections)}
<p class="muted">Teams are ordered by win percentage, then point difference, then points scored. The BAL's own tie-break
rules are more detailed, so check the <a href="https://bal.nba.com">official standings</a> if teams are level.
PPG = points scored per game, OPPG = points allowed per game, STRK = current streak.</p>"""


# ---------- 4. Writing the site ----------
def check_output_folder(out_dir):
    """Makes sure we only ever delete a folder that this script made itself."""
    if out_dir.parent != ROOT:
        raise DataError(f"For safety, the output folder must sit directly inside {ROOT}.")
    if out_dir.exists() and not (out_dir / ".nojekyll").exists():
        raise DataError(
            f"'{out_dir.name}' already exists and wasn't made by this script, so I won't overwrite it. "
            "Pick another name with --out, for example --out docs."
        )


def build(data, out_dir):
    check_teams(data)
    games = prepare_games(data)
    demo = bool(data.get("demo", False))

    teams_by_name = {team["name"]: team for team in data["teams"]}
    table, rows = compute_standings(data, games)
    now = datetime.now(timezone.utc)
    season = data["season"]

    if out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "teams").mkdir(parents=True)

    files = {}

    files["index.html"] = page(
        f"BAL {season} Game Times in Nigerian Time (WAT) | {SITE_NAME}",
        f"Every Basketball Africa League {season} game converted to Nigerian time (WAT): tip-off dates, game times, teams and venues.",
        home_body(data, games, teams_by_name, now), 0, "", demo,
    )
    files["schedule.html"] = page(
        f"BAL {season} Schedule in Nigerian Time (WAT) | {SITE_NAME}",
        f"Full Basketball Africa League {season} schedule with every game time in Nigerian time (WAT).",
        schedule_body(data, games, teams_by_name), 0, "schedule.html", demo,
    )
    files["standings.html"] = page(
        f"BAL {season} Standings | {SITE_NAME}",
        f"Basketball Africa League {season} standings: win-loss record, points scored and allowed, and streaks for every team.",
        standings_body(data, games, table, rows), 0, "standings.html", demo,
    )
    for team in data["teams"]:
        slug = slugify(team["name"])
        files[f"teams/{slug}.html"] = page(
            f"{team['name']} BAL {season} Game Times in Nigerian Time | {SITE_NAME}",
            f"{team['name']} ({team['country']}) Basketball Africa League {season} games, with times in Nigerian time (WAT).",
            team_body(team, games, teams_by_name, rows[team["name"]]), 1, f"teams/{slug}.html", demo,
        )

    for name, content in files.items():
        (out_dir / name).write_text(content, encoding="utf-8")

    for static_file in (ROOT / "static").iterdir():
        shutil.copy(static_file, out_dir / static_file.name)

    (out_dir / ".nojekyll").write_text("", encoding="utf-8")  # tells GitHub Pages not to process the files

    if not demo:
        today = now.strftime("%Y-%m-%d")
        urls = "".join(
            f"  <url><loc>{esc(BASE_URL + '/' + ('' if name == 'index.html' else name))}</loc><lastmod>{today}</lastmod></url>\n"
            for name in files
        )
        (out_dir / "sitemap.xml").write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n',
            encoding="utf-8",
        )

    return len(games), len(data["teams"]), len(files)


def main():
    parser = argparse.ArgumentParser(description="Build the BAL Game Times Nigeria site.")
    parser.add_argument("--data", default="data/season-2027.json", help="the data file to read")
    parser.add_argument("--out", default="docs", help="the folder to write the site into")
    args = parser.parse_args()

    out_dir = (ROOT / args.out).resolve()

    try:
        ZoneInfo(NIGERIA_TZ)
        data = load_data(ROOT / args.data)
        if data.get("demo") and out_dir.name == "docs":
            raise DataError("That is sample data, so it can't be built into docs/ (the folder you publish). Use --out demo-site.")
        check_output_folder(out_dir)
        games, teams, pages = build(data, out_dir)
    except ZoneInfoNotFoundError:
        sys.exit("Time zone data is missing. On Windows, run: pip install tzdata")
    except DataError as error:
        sys.exit(f"Problem: {error}")

    print(f"Built {pages} pages ({games} games, {teams} teams) into {out_dir.name}/")


if __name__ == "__main__":
    main()
