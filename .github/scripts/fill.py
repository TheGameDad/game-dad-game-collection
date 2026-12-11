"""Fill missing Steam scores and times to beat in games.json.

Runs in GitHub Actions. For each game missing a score or time to beat it:
  1. finds the game on the Steam store (search by title) and keeps its app id,
  2. works out the SteamDB-style rating from Steam's review totals,
  3. looks up the main-story time on HowLongToBeat.
Each game is looked up at most once every 30 days, so titles it can't match
don't get searched forever. Then it commits games.json back to the repo.
"""
import json, math, re, subprocess, sys, time, datetime, urllib.parse, urllib.request

GAMES = "games.json"
MAX_PER_RUN = 80
RETRY_DAYS = 30
TODAY = datetime.date.today().isoformat()
UA = {"User-Agent": "Mozilla/5.0 (game-collection-filler)"}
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


def steam_find(title):
    q = urllib.parse.quote(title)
    data = get_json(f"https://store.steampowered.com/api/storesearch/?term={q}&cc=GB&l=english")
    items = [i for i in (data or {}).get("items", []) if i.get("type") == "app"]
    if not items:
        return None
    want = norm(title)
    for i in items:
        if norm(i["name"]) == want:
            return i
    clean = [i for i in items if not JUNK.search(i["name"])]
    if clean and (norm(clean[0]["name"]).startswith(want) or want.startswith(norm(clean[0]["name"]))):
        return clean[0]
    return clean[0] if clean and len(items) == 1 else None


def steam_type(appid):
    d = get_json(f"https://store.steampowered.com/api/appdetails?appids={appid}&filters=basic")
    try:
        return d[str(appid)]["data"]["type"]
    except Exception:
        return None


def steam_rating(appid):
    d = get_json(f"https://store.steampowered.com/appreviews/{appid}?json=1&language=all&purchase_type=all&num_per_page=0")
    try:
        s = d["query_summary"]
        total, pos = s["total_reviews"], s["total_positive"]
    except Exception:
        return None
    if not total:
        return None
    avg = pos / total
    score = avg - (avg - 0.5) * 2 ** (-math.log10(total + 1))  # SteamDB rating formula
    return round(score * 100, 2)


_hltb = None
def hltb_hours(title):
    global _hltb
    try:
        if _hltb is None:
            from howlongtobeatpy import HowLongToBeat
            _hltb = HowLongToBeat()
        res = _hltb.search(title) or []
    except Exception as e:
        print("  hltb failed", e)
        return None
    if not res:
        return None
    best = max(res, key=lambda r: r.similarity)
    if best.similarity < 0.6:
        return None
    h = best.main_story or best.main_extra or best.completionist
    return round(h * 2) / 2 if h else None


def needs(g):
    if g.get("platform") == "Switch":
        return False
    missing = g.get("score") is None or not g.get("ttb") or g.get("ttb") == g.get("score")
    if not missing:
        return False
    last = (g.get("lookup") or {}).get("date")
    if last:
        days = (datetime.date.today() - datetime.date.fromisoformat(last)).days
        if days < RETRY_DAYS:
            return False
    return True


def lookup(g):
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
        if h:
            upd["ttb"] = h
    upd["lookup"] = {"date": TODAY, "steam": bool(appid), "hltb": "ttb" in upd}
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
                if k in ("score", "ttb") and g.get(k) not in (None, 0) and not (k == "ttb" and g.get("ttb") == g.get("score")):
                    continue
                g[k] = v
    write(games)


def git(*a):
    return subprocess.run(["git", *a], capture_output=True, text=True)


def main():
    games = json.load(open(GAMES, encoding="utf-8"))
    todo = [g for g in games if needs(g)][:MAX_PER_RUN]
    print(f"{len(todo)} games to look up")
    updates = {}
    for g in todo:
        print("-", g["title"])
        updates[str(g["id"])] = lookup(g)
        time.sleep(1.2)
    if not updates:
        return
    filled = sum(1 for u in updates.values() if "score" in u or "ttb" in u)
    for attempt in range(4):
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
        time.sleep(5)
    sys.exit("could not push after retries")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        tests = [
            ("browse", "https://api.steampowered.com/IStoreBrowseService/GetItems/v1/?input_json=" + urllib.parse.quote(json.dumps({"ids": [{"appid": 413150}], "context": {"language": "english", "country_code": "GB"}, "data_request": {"include_reviews": True}}))),
            ("page", "https://store.steampowered.com/app/413150/?l=english"),
        ]
        for name, u in tests:
            try:
                req = urllib.request.Request(u, headers={**UA, "Cookie": "birthtime=0; wants_mature_content=1; lastagecheckage=1-January-1980; Steam_Language=english"})
                with urllib.request.urlopen(req, timeout=20) as r:
                    body = r.read().decode("utf-8", "replace")
                    print("RAW", name, r.status, r.geturl())
                    if name == "browse":
                        print("RAW", body[:600])
                    else:
                        for m in re.findall(r'data-tooltip-html="([^"]*user reviews[^"]*)"', body)[:3]:
                            print("RAW tip", m)
            except Exception as e:
                print("RAW ERR", name, e)
        for t in ["Stardew Valley", "Trepang2", "Sea of Stars: Sunset Edition", "Dead Cells: The Bad Seed"]:
            hit = steam_find(t)
            aid = hit and hit["id"]
            print(t, "->", hit and hit["name"], aid, "type:", aid and steam_type(aid), "score:", aid and steam_rating(aid), "hltb:", hltb_hours(t))
    else:
        main()
