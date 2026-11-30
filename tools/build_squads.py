#!/usr/bin/env python3
"""Builds data/squads.json — the current first-team squads of the top five
European leagues for Buzzword Bingo's football bingo.

Sources (both free, no API key, no fees):
  * Squads + participating clubs: English Wikipedia (text under CC BY-SA 4.0;
    a list of player names is factual data, attribution is shown in the app)
  * German club names: Wikidata labels (CC0)

Safety: every club needs a plausible squad, otherwise the previous data for
that club is kept. If too many clubs fail, nothing is written at all, so a
format change on Wikipedia can never wipe the data the app downloads.

Stdlib only, so it runs unchanged in a GitHub Action.
"""

import datetime as dt
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.error
import urllib.request

UA = "BingoSquadBuilder/1.0 (weekly squad list build; python-urllib)"
WIKI_API = "https://en.wikipedia.org/w/api.php"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "squads.json")
# Players who asked not to appear (takedown list): one name per line, '#' = comment.
EXCLUDE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "exclude.txt")

MIN_PLAYERS = 16        # below this a parsed squad is considered broken
MAX_PLAYERS = 45        # above this we probably swallowed youth/loan lists
MIN_TEAMS_PER_LEAGUE = 16
PACE = 1.5             # seconds between API calls (Wikimedia rate limits)

LEAGUES = [
    {"id": "de", "name": "Bundesliga", "country": "Deutschland", "flag": "🇩🇪", "page": "{season} Bundesliga"},
    {"id": "en", "name": "Premier League", "country": "England", "flag": "🏴󠁧󠁢󠁥󠁮󠁧󠁿", "page": "{season} Premier League"},
    {"id": "es", "name": "La Liga", "country": "Spanien", "flag": "🇪🇸", "page": "{season} La Liga"},
    {"id": "it", "name": "Serie A", "country": "Italien", "flag": "🇮🇹", "page": "{season} Serie A"},
    {"id": "fr", "name": "Ligue 1", "country": "Frankreich", "flag": "🇫🇷", "page": "{season} Ligue 1"},
]


# --------------------------------------------------------------------------- HTTP

def get_json(url, params, tries=8):
    """GET + JSON with polite pacing; honours Retry-After on 429/503."""
    query = urllib.parse.urlencode(params)
    req = urllib.request.Request(f"{url}?{query}", headers={"User-Agent": UA})
    for attempt in range(tries):
        time.sleep(PACE)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == tries - 1:
                raise
            wait = int(exc.headers.get("Retry-After") or 5 * (attempt + 1))
            print(f"  HTTP {exc.code}, waiting {wait + 1}s", file=sys.stderr)
            time.sleep(wait + 1)
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt == tries - 1:
                raise
            print(f"  network error {exc}, retrying", file=sys.stderr)
            time.sleep(5 * (attempt + 1))


def page_wikitexts(titles):
    """Latest wikitext for up to ~10 titles per request, following redirects.
    Returns {requested title: (resolved title, wikitext)}."""
    result = {}
    for i in range(0, len(titles), 10):
        chunk = titles[i:i + 10]
        data = get_json(WIKI_API, {
            "action": "query", "format": "json", "formatversion": "2",
            "prop": "revisions", "rvprop": "content", "rvslots": "main",
            "redirects": "1", "titles": "|".join(chunk),
        })
        q = data.get("query", {})
        mapping = {t: t for t in chunk}
        for key in ("normalized", "redirects"):
            for m in q.get(key, []):
                for orig, cur in list(mapping.items()):
                    if cur == m["from"]:
                        mapping[orig] = m["to"]
        texts = {}
        for p in q.get("pages", []):
            revs = p.get("revisions")
            if revs:
                texts[p["title"]] = revs[0]["slots"]["main"]["content"]
        for orig, cur in mapping.items():
            if cur in texts:
                result[orig] = (cur, texts[cur])
    return result


