"""Add games from purchase receipts to games.json.

Used by the monthly email scan (see .github/purchases/INSTRUCTIONS.md). The scan
reads receipts and writes a purchases file; this script does the bookkeeping so
the same rules apply every month:

  * skips soundtracks, DLC, demos, hardware and the like,
  * skips games already in the library (same title once edition words are
    ignored, on the same platform or with no platform set), and fills in a
    missing price, price type, bundle or purchase date on that record instead,
  * splits a receipt total evenly over the games on it (bundles, baskets),
  * adds new records with only title, platform, date and price, so the fill
    robot looks up score, time to beat and cover when games.json is pushed,
  * remembers which emails it has handled in .github/purchases/seen.json.

Purchases file (JSON list), one entry per receipt:
  {"msg": "<gmail message id>", "date": "YYYY-MM-DD", "store": "Steam",
   "total_gbp": 11.49,            # what was paid for everything on the receipt (0 = free)
   "price_type": null | "free" | "bundle",
   "bundle": "Humble Choice 2026-12" | null,
   "guess": "why any value is a guess" | null,   # e.g. "USD converted at Dec 2026 rate"
   "items": [{"title": "Game", "platform": "SteamOS"}]}
Entries the scan could not work out go in a separate review list and never here.

Usage: python3 add_purchases.py purchases.json [--seen-also other_seen.json] [--dry-run]
Prints a Markdown summary (added / updated / skipped) for the pull request.
"""
import datetime, json, os, random, re, string, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GAMES = os.path.join(ROOT, "games.json")
SEEN = os.path.join(ROOT, ".github", "purchases", "seen.json")

JUNK = re.compile(r"soundtrack|\bost\b|\bdemo\b|playtest|season pass|\bdlc\b|expansion pass|artbook|art book|"
                  r"wallpaper|dedicated server|\bsdk\b|upgrade|bonus content|cosmetic|skin pack|\bpack$|"
                  r"virtual currency|v-bucks|gift card|subscription|membership|"
                  r"steam frame \d|steam deck (lcd|oled)|\bdocking station\b|controller|headset|amiibo", re.I)
EDITION = re.compile(r"\b(goty|game of the year|definitive|remastered|remaster|enhanced|complete|deluxe|ultimate|gold|"
                     r"special|anniversary|directors cut|director s cut|hd|edition|collection|the|a|an|and|of|"
                     r"nintendo switch 2|switch 2 edition|retail|row|eu|digital)\b")


def norm(t):
    t = (t or "").lower().replace("&", " and ")
    t = re.sub(r"[™®©]", "", t)
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def dup_key(t):
    return re.sub(r"\s+", " ", EDITION.sub(" ", norm(t))).strip()


def new_id(taken):
    while True:
        i = "u" + base36(int(time.time() * 1000)) + "".join(random.choices(string.ascii_lowercase + string.digits, k=4))
        if i not in taken:
            return i


def base36(n):
    s = ""
    while n:
        n, r = divmod(n, 36)
        s = "0123456789abcdefghijklmnopqrstuvwxyz"[r] + s
    return s or "0"


def load_games():
    with open(GAMES, encoding="utf-8") as f:
        return json.load(f)


def save_games(games):
    # one record per line, like the site writes it
    with open(GAMES, "w", encoding="utf-8") as f:
        f.write("[\n" + ",\n".join(json.dumps(g, ensure_ascii=False, separators=(",", ":")) for g in games) + "\n]\n")


def load_seen(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"lastScan": None, "msgs": []}


