"""Builds data/guides.json: target 4pc sets and artifact main stats per character, read from KQM quick guides.

Runs daily on GitHub Actions. Only the numbers/names are stored, never KQM's text. One request for KQM's front page
("What's New" list) tells which guides changed; only those (and guides we don't have yet) are downloaded.
Usage: python scripts/update.py [--full]
"""
import datetime as dt
import difflib
import html
import json
import pathlib
import re
import sys
import time

import requests

OUT = pathlib.Path(__file__).resolve().parent.parent / "data" / "guides.json"
H = {"User-Agent": "artifact-rater-data/1.0 (daily update, ~1 request/s)"}
STORE = "https://raw.githubusercontent.com/EnkaNetwork/API-docs/master/store/gi/"
FULL_EVERY_DAYS = 30


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def get(url, **kw):
    r = requests.get(url, headers=H, timeout=40, **kw)
    r.raise_for_status()
    return r.text


def lines_of(page):
    t = re.sub(r"<script.*?</script>|<style.*?</style>", "", page, flags=re.S)
    t = re.sub(r"<[^>]+>", "\n", t)
    return [html.unescape(l).replace("’", "'").strip() for l in t.split("\n") if l.strip()]


def game_names():
    avatars, locs = json.loads(get(STORE + "avatars.json")), json.loads(get(STORE + "locs.json"))["en"]
    chars = sorted({locs[str(a["NameTextMapHash"])] for a in avatars.values() if locs.get(str(a.get("NameTextMapHash")))
                    and a.get("SideIconName")})
    relics = json.loads(get(STORE + "relics.json"))
    five = {str(i["SetId"]) for i in relics["Items"].values() if i.get("Rarity") == 5}
    sets = sorted({locs[str(s["Name"])] for sid, s in relics["Sets"].items() if sid in five and locs.get(str(s["Name"]))})
    return chars, sets


def guide_slugs():
    xml = get("https://keqingmains.com/wp-sitemap-posts-quick-guides-1.xml")
    return {m.group(1): m.group(0) for m in re.finditer(r"https://keqingmains\.com/q/([a-z0-9-]+)-quickguide/", xml)}


