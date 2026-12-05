#!/usr/bin/env python3
"""Regenerate the live pixel-art HUD (stats.svg, achievements.svg, card-*.svg)
from real GitHub data, keeping the original LogicCrafterDz visual style.

Usage:
  GH_TOKEN=... python scripts/build_profile.py            # fetch live data
  python scripts/build_profile.py --fixture data.json      # render from a saved snapshot
  python scripts/build_profile.py --dump data.json         # fetch + save snapshot

Standard library only, so the workflow needs no pip install.
"""
import argparse
import datetime as dt
import json
import os
import sys
import textwrap
import urllib.request
from xml.sax.saxutils import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = "https://api.github.com/graphql"


# ─────────────────────────── data ───────────────────────────

def gql(query, variables, token):
    req = urllib.request.Request(
        API,
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"Authorization": f"bearer {token}", "User-Agent": "logiccrafterdz-profile"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        payload = json.load(r)
    if payload.get("errors"):
        raise SystemExit(f"GraphQL error: {payload['errors']}")
    return payload["data"]


MAIN_QUERY = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    createdAt
    followers { totalCount }
    contributionsCollection {
      contributionYears
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      totalPullRequestReviewContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
    repositories(ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC, first: 100, after: $cursor) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes {
        name
        description
        stargazerCount
        primaryLanguage { name color }
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
  }
}"""

YEAR_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) { totalCommitContributions restrictedContributionsCount }
  }
}"""


def fetch(login, token):
    repos, cursor, user = [], None, None
    while True:
        data = gql(MAIN_QUERY, {"login": login, "cursor": cursor}, token)["user"]
        user = user or data
        repos += data["repositories"]["nodes"]
        page = data["repositories"]["pageInfo"]
        if not page["hasNextPage"]:
            break
        cursor = page["endCursor"]

    # all-time commits = sum over every contribution year
    all_time = 0
    for year in user["contributionsCollection"]["contributionYears"]:
        c = gql(YEAR_QUERY, {"login": login,
                             "from": f"{year}-01-01T00:00:00Z",
                             "to": f"{year}-12-31T23:59:59Z"}, token)
        yc = c["user"]["contributionsCollection"]
        all_time += yc["totalCommitContributions"] + yc["restrictedContributionsCount"]

    cc = user["contributionsCollection"]
    days = [d for w in cc["contributionCalendar"]["weeks"] for d in w["contributionDays"]]
    return {
        "followers": user["followers"]["totalCount"],
        "repo_count": user["repositories"]["totalCount"],
        "repos": repos,
        "year": {
            "commits": cc["totalCommitContributions"] + cc["restrictedContributionsCount"],
            "prs": cc["totalPullRequestContributions"],
            "issues": cc["totalIssueContributions"],
            "reviews": cc["totalPullRequestReviewContributions"],
            "total": cc["contributionCalendar"]["totalContributions"],
        },
        "commits_all_time": all_time,
        "days": days,
        "generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
    }


def current_streak(days):
    counts = [d["contributionCount"] for d in sorted(days, key=lambda d: d["date"])]
    # today may still be empty: don't break the streak for it
    if counts and counts[-1] == 0:
        counts = counts[:-1]
    streak = 0
    for c in reversed(counts):
        if c == 0:
            break
        streak += 1
    return streak


def top_languages(repos, cfg, n=3):
    exclude, alias = set(cfg.get("exclude_languages", [])), cfg.get("language_aliases", {})
    totals, colors = {}, {}
    for r in repos:
        for e in r["languages"]["edges"]:
            name = e["node"]["name"]
            if name in exclude:
                continue
            key = alias.get(name, name)
            totals[key] = totals.get(key, 0) + e["size"]
            colors.setdefault(key, e["node"]["color"])
    grand = sum(totals.values()) or 1
    ranked = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)[:n]
    return [(name, round(size * 100 / grand)) for name, size in ranked]


def rank(value, thresholds):
    for letter in ("S", "A", "B"):
        if value >= thresholds[letter]:
            return letter
    return "C"


def fmt(n):
    return f"{n:,}"


# ─────────────────────────── stats.svg ───────────────────────────