def existing_articles(titles):
    """Subset of titles that are real articles with a Wikidata item (after
    redirects). Filters vandalism and red links out of squad lists."""
    ok = set()
    for i in range(0, len(titles), 50):
        chunk = titles[i:i + 50]
        data = get_json(WIKI_API, {
            "action": "query", "format": "json", "formatversion": "2",
            "prop": "pageprops", "ppprop": "wikibase_item",
            "redirects": "1", "titles": "|".join(chunk),
        })
        q = data.get("query", {})
        back = {t: t for t in chunk}
        for key in ("normalized", "redirects"):
            for m in q.get(key, []):
                for orig, cur in list(back.items()):
                    if cur == m["from"]:
                        back[orig] = m["to"]
        good = {p["title"] for p in q.get("pages", [])
                if not p.get("missing") and p.get("pageprops", {}).get("wikibase_item")}
        ok |= {orig for orig, cur in back.items() if cur in good}
    return ok


def german_labels(titles):
    """enwiki title → (Wikidata id, German label or None)."""
    out = {}
    for i in range(0, len(titles), 50):
        chunk = titles[i:i + 50]
        data = get_json(WIKIDATA_API, {
            "action": "wbgetentities", "format": "json", "sites": "enwiki",
            "titles": "|".join(chunk), "props": "labels|sitelinks",
            "languages": "de|en", "sitefilter": "enwiki",
        })
        for qid, ent in data.get("entities", {}).items():
            if not qid.startswith("Q"):
                continue
            title = ent.get("sitelinks", {}).get("enwiki", {}).get("title")
            labels = ent.get("labels", {})
            de = labels.get("de", {}).get("value")
            if title:
                out[title] = (qid, de)
    return out


# ------------------------------------------------------------------------ parsing

def season_string(today):
    start = today.year if today.month >= 7 else today.year - 1
    return f"{start}–{(start + 1) % 100:02d}"


def link_target_and_label(raw):
    """'[[Arsenal F.C.|Arsenal]]' → ('Arsenal F.C.', 'Arsenal')."""
    m = re.search(r"\[\[([^\]|#]+)(?:\|([^\]]+))?\]\]", raw)
    if not m:
        return None, None
    target = m.group(1).strip()
    label = re.sub(r"\{\{[^{}]*\}\}|<[^>]+>", " ", m.group(2) or target)
    return target, re.sub(r"\s+", " ", label).strip()


def league_teams(wikitext):
    """Teams from the season's sports table: '|name_ARS=[[Arsenal F.C.|Arsenal]]'."""
    teams, seen = [], set()
    for abbr, raw in re.findall(r"\|\s*name_(\w+)\s*=\s*([^\n|]*\[\[[^\]]+\]\][^\n]*)", wikitext):
        target, label = link_target_and_label(raw)
        if target and target not in seen:
            seen.add(target)
            teams.append({"abbr": abbr.upper()[:4], "title": target, "label": label})
    return teams


# Most specific first: "Current squad" beats a generic "Players" heading.
SQUAD_HEADINGS = [
    r"Current\s+squad", r"First[\s-]+team\s+squad", r"First[\s-]+team", r"Squad",
    r"Current\s+players", r"Players",
]


def fs_templates(text):
    """Yields the parameter strings of every {{Fs player ...}} template, with
    correct brace matching (names can contain nested templates)."""
    for m in re.finditer(r"\{\{\s*(?:[Ff]s|[Ff]ootball\s+squad)\s+player\b", text):
        depth, i = 0, m.start()
        while i < len(text) - 1:
            pair = text[i:i + 2]
            if pair == "{{":
                depth += 1; i += 2; continue
            if pair == "}}":
                depth -= 1; i += 2
                if depth == 0:
                    yield text[m.end():i - 2]
                    break
                continue
            i += 1