def main(argv):
    dry = "--dry-run" in argv
    args = [a for a in argv if a != "--dry-run"]
    also = []
    while "--seen-also" in args:
        i = args.index("--seen-also")
        also.append(args[i + 1])
        del args[i:i + 2]
    with open(args[0], encoding="utf-8") as f:
        purchases = json.load(f)

    games = load_games()
    seen = load_seen(SEEN)
    done = set(seen.get("msgs", []))
    for p in also:
        done |= set(load_seen(p).get("msgs", []))
    by_key = {}
    for g in games:
        by_key.setdefault(dup_key(g["title"]), []).append(g)
    taken = {g["id"] for g in games}

    added, updated, owned, skipped, repeat = [], [], [], [], []
    for p in purchases:
        if p.get("msg") in done:
            repeat.append(p)
            continue
        items = [it for it in p.get("items", []) if it.get("title")]
        games_on_it = [it for it in items if not JUNK.search(it["title"])]
        for it in items:
            if it not in games_on_it:
                skipped.append((it["title"], p.get("store"), "not a game (DLC, soundtrack, hardware...)"))
        share = None
        if p.get("total_gbp") is not None and games_on_it:
            share = round(float(p["total_gbp"]) / len(games_on_it), 2)
        ptype = p.get("price_type") or ("free" if share == 0 else None)
        for it in games_on_it:
            plat = it.get("platform") or None
            k = dup_key(it["title"])
            have = [g for g in by_key.get(k, []) if not g.get("platform") or not plat or g.get("platform") == plat]
            note = p.get("guess")
            if have:
                g = have[0]
                fill = {}
                if g.get("price") is None and share is not None:
                    fill["price"] = share
                    if ptype and not g.get("priceType"):
                        fill["priceType"] = ptype
                    if p.get("bundle") and not g.get("bundle"):
                        fill["bundle"] = p["bundle"]
                if not g.get("purchased") and p.get("date"):
                    fill["purchased"] = p["date"]
                if fill:
                    g.update(fill)
                    updated.append((g["title"], fill, note))
                else:
                    owned.append((it["title"], g["title"], g.get("platform")))
                continue
            rec = {"id": new_id(taken), "title": it["title"].strip(), "purchased": p.get("date"),
                   "score": None, "ttb": None, "platform": plat, "completed": None, "lookup": {},
                   "cover": None, "price": share}
            if ptype:
                rec["priceType"] = ptype
            if p.get("bundle"):
                rec["bundle"] = p["bundle"]
            taken.add(rec["id"])
            games.append(rec)
            by_key.setdefault(k, []).append(rec)
            other = [g for g in by_key.get(k, []) if g is not rec]
            added.append((rec, p.get("store"), note, other))
        done.add(p.get("msg"))

    if not dry:
        save_games(games)
        os.makedirs(os.path.dirname(SEEN), exist_ok=True)
        with open(SEEN, "w", encoding="utf-8") as f:
            json.dump({"lastScan": datetime.date.today().isoformat(),
                       "msgs": sorted(m for m in done if m)}, f, indent=1)
            f.write("\n")

    gbp = lambda v: "free" if v == 0 else ("no price" if v is None else f"£{v:.2f}")
    out = [f"### Added ({len(added)})"]
    for rec, store, note, other in added:
        line = f"- **{rec['title']}**: {rec['platform'] or 'no platform'}, {rec['purchased']}, {gbp(rec['price'])}"
        line += f" ({store}{', ' + rec['bundle'] if rec.get('bundle') else ''})"
        if other:
            line += f". Also owned on {', '.join(sorted({g.get('platform') or 'no platform' for g in other}))}"
        if note:
            line += f". _Guess: {note}_"
        out.append(line)
    if updated:
        out.append(f"\n### Filled in on games you already had ({len(updated)})")
        for t, fill, note in updated:
            out.append(f"- {t}: " + ", ".join(f"{k} {gbp(v) if k == 'price' else v}" for k, v in fill.items())
                       + (f". _Guess: {note}_" if note else ""))
    if owned:
        out.append(f"\n### Already in the library, left alone ({len(owned)})")
        out.append("- " + ", ".join(t if t == h else f"{t} (as {h})" for t, h, _ in owned))
    if skipped:
        out.append(f"\n### Left out ({len(skipped)})")
        out.append("- " + ", ".join(f"{t} ({s})" for t, s, _ in skipped))
    if repeat:
        out.append(f"\n_{len(repeat)} receipt(s) were handled by an earlier scan and skipped._")
    print("\n".join(out))


if __name__ == "__main__":
    main(sys.argv[1:])