def build_stats(d, cfg):
    y = d["year"]
    langs = top_languages(d["repos"], cfg)
    streak = current_streak(d["days"])
    bar_colors = ["#00f5d4", "#f15bb5", "#7b2cbf"]

    rows = [("COMMITS:", y["commits"]), ("PULL REQUESTS:", y["prs"]),
            ("ISSUES OPENED:", y["issues"]), ("CODE REVIEWS:", y["reviews"])]
    left = "\n".join(
        f'    <text x="15" y="{25 + i * 30}" class="text-label">&gt;&gt; {label}</text>\n'
        f'    <text x="200" y="{25 + i * 30}" class="text-value">{fmt(v)}</text>'
        for i, (label, v) in enumerate(rows))

    right = []
    for i, (name, pct) in enumerate(langs):
        top = 25 + i * 40
        right.append(
            f'    <text x="15" y="{top}" class="text-label">{escape(name.upper())}</text>\n'
            f'    <text x="310" y="{top}" class="text-value" text-anchor="end">{pct}%</text>\n'
            f'    <rect class="pixel" x="15" y="{top + 7}" width="300" height="6" fill="#11111e" />\n'
            f'    <rect class="pixel" x="15" y="{top + 7}" width="{max(3, pct * 3)}" height="6" fill="{bar_colors[i]}" />')
    right = "\n".join(right)

    day_word = "DAY" if streak == 1 else "DAYS"
    return f"""<svg width="800" height="280" viewBox="0 0 800 280" xmlns="http://www.w3.org/2000/svg">
  <title>Player Databanks: {fmt(y['total'])} contributions in the last 12 months</title>
  <style>
    .bg {{ fill: #0a0a14; }}
    .border-pink {{ fill: #f15bb5; }}
    .border-cyan {{ fill: #00f5d4; }}
    .border-dark {{ fill: #11111e; }}
    .text-title {{ font-family: 'Courier New', monospace; font-size: 16px; font-weight: bold; fill: #f15bb5; letter-spacing: 2px; }}
    .text-sub {{ font-family: 'Courier New', monospace; font-size: 10px; font-weight: bold; fill: #8b949e; letter-spacing: 1px; }}
    .text-label {{ font-family: 'Courier New', monospace; font-size: 14px; font-weight: bold; fill: #00f5d4; }}
    .text-value {{ font-family: 'Courier New', monospace; font-size: 14px; font-weight: bold; fill: #c9d1d9; }}
    .text-accent {{ font-family: 'Courier New', monospace; font-size: 14px; font-weight: bold; fill: #f15bb5; }}
    .pixel {{ shape-rendering: crispEdges; }}
    @keyframes scanline {{ 0% {{ transform: translateY(-280px); }} 100% {{ transform: translateY(280px); }} }}
  </style>

  <rect class="bg pixel" width="800" height="280" rx="4" />
  <rect class="pixel" x="2" y="2" width="796" height="276" fill="none" stroke="#00f5d4" stroke-width="2" />

  <rect class="border-dark pixel" x="250" y="10" width="300" height="30" />
  <rect class="border-cyan pixel" x="250" y="10" width="300" height="2" />
  <rect class="border-cyan pixel" x="250" y="38" width="300" height="2" />
  <text x="400" y="30" class="text-title" text-anchor="middle">PLAYER DATABANKS (STATS)</text>
  <text x="400" y="56" class="text-sub" text-anchor="middle">LAST 12 MONTHS // SYNCED {d['generated']}</text>

  <g transform="translate(40, 70)">
    <rect class="border-dark pixel" x="0" y="0" width="340" height="130" />
    <rect class="border-pink pixel" x="0" y="0" width="2" height="130" />
{left}
  </g>

  <g transform="translate(420, 70)">
    <rect class="border-dark pixel" x="0" y="0" width="340" height="130" />
    <rect class="border-cyan pixel" x="0" y="0" width="2" height="130" />
{right}
  </g>

  <g transform="translate(40, 220)">
    <rect class="border-dark pixel" x="0" y="0" width="720" height="40" />
    <g transform="translate(100, 10) scale(1.5)">
      <path fill="#f15bb5" class="pixel" d="M 4 0 h 2 v 2 h 2 v 2 h 2 v 4 h -2 v 2 h -2 v 2 h -4 v -2 h -2 v -2 h -2 v -4 h 2 v -2 h 2 z"/>
      <path fill="#ffbd2e" class="pixel" d="M 5 4 h 2 v 2 h 2 v 2 h -2 v 2 h -4 v -2 h -2 v -2 h 2 z"/>
    </g>
    <text x="135" y="25" class="text-label">SURVIVAL STREAK: <tspan class="text-accent">{streak} {day_word}</tspan> // <tspan class="text-accent">{fmt(y['total'])}</tspan> CONTRIBUTIONS</text>
  </g>

  <rect class="pixel" width="800" height="10" fill="#ffffff" opacity="0.05" style="animation: scanline 8s linear infinite;" />
</svg>
"""