def param(body, key):
    """Value of a top-level template parameter (ignores pipes inside [[ ]] / {{ }})."""
    parts, depth, cur = [], 0, ""
    i = 0
    while i < len(body):
        two = body[i:i + 2]
        if two in ("[[", "{{"):
            depth += 1; cur += two; i += 2; continue
        if two in ("]]", "}}"):
            depth -= 1; cur += two; i += 2; continue
        if body[i] == "|" and depth == 0:
            parts.append(cur); cur = ""; i += 1; continue
        cur += body[i]; i += 1
    parts.append(cur)
    for p in parts:
        k, sep, v = p.partition("=")
        if sep and k.strip().lower() == key:
            return v.strip()
    return None


def player_from(body):
    raw = param(body, "name")
    if not raw:
        return None
    raw = re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>", "", raw, flags=re.S)
    # {{sortname|First|Last|Article}} → First Last
    sm = re.search(r"\{\{\s*sortname\s*\|([^|}]*)\|([^|}]*)(?:\|([^|}]*))?", raw, re.I)
    if sm:
        label = f"{sm.group(1).strip()} {sm.group(2).strip()}".strip()
        target = (sm.group(3) or "").strip() or label
    else:
        target, label = link_target_and_label(raw)
        if not target:
            return None  # unlinked names (no article) are skipped on purpose
    label = re.sub(r"\(.*?\)", "", label)
    label = re.sub(r"\s+", " ", label).strip(" '\"")
    if not label or len(label) > 40 or re.search(r"[<>{}\[\]=|]", label):
        return None
    return {"title": target, "name": label}


def squad_from(wikitext):
    """First-team squad: player templates between the most specific squad
    heading and the very next heading, so 'Out on loan', B teams and youth
    lists never leak in."""
    section = None
    for pattern in SQUAD_HEADINGS:
        m = re.search(r"^(={2,5})\s*" + pattern + r"\s*\1\s*$", wikitext, re.I | re.M)
        if m:
            rest = wikitext[m.end():]
            nxt = re.search(r"^={2,6}[^=\n].*={2,6}\s*$", rest, re.M)
            section = rest[: nxt.start()] if nxt else rest
            if "layer" in section:  # contains player templates
                break
            section = None
    if section is None:
        start = wikitext.find("{{Fs start")
        if start < 0:
            return []
        end = wikitext.find("{{Fs end", start)
        section = wikitext[start: end if end > 0 else None]
    players, seen = [], set()
    for body in fs_templates(section):
        p = player_from(body)
        if p and p["title"] not in seen:
            seen.add(p["title"])
            players.append(p)
    return players


PARTICLES = {"van", "von", "de", "der", "den", "da", "dos", "das", "di", "del", "della", "ter", "ten", "le", "la", "el", "al", "mac", "zu"}
KEEP_WHOLE_SUFFIX = {"jr", "jr.", "júnior", "junior", "filho", "neto", "sobrinho"}


def short_name(full):
    """How commentators say it: 'Harry Kane' → 'Kane', 'Virgil van Dijk' →
    'van Dijk', 'Pedri' → 'Pedri', 'Vinícius Júnior' → 'Vinícius Júnior'."""
    words = full.split()
    if len(words) <= 1:
        return full
    if words[-1].lower() in KEEP_WHOLE_SUFFIX:
        return full
    if len(words) == 2 and re.fullmatch(r"[A-Z][a-z]+-[a-z]+", words[1]) and len(words[0]) <= 5:
        return words[0]  # Korean order, family name first: "Kim Min-jae" → "Kim"
    i = len(words) - 1
    while i > 1 and words[i - 1].lower() in PARTICLES:
        i -= 1
    if words[i - 1].lower() in PARTICLES and i == 1:
        i = 0 if words[0].lower() in PARTICLES else 1
    return " ".join(words[i:])


# --------------------------------------------------------------------------- main

