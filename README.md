# Antigravity Wrapped 2026

An interactive Spotify-Wrapped-style usage dashboard built from local Antigravity conversation transcripts (`~/.gemini/antigravity/brain`).

- **Live Demo**: https://brandonroberts.github.io/antigravity-wrapped-2026/
- **Features**: 8-slide Story Mode (`←` / `→` keyboard navigation), Full Dashboard view, Light/Dark theme toggle, interactive coding clock, prompting DNA, subagent/MCP/skill telemetry, and a copyable summary card.

---

## Make Your Own Antigravity Wrapped

Everything runs **100% locally** against your own transcripts — nothing is uploaded anywhere unless you choose to publish your page.

### Option 1: One-Prompt inside Antigravity (Fastest)

Open a new Antigravity chat and paste:

```text
Create my own Antigravity Wrapped from my local usage history in ~/.gemini/antigravity/brain, modeled after https://github.com/brandonroberts/antigravity-wrapped-2026. Analyze my sessions, tokens, models, peak hours, top projects, marathons, prompting DNA, subagents, MCP tools, and skills, and build an interactive HTML dashboard I can view and optionally deploy to GitHub Pages.
```

### Option 2: Run the Zero-Dependency CLI Generator

Requires Python 3.9+ (standard library only, no `pip install`):

```bash
git clone https://github.com/brandonroberts/antigravity-wrapped-2026.git my-antigravity-wrapped
cd my-antigravity-wrapped
python3 scripts/generate.py --handle @yourhandle
open index.html
```

#### Useful CLI Flags

| Flag | Description |
| :--- | :--- |
| `--handle @you` | Display handle shown in the header and share card |
| `--anonymize` | Redacts project names (`Project Alpha`, …), session titles, and verbatim prompt quotes |
| `--tz America/New_York` | IANA timezone for peak hours & calendar stats (defaults to local system time) |
| `--year 2026` | Filter transcripts to a specific year (defaults to all time) |
| `--brain-dir /path/to/brain` | Custom path to your Antigravity `brain` directory |
| `--out my-wrapped.html` | Write to a separate file instead of overwriting `index.html` |
| `--site-url https://...` | Include your deployed URL in the copyable text summary |
| `--twitter @you` | Adds `twitter:site` / `twitter:creator` tags so X credits your account on the card |

Example with privacy redaction:

```bash
python3 scripts/generate.py --handle @yourhandle --anonymize --out my-wrapped.html
```

### Option 3: Deploy Yours to GitHub Pages

1. Fork or clone this repo and run `python3 scripts/generate.py --handle @yourhandle` (it updates `index.html` in place).
2. Commit and push `index.html` to your own GitHub repository on `main`.
3. In your repo, go to **Settings → Pages → Build and deployment → Source** and choose **GitHub Actions**.

The included workflow ([`.github/workflows/pages.yml`](.github/workflows/pages.yml)) runs on every push to `main`: it renders a fresh 1200×630 Open Graph image from your stats, injects the `og:image` / `twitter:image` tags with your Pages URL, and deploys the site.

Or with the GitHub CLI:

```bash
gh repo create antigravity-wrapped-2026 --public --source . --remote origin --push
```

---

## Open Graph Image

`scripts/build-og.mjs` (Node 22+, zero npm dependencies) reads the `DATA` block from `index.html`, renders a share card with headless Chrome, and writes the deployable site to `_site/`:

```bash
node scripts/build-og.mjs --base-url https://you.github.io/antigravity-wrapped-2026
open _site/og.png
```

Set `CHROME_PATH` if Chrome isn't auto-detected. In CI, the image URL is cache-busted with the commit SHA so social previews refresh after each push.

---

## Privacy

- `scripts/generate.py` only reads your local `~/.gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl` files and writes static HTML locally.
- Before pushing to a public repo, review your generated `index.html` or pass `--anonymize` if you work on private repositories.