# ─────────────────────────── achievements.svg ───────────────────────────

ACH_ICONS = {
    "star": """<path fill="#ffbd2e" class="pixel" d="M 7 0 h 2 v 2 h 2 v 2 h 4 v 2 h -3 v 2 h 3 v 4 h -2 v -2 h -2 v 4 h -2 v -4 h -2 v 4 h -2 v -4 h -2 v 2 h -2 v -4 h 3 v -2 h -3 v -2 h 4 v -2 h 2 z"/>
      <path fill="#ffd700" class="pixel" d="M 8 2 h 2 v 2 h 2 v 2 h -3 v 2 h 2 v 2 h -2 v -2 h -2 v 2 h -2 v -2 h -2 v 2 h 2 v -2 h -3 v -2 h 2 v -2 h 2 z"/>""",
    "sword": """<path fill="#c9d1d9" class="pixel" d="M 12 0 h 2 v 2 h 2 v 4 h -2 v 2 h -2 v 2 h -2 v 2 h -2 v 2 h -2 v -2 h -2 v -2 h -2 v -2 h -2 v -2 h 2 v -2 h 2 v -2 h 2 v -2 h 4 z"/>
      <path fill="#00f5d4" class="pixel" d="M 13 2 h 1 v 2 h -1 z M 11 4 h 1 v 2 h -1 z M 9 6 h 1 v 2 h -1 z M 7 8 h 1 v 2 h -1 z"/>
      <path fill="#5b21b6" class="pixel" d="M 2 12 h 2 v 2 h -2 z M 0 14 h 2 v 2 h -2 z"/>""",
    "shield": """<path fill="#00f5d4" class="pixel" d="M 2 0 h 12 v 2 h 2 v 6 h -2 v 4 h -2 v 2 h -2 v 2 h -4 v -2 h -2 v -2 h -2 v -4 h -2 v -6 h 2 z"/>
      <path fill="#0a0a14" class="pixel" d="M 4 2 h 8 v 8 h -2 v 2 h -4 v -2 h -2 z"/>
      <path fill="#f15bb5" class="pixel" d="M 7 4 h 2 v 4 h -2 z M 5 5 h 6 v 2 h -6 z"/>""",
    "heart": """<path fill="#f15bb5" class="pixel" d="M 2 2 h 4 v -2 h 4 v 2 h 4 v 4 h -2 v 2 h -2 v 2 h -2 v 2 h -4 v -2 h -2 v -2 h -2 v -2 h -2 v -4 z"/>
      <path fill="#ffb3e6" class="pixel" d="M 4 2 h 2 v 2 h -2 z"/>""",
}
RANK_COLOR = {"S": "#f15bb5", "A": "#00f5d4", "B": "#9b5de5", "C": "#8b949e"}


