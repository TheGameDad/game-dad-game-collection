"""Fill missing Steam scores and times to beat in games.json.

Runs in GitHub Actions. For each game missing a score or time to beat it:
  1. finds the game on the Steam store (search by title) and keeps its app id,
  2. works out the SteamDB-style rating from Steam's review totals,
  3. looks up the main-story time on HowLongToBeat.
Each game is looked up at most once every 30 days, so titles it can't match
don't get searched forever. Then it commits games.json back to the repo.
"""
import html as htmllib, json, math, re, subprocess, sys, time, datetime, urllib.parse, urllib.request

GAMES = "games.json"
MAX_PER_RUN = 80
MAX_APPID_PER_RUN = 250   # cheap lookups: just the Steam store id, for cover art
RETRY_DAYS = 30
TODAY = datetime.date.today().isoformat()
UA = {"User-Agent": "Mozilla/5.0 (game-collection-filler)"}
BROWSER = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
           "Accept-Language": "en-GB,en;q=0.9"}
STEAMY = (None, "", "SteamOS", "Steam Frame", "Epic Games", "PC", "Steam Deck", "Steam Machine")  # other platforms have no Steam page (Epic games are PC games, so Steam data fits)
JUNK = re.compile(r"soundtrack|\bost\b|\bdemo\b|playtest|season pass|\bdlc\b|artbook|dedicated server|\bsdk\b|wallpaper", re.I)


