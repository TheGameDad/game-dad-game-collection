# Monthly purchase scan

A scheduled Claude task runs this on the 1st of each month. It reads James's Gmail for
game purchase receipts since the last scan and opens a pull request that adds the new
games to `games.json` with price and date. James reviews and merges it himself. Merging
pushes `games.json` to main, which starts the fill robot (`.github/workflows/fill.yml`)
to look up score, time to beat and cover.

Every run opens a pull request, even when nothing new was found, because the site's
"Last email scan" tile reads the newest scan pull request (see step 5).

## 1. Work out the window

- Read `.github/purchases/seen.json` on main: `lastScan` is the date of the last merged
  scan and `msgs` the Gmail message ids already handled.
- Look for open pull requests from earlier scans (title starts "Email scan"). If one is
  open, read `.github/purchases/seen.json` from its branch too and pass it to the script
  with `--seen-also`, so its receipts aren't added twice. Mention the open one in the
  new pull request.
- Window: from 3 days before `lastScan` (or from the 1st of last month if there is none)
  to today. The overlap is safe because handled message ids are skipped.

## 2. Find receipts in Gmail

Search with `after:YYYY/MM/DD`. Read each receipt with `get_thread` and
`messageFormat: FULL_CONTENT`: Steam and Epic receipts list the items only in the HTML
body. Strip the tags to read it.

| Store | Search | Notes |
|---|---|---|
| Steam purchase | `from:noreply@steampowered.com subject:"Thank you for your Steam purchase"` | Items + total in the HTML. Gifts and hardware (Steam Frame, Deck, docks) are not games. Platform SteamOS (Steam Frame only for a Frame/VR-only game). |
| Steam key activation | `from:noreply@steampowered.com subject:"activating your product"` | Title in the body ("Your activation of X was successful"); no price. Keys mostly come from Humble (see below). Strip "Retail (ROW)", "(EU)" and the like from the title. |
| Humble Choice | `from:noreply@humblebundle.com subject:Choice` | Monthly total (£11.49 since Jul 2025). bundle `Humble Choice YYYY-MM`, price_type `bundle`. Find the month's games with a web search ("Humble Choice <Month YYYY> games") and split the total over all of them; he owns them all, activated or not. |
| Other Humble | `from:humblebundle.com (subject:receipt OR subject:"Thank you" OR subject:order)` | Bundle name + total. If the games can't be listed, review list. Older receipts can be USD (Amazon Payments, PayPal). |
| Nintendo eShop | `from:nintendo (subject:"Thank you for your purchase" OR subject:receipt)` | Platform Switch. email-noe / mail.nintendo-europe senders are newsletters: ignore. |
| Epic | `from:help@acct.epicgames.com subject:receipt` | Platform "Epic Games". £0 orders are free giveaways: price_type `free`. |
| GOG | `from:gog.com (order OR receipt OR purchase)` | Platform SteamOS unless clearly not a PC game. |
| EA / Origin | `from:ea.com (order OR receipt)` | Platform "EA app". |
| Ubisoft | `from:ubisoft.com (order OR receipt)` | Platform "Ubisoft Connect". |
| Prime Gaming / Luna | `(from:amazon.co.uk OR from:amazon.com) ("prime gaming" OR luna)` | Free, bundle `Prime Gaming YYYY`, platform "Amazon Games" (or GOG/Epic if the email says so). |
| PlayStation / Xbox | `(from:playstation.com OR from:microsoft.com) (receipt OR order)` | Platforms PS5 / Xbox. |
| Kickstarter | `from:kickstarter.com (pledge OR "successfully funded")` | Review list only: say what was pledged, never add it. |

Ignore marketing, wishlist sale alerts, sign-in codes and shipping updates.

## 3. Decide: add, or review list

Only add what the email says clearly: the title, the date, and what was paid.

- Price in GBP. If the receipt is in another currency, convert at that month's rate and
  set `guess` to say so (e.g. "USD 9.99 converted at Dec 2026 rate 0.79").
- Several games on one receipt: one entry with all items and `total_gbp`; the script
  splits it evenly.
- Steam activations of Humble keys: if the game is on a Humble Choice month you are
  adding in this run, it's covered there. Otherwise check the library: an existing record
  is left alone by the script. If it isn't in the library and you can't tell where the key
  came from, put it on the review list with your best guess marked as a guess.
- Anything unclear goes on the **review list** in the pull request body and is not added:
  unknown titles, totals that mix games and DLC you can't tell apart, refunds, gifts sent
  to someone else, bundles whose games you can't list.
- Never invent a price. If the game is clear but the price isn't, add it with
  `total_gbp: null` and list it under "Please check".
- A refund in the window cancels that purchase: leave it out and mention it.

Write the entries to `/tmp/purchases.json` in the shape described at the top of
`.github/scripts/add_purchases.py`, then run:

```
python3 .github/scripts/add_purchases.py /tmp/purchases.json [--seen-also /tmp/open_seen.json]
```

The script skips DLC, soundtracks and hardware, skips games already in the library (or
fills a missing price or date on them), splits totals, adds new records for the robot,
and updates `seen.json`. It prints a Markdown summary.

## 4. Scan status file

Write `.github/purchases/scan.json` on your branch:

```
{"at": "<now, ISO 8601 UTC>", "from": "YYYY-MM-DD", "to": "YYYY-MM-DD",
 "receipts": <game receipts found>, "added": <games added or filled in>,
 "review": <items on the review list>}
```

## 5. Pull request (every run)

Commit `games.json`, `.github/purchases/seen.json` and `.github/purchases/scan.json` on
your branch and open a pull request against main:

- Title: `Email scan <to date>: <N> new games` (or `Email scan <to date>: nothing new`).
- Body: the attribution lines your instructions require; then this line exactly, filled
  in, which the site reads for its "Last email scan" tile:
  `<!-- scan {"at":"...","from":"...","to":"...","receipts":N,"added":N,"review":N} -->`
  then one sentence on the window, the script's summary, then `### Please check` with the
  review list (each item: store, date, what the email says, your guess marked as a guess,
  and the email's `viewUrl`).
- Assign TheGameDad and request his review. Never merge it: James merges. A "nothing
  new" pull request can simply be merged or closed by him.

## 6. Report

Finish with a short summary: the window, games added, what's on the review list, and the
pull request link.
