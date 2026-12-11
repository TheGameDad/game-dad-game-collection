# Game Dad Game Collection

A static game library site for GitHub Pages. No build step, no server.

## Files
- `index.html` – the site
- `games.json` – your library (the site rewrites this when you edit)
- `top100.json` – created automatically; the top 100 snapshot and a log of games entering and leaving it
- `config.js` – your GitHub username and repo name
- `.nojekyll` – tells GitHub Pages to serve the files as they are

## Setup (about 15 minutes)

### 1. Create the repository
1. Sign in at github.com, then select **+** (top right) → **New repository**.
2. Name it, for example `game-progress`. Leave it **Public** (free GitHub Pages needs a public repo, so your game list is visible to anyone who looks).
3. Select **Create repository**.
4. On the new repo page, select **uploading an existing file**. Drag in all the files from this folder: `index.html`, `games.json`, `config.js`, `.nojekyll`, `README.md`. (On a Mac, press Cmd+Shift+. in Finder to see `.nojekyll`.) Select **Commit changes**.

### 2. Tell the site where it lives
1. In the repo, open `config.js`, select the pencil icon to edit.
2. Fill in your details, for example:
   `window.GP_CONFIG = { owner: "your-username", repo: "game-progress", branch: "main" };`
3. Select **Commit changes**.

### 3. Turn on GitHub Pages
1. In the repo go to **Settings** → **Pages**.
2. Under **Build and deployment**, set Source to **Deploy from a branch**, Branch to **main** and folder **/ (root)**. Select **Save**.
3. After a minute the page shows your site address, `https://your-username.github.io/game-progress/`. Open it to check.

### 4. Create a token so the site can save
1. Select your profile picture → **Settings** → **Developer settings** (bottom of the left menu) → **Personal access tokens** → **Fine-grained tokens** → **Generate new token**.
2. Name it `Game Progress`, and set an expiry (a year is fine; you'll make a new one when it expires).
3. **Repository access:** choose **Only select repositories** and pick your game repo. Nothing else.
4. **Permissions** → **Repository permissions** → **Contents**: **Read and write**. Leave everything else as it is.
5. Select **Generate token** and copy it (it starts `github_pat_`). GitHub only shows it once.
6. Open your site, select **Connect GitHub to edit** at the bottom of the page, paste the token and select **Test and save**.

The token stays in that browser only. Do it once on each device you want to edit from. Anyone else who visits sees the site read only. Never paste the token into any file in the repo.

### 5. Use your own domain
In the repo go to **Settings** → **Pages** → **Custom domain**, type your domain and select **Save**. Then add these records where you bought the domain (its DNS settings):

**For a subdomain such as `games.example.com`** (simplest):
| Type | Name | Value |
|---|---|---|
| CNAME | games | your-username.github.io |

**For the bare domain `example.com`:**
| Type | Name | Value |
|---|---|---|
| A | @ | 185.199.108.153 |
| A | @ | 185.199.109.153 |
| A | @ | 185.199.110.153 |
| A | @ | 185.199.111.153 |
| CNAME | www | your-username.github.io |

DNS can take from a few minutes to a few hours. When GitHub shows the domain check as passed, tick **Enforce HTTPS** on the same page.

Optional but recommended: verify the domain under your profile **Settings** → **Pages** → **Add a domain**, so nobody else can point it at their GitHub site.

## How saving works
- Each edit is committed to `games.json` in the repo a second or so after you make it. The footer says when it's saved.
- If saving fails (no internet, expired token), your edits stay in that browser and retry automatically.
- The live site updates about a minute after each save, when GitHub Pages republishes.
- Every save is a commit, so the repo history is a full undo log of your library.
