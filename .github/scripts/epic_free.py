"""Fetch the Epic Games Store free game promotions into epic-free.json for the Home page.

Only rewrites the file when the games actually change, so the schedule doesn't spam commits.
If Epic can't be reached the old file is kept and the run fails loudly.
"""
import json, sys, urllib.request
from datetime import datetime, timezone

URL = "https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions?locale=en-GB&country=GB&allowCountries=GB"
OUT = "epic-free.json"


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (game-collection robot)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def pick_image(el, *types):
    imgs = {i.get("type"): i.get("url") for i in el.get("keyImages") or []}
    for t in types:
        if imgs.get(t):
            return imgs[t]
    return next(iter(imgs.values()), None)


def slug(el):
    for m in el.get("offerMappings") or []:
        if m.get("pageSlug"):
            return m["pageSlug"]
    for m in (el.get("catalogNs") or {}).get("mappings") or []:
        if m.get("pageSlug"):
            return m["pageSlug"]
    s = el.get("productSlug") or el.get("urlSlug")
    return s.split("/")[0] if s else None


def windows(el, key):
    out = []
    for blk in ((el.get("promotions") or {}).get(key)) or []:
        for o in blk.get("promotionalOffers") or []:
            if (o.get("discountSetting") or {}).get("discountPercentage") == 0:
                out.append((o["startDate"], o["endDate"]))
    return out


def still_running():
    """True while the saved free game hasn't ended yet, so there is nothing new to look for."""
    try:
        cur = json.load(open(OUT)).get("current") or []
    except Exception:
        return False
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    return bool(cur) and all(i["end"][:19] > now for i in cur)


def main():
    if "--force" not in sys.argv and still_running():
        print("Current free game hasn't ended yet, nothing to do")
        return
    data = get(URL)
    els = data["data"]["Catalog"]["searchStore"]["elements"]
    cur, soon = [], []
    for el in els:
        if "mystery" in (el.get("title") or "").lower():
            continue
        s = slug(el)
        item = {
            "title": el["title"],
            "image": pick_image(el, "OfferImageTall", "DieselStoreFrontTall", "Thumbnail"),
            "wide": pick_image(el, "OfferImageWide", "DieselStoreFrontWide", "Thumbnail"),
            "url": f"https://store.epicgames.com/en-GB/p/{s}" if s else "https://store.epicgames.com/en-GB/free-games",
            "seller": (el.get("seller") or {}).get("name"),
        }
        w = windows(el, "promotionalOffers")
        if w:
            item["start"], item["end"] = w[0]
            cur.append(item)
            continue
        w = windows(el, "upcomingPromotionalOffers")
        if w:
            item["start"], item["end"] = w[0]
            soon.append(item)
    cur.sort(key=lambda i: i["end"])
    soon.sort(key=lambda i: i["start"])
    new = {"current": cur, "upcoming": soon}
    try:
        old = json.load(open(OUT))
        old.pop("updated", None)
    except Exception:
        old = None
    print(f"{len(cur)} free now: {[i['title'] for i in cur]}; {len(soon)} coming: {[i['title'] for i in soon]}")
    if old == new:
        print("No change")
        return
    new["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(OUT, "w") as f:
        json.dump(new, f, indent=1)
        f.write("\n")
    print("Wrote", OUT)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("Epic fetch failed:", e, file=sys.stderr)
        sys.exit(1)