def load_previous():
    try:
        with open(OUT, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def load_exclusions():
    try:
        with open(EXCLUDE, encoding="utf-8") as f:
            return {l.strip().lower() for l in f if l.strip() and not l.lstrip().startswith("#")}
    except FileNotFoundError:
        return set()


def main():
    excluded = load_exclusions()
    today = dt.date.today()
    season = season_string(today)
    previous = load_previous()
    prev_teams = {t["id"]: t for lg in (previous or {}).get("leagues", []) for t in lg["teams"]}

    leagues_out, failures = [], []
    for lg in LEAGUES:
        title = lg["page"].format(season=season)
        print(f"{lg['name']}: {title}", file=sys.stderr)
        texts = page_wikitexts([title])
        season_text = texts[title][1] if title in texts else ""
        teams = league_teams(season_text)
        if len(teams) < MIN_TEAMS_PER_LEAGUE:
            # Some season articles transclude the table: {{2026–27 Bundesliga table}}
            for name in re.findall(r"\{\{\s*([^{}|\n]*\btable)\s*[|}]", season_text):
                tpl = f"Template:{name.strip()}"
                tpl_text = page_wikitexts([tpl]).get(tpl, ("", ""))[1]
                teams = league_teams(tpl_text)
                if len(teams) >= MIN_TEAMS_PER_LEAGUE:
                    break
        if len(teams) < MIN_TEAMS_PER_LEAGUE:
            # Season article not ready yet (early summer) → previous data stays.
            prev = next((l for l in (previous or {}).get("leagues", []) if l["id"] == lg["id"]), None)
            if prev:
                print(f"  only {len(teams)} teams found, keeping previous league", file=sys.stderr)
                leagues_out.append(prev)
                continue
            failures.append(f"{lg['name']}: {len(teams)} teams")
            continue

        club_texts = page_wikitexts([t["title"] for t in teams])
        resolved = {t["title"]: club_texts.get(t["title"], (t["title"], ""))[0] for t in teams}
        labels = german_labels(sorted(set(resolved.values())))

        squads = {t["title"]: squad_from(club_texts.get(t["title"], ("", ""))[1]) for t in teams}
        valid = existing_articles(sorted({p["title"] for sq in squads.values() for p in sq}))

        teams_out = []
        for t in teams:
            club_title = resolved[t["title"]]
            qid, de_label = labels.get(club_title, (None, None))
            team_id = qid or club_title
            squad = [p for p in squads[t["title"]] if p["title"] in valid
                     and p["name"].lower() not in excluded and p["title"].lower() not in excluded]
            if not (MIN_PLAYERS <= len(squad) <= MAX_PLAYERS):
                if team_id in prev_teams:
                    print(f"  {club_title}: {len(squad)} players → keeping previous", file=sys.stderr)
                    teams_out.append(prev_teams[team_id])
                else:
                    failures.append(f"{club_title}: {len(squad)} players")
                continue
            teams_out.append({
                "id": team_id,
                "name": de_label or t["label"],
                "short": t["abbr"],
                "players": [{"name": p["name"], "short": short_name(p["name"])} for p in squad],
            })
            print(f"  {de_label or t['label']}: {len(squad)}", file=sys.stderr)

        teams_out.sort(key=lambda x: x["name"].lower())
        leagues_out.append({k: lg[k] for k in ("id", "name", "country", "flag")} | {"teams": teams_out})

    total = sum(len(l["teams"]) for l in leagues_out)
    if failures:
        print("FAILURES:\n  " + "\n  ".join(failures), file=sys.stderr)
    if total < 80 or len(failures) > 8:
        print(f"Aborting: only {total} teams / {len(failures)} failures — file left untouched.", file=sys.stderr)
        return 1

    data = {
        "version": 1,
        "season": season,
        "updated": today.isoformat(),
        "attribution": "Kader: Wikipedia-Autoren, bearbeitet (nur Spielernamen), CC BY-SA 4.0 · Vereinsnamen: Wikidata (CC0)",
        "license": "CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/)",
        "leagues": leagues_out,
    }
    # Only rewrite when the content changed, so the date doesn't bump for nothing.
    if previous and {k: v for k, v in previous.items() if k != "updated"} == {k: v for k, v in data.items() if k != "updated"}:
        print("No changes.", file=sys.stderr)
        return 0
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print(f"Wrote {OUT}: {total} teams, {sum(len(t['players']) for l in leagues_out for t in l['teams'])} players", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