def norm(t):
    t = (t or "").lower().replace("&", " and ")
    t = re.sub(r"[™®©]", "", t)
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def get_json(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # rate limits, timeouts
            if i == tries - 1:
                print("  fetch failed", url, e)
                return None
            time.sleep(3 * (i + 1))


ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10", "zero": "0"}
FILLER = {"the", "a", "an", "edition", "goty", "game", "of", "year", "directors", "cut", "definitive", "deluxe", "complete",
          "remaster", "enhanced", "hd", "standard", "ultimate", "retail", "single", "player", "special", "steam"}


def mtoks(t):
    t = (t or "").lower()
    t = re.sub(r"[™®©'’]", "", t).replace("<3", " ").replace("&", " and ").replace("colour", "color")
    w = [ROMAN.get(x, x) for x in re.sub(r"[^a-z0-9]+", " ", t).split()]
    return [x for x in w if x not in FILLER]


def lev(a, b):
    if a == b:
        return 0
    p = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        c = [i]
        for j, cb in enumerate(b, 1):
            c.append(min(p[j] + 1, c[j - 1] + 1, p[j - 1] + (ca != cb)))
        p = c
    return p[-1]


def lr(a, b):
    return 1 - lev(a, b) / max(len(a), len(b), 1)


def tok_eq(x, y):
    return x == y or (len(x) > 3 and len(y) > 3 and lr(x, y) >= 0.8)


def store_match(a_title, b_title):
    """Stricter than match_score: the store is full of near-namesakes (LEGO Batman vs LEGO Batman: Legacy...)."""
    A, B = mtoks(a_title), mtoks(b_title)
    if not A or not B:
        return 0
    ca, cb = "".join(A), "".join(B)
    if ca == cb:
        return 1
    dg = lambda X: ",".join(x for x in X if x.isdigit() and x != "1")
    if dg(A) != dg(B):
        return 0
    s = lr(ca, cb) if min(len(ca), len(cb)) >= 6 else 0
    found = sum(1 for x in A if any(tok_eq(x, y) for y in B))
    used = sum(1 for y in B if any(tok_eq(x, y) for x in A))
    if found == len(A) and used / len(B) >= 0.75:
        s = max(s, 0.85)
    return s


def match_score(a_title, b_title):
    """How sure we are two titles are the same game, 0..1 (same rules as the site)."""
    A, B = mtoks(a_title), mtoks(b_title)
    if not A or not B:
        return 0
    ca, cb = "".join(A), "".join(B)
    if ca == cb:
        return 1
    s = lr(ca, cb)
    found = sum(1 for x in A if any(tok_eq(x, y) for y in B))
    used = sum(1 for y in B if any(tok_eq(x, y) for x in A))
    c, c2 = found / len(A), used / len(B)
    tt = 0.6 * c + 0.4 * c2
    if c == 1 and all(tok_eq(A[i], y) for i, y in enumerate(B[:len(A)])):
        tt = max(tt, 0.9)
    s = max(s, tt)
    dg = lambda X: ",".join(x for x in X if x.isdigit() and x != "1")
    if dg(A) != dg(B):
        s -= 0.3
    return max(0, min(1, s))


def title_variants(title):
    """The title as typed, then tidied: shop tags, edition names and the like taken off."""
    t = title
    out = [t]
    t = re.sub(r"\((?:beta|post launch|prc-restricted|tier \d+|new \d{4}|\d{4})\)", " ", t, flags=re.I)
    t = re.sub(r"\b(?:retail|single player)\b", " ", t, flags=re.I)
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\s?[-:–]\s(?:the\s)?[\w' ]*\b(?:edition|collection)$", "", t, flags=re.I)
    t = re.sub(r"\b(?:goty|game of the year|standard|deluxe|definitive|difinitive|enhanced|special|ultimate)\b(?:\s+edition)?", " ", t, flags=re.I)
    t = re.sub(r":\s*\d+\s*cp\b", "", t, flags=re.I)
    t = re.sub(r"\s*/.*$", "", t)            # "OKAMI HD / 大神 絶景版"
    t = t.replace("Starwars", "Star Wars").replace("Arkam", "Arkham").replace("Rougelike", "Roguelike")
    t = re.sub(r"\s+", " ", t).strip(" -:")
    if t and t != title:
        out.append(t)
    plain = re.sub(r"\s+", " ", re.sub(r"[:\-–—™®]", " ", t or title)).strip()   # "Star Wars: Jedi Knight - Jedi Academy" -> no punctuation
    if plain and plain not in out and plain != title:
        out.append(plain)
    return out


def steam_find(title):
    best = None
    for v in title_variants(title):
        hit = _steam_find(v)
        if hit and hit.get("_score", 0) >= 0.999:
            return hit
        if hit and (not best or hit["_score"] > best["_score"]):
            best = hit
    return best


def _steam_find(title):
    q = urllib.parse.quote(title)
    data = get_json(f"https://store.steampowered.com/api/storesearch/?term={q}&cc=GB&l=english")
    if not (data or {}).get("items"):   # Steam sometimes answers empty when busy: one slower retry
        time.sleep(5)
        data = get_json(f"https://store.steampowered.com/api/storesearch/?term={q}&cc=GB&l=english")
    items = [i for i in (data or {}).get("items", []) if i.get("type") == "app"]
    if not items:
        return None
    want = norm(title)
    for i in items:
        if norm(i["name"]) == want:
            return {**i, "_score": 1}
    clean = [i for i in items if not JUNK.search(i["name"]) or JUNK.search(title)]
    scored = sorted(((store_match(title, i["name"]), n, i) for n, i in enumerate(clean)), key=lambda x: (-x[0], x[1]))
    if scored and scored[0][0] >= 0.85:
        return {**scored[0][2], "_score": scored[0][0]}
    return None


def steam_type(appid):
    d = get_json(f"https://store.steampowered.com/api/appdetails?appids={appid}&filters=basic")
    try:
        return d[str(appid)]["data"]["type"]
    except Exception:
        return None


def steam_rating(appid):
    # Steam's store API gives the review count and the whole-number % positive
    q = json.dumps({"ids": [{"appid": appid}], "context": {"language": "english", "country_code": "GB"},
                    "data_request": {"include_reviews": True}})
    d = get_json("https://api.steampowered.com/IStoreBrowseService/GetItems/v1/?input_json=" + urllib.parse.quote(q))
    try:
        rv = d["response"]["store_items"][0]["reviews"]["summary_filtered"]
        total, pct = rv["review_count"], rv["percent_positive"]
    except Exception:
        return None
    if not total:
        return None
    avg = pct / 100
    score = avg - (avg - 0.5) * 2 ** (-math.log10(total + 1))  # SteamDB rating formula
    return round(score * 100, 2)


def steam_covers(appids):
    """Portrait library art (600x900) for up to 50 apps per call."""
    out = {}
    for i in range(0, len(appids), 50):
        chunk = appids[i:i + 50]
        q = json.dumps({"ids": [{"appid": a} for a in chunk], "context": {"language": "english", "country_code": "GB"},
                        "data_request": {"include_assets": True}})
        d = get_json("https://api.steampowered.com/IStoreBrowseService/GetItems/v1/?input_json=" + urllib.parse.quote(q))
        for it in ((d or {}).get("response") or {}).get("store_items", []):
            a = it.get("assets") or {}
            fmt, cap = a.get("asset_url_format"), a.get("library_capsule") or a.get("library_capsule_2x")
            if fmt and cap:
                out[it.get("appid") or it.get("id")] = "https://shared.akamai.steamstatic.com/store_item_assets/" + fmt.replace("${FILENAME}", cap)
        time.sleep(1)
    return out


_hltb = None
_hltb_cache = {}
def url_ok(url):
    try:
        req = urllib.request.Request(url, headers=UA, method="HEAD")
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status == 200
    except Exception:
        return False


def hltb_hours(title):
    return hltb_info(title)[0]


def hltb_info(title):
    """(main story hours, box art url) from HowLongToBeat."""
    if title in _hltb_cache:
        return _hltb_cache[title]
    _hltb_cache[title] = r = _hltb_info(title)
    return r


def _hltb_info(title):
    for v in title_variants(title):
        r = _hltb_one(v)
        if r[0] or r[1]:
            return r
    return None, None


def _hltb_one(title):
    global _hltb
    try:
        if _hltb is None:
            from howlongtobeatpy import HowLongToBeat
            _hltb = HowLongToBeat()
        try:   # "DAEMON X MACHINA" should still match "Daemon X Machina"
            res = _hltb.search(title, similarity_case_sensitive=False) or []
        except TypeError:
            res = _hltb.search(title) or []
    except Exception as e:
        print("  hltb failed", e)
        return None, None
    if not res:
        return None, None
    best = max(res, key=lambda r: r.similarity)
    if best.similarity < 0.6:
        return None, None
    h = best.main_story or best.main_extra or best.completionist
    img = getattr(best, "game_image_url", None)
    if img and not img.startswith("https://"):
        img = None
    return (round(h * 2) / 2 if h else None), img


def get_text(url, tries=2):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=BROWSER)
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if i == tries - 1:
                print("  fetch failed", url, e)
        except Exception as e:
            if i == tries - 1:
                print("  fetch failed", url, e)
        time.sleep(3 * (i + 1))
    return None


def mc_slug(t):
    t = re.sub(r"[™®©'’.]", "", (t or "").lower()).replace("&", "and")
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def metacritic(title, platform_slug="nintendo-switch"):
    """Metascore (0-100) from the game's Metacritic page, or None."""
    slugs = [mc_slug(title)]
    # only drop an edition suffix like " - Nintendo Switch 2"; cutting at a colon
    # can land on a different game ("The Legend of Zelda" is the NES original)
    short = re.split(r"\s[\-–]\s", title)[0]
    if short != title:
        slugs.append(mc_slug(short))
    for slug in dict.fromkeys(slugs):
        for url in (f"https://www.metacritic.com/game/{slug}/?platform={platform_slug}", f"https://www.metacritic.com/game/{slug}/"):
            page = get_text(url)
            if not page:
                continue
            for block in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', page, re.S):
                try:
                    d = json.loads(htmllib.unescape(block))
                except Exception:
                    continue
                for item in (d if isinstance(d, list) else [d]):
                    r = (item or {}).get("aggregateRating") or {}
                    v = r.get("ratingValue")
                    if v is not None:
                        try:
                            v = float(v)
                        except ValueError:
                            continue
                        if v <= 10:   # user score scale, not the metascore
                            continue
                        return int(round(v))
            break  # page exists but has no metascore yet
    return None


def needs(g):
    if g.get("fetch"):   # someone pressed Fetch on the site: look it up now
        return True
    missing = g.get("score") is None or not g.get("ttb") or g.get("ttb") == g.get("score")
    if g.get("platform") not in STEAMY:
        missing = missing or not g.get("cover")
    if not missing:
        return False
    last = (g.get("lookup") or {}).get("date")
    if last:
        days = (datetime.date.today() - datetime.date.fromisoformat(last)).days
        if days < RETRY_DAYS:
            return False
    return True


def recent(d):
    return bool(d) and (datetime.date.today() - datetime.date.fromisoformat(d)).days < RETRY_DAYS


def lookup_other(g):
    """Switch and other consoles: Metacritic score, HowLongToBeat time and box art."""
    upd = {}
    if g.get("score") is None:
        sc = metacritic(g["title"])
        if sc is not None:
            upd["score"] = sc
            upd["scoreSrc"] = "metacritic"
    h, img = hltb_info(g["title"])
    if h and (not g.get("ttb") or g.get("ttb") == g.get("score")):
        upd["ttb"] = h
    if img and not g.get("cover"):
        upd["cover"] = img
    upd["lookup"] = {**(g.get("lookup") or {}), "date": TODAY, "mc": "score" in upd, "hltb": bool(h)}
    return upd


def lookup(g):
    if g.get("platform") not in STEAMY:
        return lookup_other(g)
    upd = {}
    appid = g.get("appid")
    if not appid:
        hit = steam_find(g["title"])
        if hit:
            appid = hit["id"]
            upd["appid"] = appid
            if steam_type(appid) == "dlc":
                upd["dlc"] = True
    if appid and g.get("score") is None:
        sc = steam_rating(appid)
        if sc is not None:
            upd["score"] = sc
    if not g.get("ttb") or g.get("ttb") == g.get("score"):
        h = hltb_hours(g["title"])
        if not h and appid:   # try Steam's own name ("TMNT" -> "Teenage Mutant Ninja Turtles: ...")
            nm = steam_names([appid]).get(appid)
            if nm and norm(nm) != norm(g["title"]):
                h = hltb_hours(nm)
        if h:
            upd["ttb"] = h
    upd["lookup"] = {**(g.get("lookup") or {}), "date": TODAY, "steam": bool(appid), "hltb": "ttb" in upd}
    if "appid" in upd:
        upd["lookup"].pop("chk", None)   # a new match gets the audit too (an old check was for a different id)
    return upd


def write(games):
    with open(GAMES, "w", encoding="utf-8") as f:
        f.write("[\n" + ",\n".join(json.dumps(g, ensure_ascii=False, separators=(",", ":")) for g in games) + "\n]\n")


def apply(updates):
    games = json.load(open(GAMES, encoding="utf-8"))
    for g in games:
        u = updates.get(str(g.get("id")))
        if u:
            # never overwrite something typed in by hand since we looked
            for k, v in u.items():
                if k == "scoreSrc" and "score" in u and g.get("score") != u["score"]:
                    continue
                if k == "dlc" and g.get("notDlc"):
                    continue   # James confirmed it's a full game
                if v is None and k in ("appid", "cover", "dlc", "fetch"):
                    g.pop(k, None)   # audit found a wrong Steam match
                    continue
                if k in ("score", "ttb", "cover") and g.get(k) not in (None, 0, "") and not (k == "ttb" and g.get("ttb") == g.get("score")):
                    continue
                g[k] = v
    write(games)


def git(*a):
    return subprocess.run(["git", *a], capture_output=True, text=True)


def steam_names(appids):
    out = {}
    for i in range(0, len(appids), 50):
        q = json.dumps({"ids": [{"appid": a} for a in appids[i:i + 50]], "context": {"language": "english", "country_code": "GB"}, "data_request": {}})
        d = get_json("https://api.steampowered.com/IStoreBrowseService/GetItems/v1/?input_json=" + urllib.parse.quote(q))
        for it in ((d or {}).get("response") or {}).get("store_items", []):
            if it.get("name"):
                out[it.get("appid") or it.get("id")] = it["name"]
        time.sleep(1)
    return out


def looks_wrong(title, store_name):
    best = max(title_variants(title), key=lambda v: store_match(v, store_name))
    sm = store_match(best, store_name)
    if sm >= 0.85:
        return False
    if sm < 0.5:
        return True
    A, B = mtoks(best), mtoks(store_name)
    used = sum(1 for y in B if any(tok_eq(x, y) for x in A)) / max(len(B), 1)
    return not A or not B or A[0] != B[0] or used < 0.5


def audit(games, updates):
    """Once per game: check its Steam id really is that game; drop ids (and Steam covers) that point elsewhere."""
    todo = [g for g in games if g.get("appid") and not (g.get("lookup") or {}).get("chk")]
    if not todo:
        return
    names = steam_names(sorted({g["appid"] for g in todo}))
    bad = 0
    for g in todo:
        u = updates.setdefault(str(g["id"]), {})
        lk = {**(g.get("lookup") or {}), **(u.get("lookup") or {}), "chk": TODAY}
        nm = names.get(g["appid"])
        if nm and looks_wrong(g["title"], nm):
            print(f"  wrong Steam match: {g['title']!r} was {nm!r}")
            bad += 1
            u["appid"] = None
            u["dlc"] = None
            if "steamstatic" in (g.get("cover") or ""):
                u["cover"] = None
            lk.pop("art", None)
        u["lookup"] = lk
    print(f"checked {len(todo)} Steam ids, {bad} wrong")


def main():
    games = json.load(open(GAMES, encoding="utf-8"))
    updates = {}
    audit(games, updates)
    games = [{**g, **{k: v for k, v in (updates.get(str(g["id"])) or {}).items() if k in ("appid", "cover", "dlc", "lookup")}} for g in games]
    todo = sorted((g for g in games if needs(g)), key=lambda g: not g.get("fetch"))[:MAX_PER_RUN]
    print(f"{len(todo)} games to look up")
    for g in todo:
        print("-", g["title"])
        updates[str(g["id"])] = lookup(g)
        time.sleep(1.2)
    # find Steam ids for everything else (needed for cover art)
    ids_todo = [g for g in games if not g.get("appid") and str(g["id"]) not in updates and g.get("platform") in STEAMY
                and not recent((g.get("lookup") or {}).get("app"))][:MAX_APPID_PER_RUN]
    print(f"{len(ids_todo)} games to find on Steam")
    for g in ids_todo:
        hit = steam_find(g["title"])
        u = {"lookup": {**(g.get("lookup") or {}), "app": TODAY}}
        if hit:
            u["appid"] = hit["id"]
            if steam_type(hit["id"]) == "dlc":
                u["dlc"] = True
        updates[str(g["id"])] = u
        time.sleep(0.6)
    # cover art for every game with a Steam id and no cover yet
    want = {}
    for g in games:
        aid = g.get("appid") or (updates.get(str(g["id"])) or {}).get("appid")
        if aid and not g.get("cover") and not recent((g.get("lookup") or {}).get("cover")):
            want[str(g["id"])] = aid
    print(f"{len(want)} covers to fetch")
    covers = steam_covers(sorted(set(want.values())))
    for gid, aid in want.items():
        u = updates.setdefault(gid, {})
        if aid in covers:
            u["cover"] = covers[aid]
        else:
            base_lookup = u.get("lookup") or next((g.get("lookup") for g in games if str(g["id"]) == gid), None) or {}
            u["lookup"] = {**base_lookup, "cover": TODAY}
    # last resort for art: HowLongToBeat's box art for games Steam couldn't give a cover for
    MAX_ART = 150
    art = [g for g in games if not g.get("cover") and not (updates.get(str(g["id"])) or {}).get("cover")
           and g.get("platform") in STEAMY and not recent((g.get("lookup") or {}).get("art"))][:MAX_ART]
    print(f"{len(art)} games to find box art for on HowLongToBeat")
    for g in art:
        u = updates.setdefault(str(g["id"]), {})
        if u.get("cover"):
            continue
        h, img = hltb_info(g["title"])
        base_lookup = u.get("lookup") or g.get("lookup") or {}
        u["lookup"] = {**base_lookup, "art": TODAY}
        if img:
            u["cover"] = img
        if h and (not g.get("ttb") or g.get("ttb") == g.get("score")):
            u["ttb"] = h
        time.sleep(0.8)
    # rescue pass: any game still without art (any platform) gets a Steam store match, Steam's landscape header, or HLTB art
    RESCUE_DAYS = 7
    def has_cover(g):
        return g.get("cover") or (updates.get(str(g["id"])) or {}).get("cover")
    missing = [g for g in games if not has_cover(g)
               and not (datetime.date.today() - datetime.date.fromisoformat((g.get("lookup") or {}).get("rescue", "2000-01-01"))).days < RESCUE_DAYS][:60]
    print(f"{len(missing)} games still without art: rescue pass")
    for g in missing:
        u = updates.setdefault(str(g["id"]), {})
        base_lookup = u.get("lookup") or g.get("lookup") or {}
        u["lookup"] = {**base_lookup, "rescue": TODAY}
        aid = g.get("appid") or u.get("appid")
        if not aid:
            hit = steam_find(g["title"])   # e.g. Amazon/EA/Ubisoft copies of games that are also on Steam
            if hit and hit.get("_score", 0) >= 0.9:
                aid = hit["id"]
        if aid:
            got = steam_covers([aid]).get(aid)
            for cand in (got, f"https://cdn.akamai.steamstatic.com/steam/apps/{aid}/library_600x900.jpg",
                         f"https://cdn.akamai.steamstatic.com/steam/apps/{aid}/header.jpg"):
                if cand and url_ok(cand):
                    u["cover"] = cand
                    break
        if not u.get("cover"):
            _, img = hltb_info(g["title"])
            if img:
                u["cover"] = img
        print("  rescue:", g["title"], "->", u.get("cover") or "nothing found")
        time.sleep(0.8)
    for g in games:   # Fetch requests are done once this run has tried everything
        if g.get("fetch"):
            updates.setdefault(str(g["id"]), {})["fetch"] = None
    if not updates:
        return
    filled = sum(1 for u in updates.values() if "score" in u or "ttb" in u or "cover" in u or "appid" in u)
    for attempt in range(8):
        apply(updates)
        git("add", GAMES)
        if git("diff", "--cached", "--quiet").returncode == 0:
            print("nothing changed")
            return
        git("-c", "user.name=game-collection-bot", "-c", "user.email=actions@users.noreply.github.com",
            "commit", "-m", f"Auto-fill details for {filled} of {len(updates)} games")
        if git("push").returncode == 0:
            print("pushed")
            return
        print("push raced with an edit, retrying")
        git("fetch", "origin", "main")
        git("reset", "--hard", "origin/main")
        time.sleep(min(30, 5 * 2 ** attempt))
    # The site was saving lots of edits at once. Not an error: the next run (every push, or the
    # 6-hourly schedule) looks these games up again, so finish quietly instead of emailing a failure.
    print("could not push after retries; the next run will pick these up")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        from howlongtobeatpy import HowLongToBeat
        for t in ["Starwars Jedi: The Fallen Order", "LEGO - The Hobbit", "Empyrion - Galactic Survival", "TMNT: Shredder's Revenge", "Guardians of Middle-earth", "Mass Effect Collection", "Broken Sword 1 - Shadow of the Templars: Director's Cut", "Donkey Kong Bonanza", "SilkSong"]:
            for v in title_variants(t):
                d = get_json(f"https://store.steampowered.com/api/storesearch/?term={urllib.parse.quote(v)}&cc=GB&l=english")
                print("DBG", repr(v), "steam:", [(i["name"], i.get("type"), round(match_score(v, i["name"]), 2)) for i in (d or {}).get("items", [])[:5]])
                try:
                    res = HowLongToBeat().search(v) or []
                    print("DBG", repr(v), "hltb:", [(r.game_name, round(r.similarity, 2)) for r in res[:5]])
                except Exception as e:
                    print("DBG hltb error", e)
        for t in ["Batman: Arkham City GOTY", "Batman Arkam Knight", "Binding of Isaac: Rebirth", "LEGO Batman Retail", "Starwars Jedi: The Fallen Order",
                  "Marvel's Avengers - The Difinitive Edition", "(NEW 2025) Shadow Gambit: The Cursed Crew", "OKAMI HD / 大神 絶景版", "Pacific Drive: 4 CP", "Hue"]:
            hit = steam_find(t)
            print("FIND", t, "->", hit and (hit["name"], hit["id"], round(hit["_score"], 2)), "| hltb:", hltb_info(t))
        for t in ["The Legend of Zelda: Tears of the Kingdom", "Super Mario Odyssey", "Metroid Dread", "Animal Crossing: New Horizons", "Pikmin 4"]:
            print("SWITCH", t, "-> metacritic:", metacritic(t), "hltb:", hltb_info(t))
        for t in ["Stardew Valley", "Trepang2", "Sea of Stars: Sunset Edition", "Dead Cells: The Bad Seed"]:
            hit = steam_find(t)
            aid = hit and hit["id"]
            print(t, "->", hit and hit["name"], aid, "type:", aid and steam_type(aid), "score:", aid and steam_rating(aid), "hltb:", hltb_hours(t), "cover:", aid and steam_covers([aid]))
    else:
        main()