def find_slug(name, slugs):
    cands = [re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"), norm(name)] + [w.lower() for w in re.split(r"\W+", name) if len(w) > 2]
    for c in cands:
        if c in slugs:
            return c
    m = difflib.get_close_matches(norm(name), [s.replace("-", "") for s in slugs], n=1, cutoff=0.9)
    return next((s for s in slugs if s.replace("-", "") == m[0]), None) if m else None


def whats_new():
    """Names whose Quick Guide carries an UPDATE badge on KQM's front page."""
    L = lines_of(get("https://keqingmains.com/"))
    return {re.sub(r" Quick Guide$", "", a) for a, b in zip(L, L[1:]) if a.endswith(" Quick Guide") and b == "UPDATE"}


SANE = {"sands": {"atk_", "hp_", "def_", "em", "er"}, "goblet": {"atk_", "hp_", "def_", "em", "elem", "phys"},
        "circlet": {"atk_", "hp_", "def_", "em", "cr", "cd", "heal"}}


def stat_key(tok):
    t = tok.lower()
    if "heal" in t: return "heal"
    if "dmg" in t and "crit" not in t: return "phys" if "phys" in t else "elem"
    if "crit rate" in t: return "cr"
    if "crit dmg" in t: return "cd"
    if "crit" in t: return "cr"
    if "mastery" in t or re.fullmatch(r"em\W*", t): return "em"
    if "recharge" in t or re.fullmatch(r"er\W*%?", t): return "er"
    if "atk" in t: return "atk_"
    if "hp" in t: return "hp_"
    if "def" in t: return "def_"
    return None


def parse_mains(L):
    """First 'Artifact Stats' table (sands, goblet, circlet rows) of the page, e.g. {'sands': ['atk_','em'], ...}."""
    for i, l in enumerate(L):
        if l == "Artifact Stats" and L[i + 1:i + 4] == ["Sands", "Goblet", "Circlet"]:
            rows = L[i + 4:i + 7]
            if len(rows) < 3 or any(r.startswith("Stat Priority") for r in rows):
                continue
            out = {}
            for slot, row in zip(("sands", "goblet", "circlet"), rows):
                keys = []
                for tok in re.split(r"\s*/\s*|\s*\|\s*|\s+or\s+|\s*[>≥]\s*", re.sub(r"\(.*?\)|[*¹²]", "", row)):
                    k = stat_key(tok)
                    if k in SANE[slot] and k not in keys:
                        keys.append(k)
                if keys:
                    out[slot] = keys
            return out if len(out) == 3 else None
    return None


def resolve_set(text, names):
    t = re.sub(r"\(.*?\)", "", text).strip(" .:,")
    n = norm(t)
    if n in names:
        return names[n]
    sub = [k for k in names if n and (n in k or k in n)]
    if len(sub) == 1:
        return names[sub[0]]
    m = difflib.get_close_matches(n, list(names), n=1, cutoff=0.88)
    return names[m[0]] if m else None


def parse_sets(L, names):
    heads = [i for i, l in enumerate(L) if l.startswith("Artifact Sets") and i + 1 < len(L) and L[i + 1] != "Weapons"]
    if not heads:
        return []
    out = []
    for l in L[heads[-1] + 1:heads[-1] + 60]:
        if l.startswith("Weapons") or l == "Teams":
            break
        for part in re.split(r"\s*/\s*|,\s*(?=4pc)|\s+and\s+(?=4pc)", l):
            m = re.match(r"4pc\s+(.+)", part)
            if m:
                r = resolve_set(m.group(1), names) if len(m.group(1)) <= 70 else None
            elif len(part) <= 60 and not part.lower().startswith(("any ", "2pc", "mixed")):
                r = resolve_set(part, names) if difflib.get_close_matches(norm(re.sub(r"\(.*?\)", "", part)), list(names), n=1, cutoff=0.88) else None
            else:
                r = None
            if r and r not in out:
                out.append(r)
    return out[:6]


def main():
    old = json.loads(OUT.read_text(encoding="utf8")) if OUT.exists() else {"chars": {}}
    now = dt.datetime.now(dt.timezone.utc)
    last_full = dt.datetime.fromisoformat(old["full_refresh"]) if old.get("full_refresh") else None
    full = "--full" in sys.argv or not last_full or (now - last_full).days >= FULL_EVERY_DAYS
    chars, set_names = game_names()
    slugs = guide_slugs()
    changed = {norm(n) for n in whats_new()}
    names = {norm(s): s for s in set_names}
    todo = [c for c in chars if find_slug(c, slugs) and (full or c not in old["chars"] or norm(c) in changed)]
    print(f"{len(chars)} characters, {len(slugs)} guides, full={full}, {len(todo)} to fetch")
    new = dict(old["chars"])
    for c in todo:
        try:
            L = lines_of(get(slugs[find_slug(c, slugs)]))
        except Exception as e:
            print("skip", c, e)
            continue
        entry = {"sets": parse_sets(L, names), "mains": parse_mains(L)}
        if entry["sets"] or entry["mains"]:  # nothing sane parsed: keep what we had
            new[c] = {k: v for k, v in entry.items() if v}
        else:
            print("nothing parsed for", c)
        time.sleep(1)
    if len(new) < 0.6 * len(old["chars"]):  # a layout change must not wipe the file
        sys.exit("parse looks broken, keeping the old file")
    doc = {"version": 1, "updated": now.isoformat(timespec="seconds"),
           "full_refresh": now.isoformat(timespec="seconds") if full else old.get("full_refresh"), "chars": dict(sorted(new.items()))}
    if doc["chars"] != old["chars"] or full:
        OUT.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf8")
        print("written", len(new), "characters")
    else:
        print("no changes")


if __name__ == "__main__":
    main()