def build_achievements(d, cfg):
    stars = sum(r["stargazerCount"] for r in d["repos"])
    items = [
        ("TOTAL STARS", stars, "stars", "star", "#00f5d4"),
        ("TOTAL COMMITS", d["commits_all_time"], "commits", "sword", "#f15bb5"),
        ("REPOSITORIES", d["repo_count"], "repos", "shield", "#00f5d4"),
        ("FOLLOWERS", d["followers"], "followers", "heart", "#f15bb5"),
    ]
    blocks = []
    for i, (label, value, key, icon, top) in enumerate(items):
        r = rank(value, cfg["ranks"][key])
        c = RANK_COLOR[r]
        blocks.append(f"""  <g transform="translate({60 + i * 180}, 55)">
    <rect class="border-dark pixel" x="0" y="0" width="140" height="130" rx="4" />
    <rect class="pixel" x="0" y="0" width="140" height="2" fill="{top}" />
    <g transform="translate(50, 12) scale(2.5)">
      <g style="animation: float 3s infinite {0.1 + i * 0.2:.1f}s;">
        {ACH_ICONS[icon]}
      </g>
    </g>
    <text x="70" y="70" class="text-label" text-anchor="middle">{label}</text>
    <text x="70" y="97" class="text-value" text-anchor="middle" fill="{c}" style="filter: drop-shadow(0 0 4px {c});">{fmt(value)}</text>
    <rect class="pixel" x="40" y="106" width="60" height="16" fill="{c}" />
    <text x="70" y="118" class="text-rank" text-anchor="middle">RANK {r}</text>
  </g>""")
    return f"""<svg width="800" height="200" viewBox="0 0 800 200" xmlns="http://www.w3.org/2000/svg">
  <title>Unlocked achievements: {fmt(stars)} stars, {fmt(d['commits_all_time'])} commits, {d['repo_count']} repositories, {d['followers']} followers</title>
  <style>
    .bg {{ fill: #0a0a14; }}
    .border-pink {{ fill: #f15bb5; }}
    .border-dark {{ fill: #11111e; }}
    .text-title {{ font-family: 'Courier New', monospace; font-size: 16px; font-weight: bold; fill: #00f5d4; letter-spacing: 2px; }}
    .text-value {{ font-family: 'Courier New', monospace; font-size: 22px; font-weight: bold; }}
    .text-label {{ font-family: 'Courier New', monospace; font-size: 12px; font-weight: bold; fill: #c9d1d9; }}
    .text-rank {{ font-family: 'Courier New', monospace; font-size: 11px; font-weight: bold; fill: #0a0a14; }}
    .pixel {{ shape-rendering: crispEdges; }}
    @keyframes float {{ 0%, 100% {{ transform: translateY(0px); }} 50% {{ transform: translateY(-2px); }} }}
  </style>

  <rect class="bg pixel" width="800" height="200" rx="4" />
  <rect class="border-dark pixel" x="250" y="10" width="300" height="30" />
  <rect class="border-pink pixel" x="250" y="10" width="300" height="2" />
  <rect class="border-pink pixel" x="250" y="38" width="300" height="2" />
  <text x="400" y="30" class="text-title" text-anchor="middle">UNLOCKED ACHIEVEMENTS</text>

{chr(10).join(blocks)}
</svg>
"""


# ─────────────────────────── project cards ───────────────────────────

THEMES = {  # outer border, inner border/stats, title + badge
    "gold":   ("#FFD700", "#7b2cbf", "#FFD700"),
    "pink":   ("#f15bb5", "#9b5de5", "#f15bb5"),
    "cyan":   ("#00f5d4", "#4cc9f0", "#00f5d4"),
    "orange": ("#ff5400", "#ff0054", "#ff5400"),
    "lime":   ("#b5e48c", "#52b69a", "#b5e48c"),
}

CARD_ICONS = {
    "diamond": lambda c: f"""<rect x="3" y="0" width="2" height="1" fill="{c}"/><rect x="2" y="1" width="4" height="1" fill="{c}"/>
    <rect x="1" y="2" width="6" height="1" fill="{c}"/><rect x="0" y="3" width="8" height="1" fill="{c}"/>
    <rect x="1" y="4" width="6" height="1" fill="{c}"/><rect x="2" y="5" width="4" height="1" fill="{c}"/>
    <rect x="3" y="6" width="2" height="1" fill="{c}"/><rect x="2" y="2" width="2" height="1" fill="#FFF"/>""",
    "sword": lambda c: f"""<rect x="3" y="0" width="2" height="6" fill="{c}"/><rect x="2" y="2" width="4" height="2" fill="{c}"/>
    <rect x="3" y="6" width="2" height="2" fill="{c}"/>""",
    "eye": lambda c: f"""<rect x="2" y="3" width="4" height="2" fill="{c}"/><rect x="1" y="4" width="6" height="2" fill="{c}"/>
    <rect x="0" y="5" width="8" height="2" fill="{c}"/><rect x="3" y="4" width="2" height="2" fill="#0d1117"/>""",
    "claw": lambda c: f"""<rect x="0" y="0" width="2" height="6" fill="{c}"/><rect x="3" y="1" width="2" height="5" fill="{c}"/>
    <rect x="6" y="0" width="2" height="6" fill="{c}"/><rect x="1" y="6" width="6" height="2" fill="{c}"/>""",
    "scroll": lambda c: f"""<rect x="0" y="0" width="8" height="2" fill="{c}"/><rect x="1" y="2" width="6" height="5" fill="{c}"/>
    <rect x="0" y="7" width="8" height="1" fill="{c}"/><rect x="2" y="3" width="4" height="1" fill="#0d1117"/>
    <rect x="2" y="5" width="3" height="1" fill="#0d1117"/>""",
}


def clean_markdown(text):
    return (text or "No description yet.").replace("**", "").replace("*", "").strip()


def wrap_description(text, width=34, lines=3):
    text = clean_markdown(text)
    out = textwrap.wrap(text, width)
    if len(out) > lines:
        out = out[:lines]
        last = out[-1]
        out[-1] = (last[: width - 1].rstrip(" ,.;") + "…")
    return out


def build_card(card, repo):
    outer, inner, accent = THEMES[card["theme"]]
    lang = (repo.get("primaryLanguage") or {}) if repo else {}
    lang_name, lang_color = lang.get("name", "—"), lang.get("color") or "#8b949e"
    stars = repo["stargazerCount"] if repo else 0
    desc = clean_markdown(card.get("description") or (repo or {}).get("description"))
    title = escape(card.get("title", card["repo"]).upper())
    desc_lines = "\n".join(
        f'  <text x="15" y="{55 + i * 15}" class="text-desc">{escape(line)}</text>'
        for i, line in enumerate(wrap_description(desc)))
    star_x = 28 + int(len(lang_name) * 7.2) + 14
    alt = escape(f"{card['repo']}: {desc} ({lang_name}, {stars} stars)")
    return f"""<svg width="400" height="130" viewBox="0 0 400 130" xmlns="http://www.w3.org/2000/svg">
  <title>{alt}</title>
  <style>
    .bg {{ fill: #0d1117; }}
    .text-title {{ font-family: 'Consolas', 'Courier New', monospace; font-size: 16px; font-weight: bold; fill: {accent}; }}
    .text-desc {{ font-family: 'Consolas', 'Courier New', monospace; font-size: 12px; fill: #c9d1d9; }}
    .text-tier {{ font-family: 'Consolas', 'Courier New', monospace; font-size: 10px; font-weight: bold; fill: #0d1117; }}
    .text-stats {{ font-family: 'Consolas', 'Courier New', monospace; font-size: 12px; font-weight: bold; fill: {inner}; }}
    .pixel {{ shape-rendering: crispEdges; }}
    .glow {{ filter: drop-shadow(0 0 4px {accent}); }}
  </style>

  <rect class="bg pixel" width="400" height="130" />
  <path class="pixel" fill="{outer}" fill-opacity="0.8" d="M 4 0 H 396 V 4 H 400 V 126 H 396 V 130 H 4 V 126 H 0 V 4 H 4 Z"/>
  <path class="pixel" fill="{inner}" fill-opacity="0.4" d="M 6 2 H 394 V 4 H 396 V 126 H 394 V 128 H 6 V 126 H 4 V 4 H 6 Z"/>
  <path class="bg pixel" d="M 6 4 H 394 V 126 H 6 Z"/>

  <g transform="translate(15, 15) scale(2)" class="pixel">
    {CARD_ICONS[card['icon']](accent)}
  </g>
  <text x="40" y="27" class="text-title glow">{title}</text>

{desc_lines}

  <rect x="15" y="105" width="8" height="8" fill="{lang_color}" class="pixel"/>
  <text x="28" y="113" class="text-desc">{escape(lang_name)}</text>
  <g transform="translate({star_x}, 104)" class="pixel">
    <path d="M4 0h1v3h3v1H5v3H4V4H1V3h3V0z" fill="{inner}"/>
  </g>
  <text x="{star_x + 12}" y="113" class="text-stats">{stars}</text>

  <g transform="translate(300, 102)" class="pixel">
    <rect x="0" y="0" width="85" height="15" fill="{accent}" />
    <text x="42.5" y="11" class="text-tier" text-anchor="middle">{escape(card['tier'])}</text>
  </g>
</svg>
"""


# ─────────────────────────── main ───────────────────────────

def write(name, content):
    path = os.path.join(ROOT, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    print("wrote", name)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixture", help="render from a saved JSON snapshot instead of the API")
    ap.add_argument("--dump", help="save the fetched snapshot to this path")
    args = ap.parse_args()

    with open(os.path.join(ROOT, "profile.config.json"), encoding="utf-8") as f:
        cfg = json.load(f)

    if args.fixture:
        with open(args.fixture, encoding="utf-8") as f:
            data = json.load(f)
    else:
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if not token:
            sys.exit("Set GH_TOKEN (or GITHUB_TOKEN) to query the GitHub API.")
        data = fetch(cfg["user"], token)
        if args.dump:
            with open(args.dump, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1)

    by_name = {r["name"].lower(): r for r in data["repos"]}
    write("stats.svg", build_stats(data, cfg))
    write("achievements.svg", build_achievements(data, cfg))
    for card in cfg["cards"]:
        repo = by_name.get(card["repo"].lower())
        if repo is None:
            print(f"warning: repo {card['repo']} not found; card rendered without live data")
        write(card["file"], build_card(card, repo))


if __name__ == "__main__":
    main()
