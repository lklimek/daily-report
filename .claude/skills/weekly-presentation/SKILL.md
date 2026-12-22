---
name: weekly-presentation
description: "Generate a self-contained HTML slide deck and its spoken transcript from GitHub PR activity. Use when the user asks to create a weekly or bi-weekly presentation, sprint report slides, or an HTML presentation of their PR activity. Triggers on: 'create presentation', 'make slides', 'weekly presentation', 'sprint report presentation', 'HTML slides'."
allowed-tools: ["Bash", "Read", "Write", "Edit", "Glob", "Agent", "mcp__plugin_memcan_brain__list_todos", "mcp__plugin_memcan_brain__complete_todo"]
---

# Weekly Presentation

Turn two weeks of PR activity into a short HTML deck and a spoken transcript, both in English, published as a YouTube video.

**Viewer**: a crypto speculator who half-follows the technology. Knows blockchain, wallet, masternode, transaction, signature. Does not know Dash Platform internals or Tenderdash. Asks: why does it matter for Dash, is it live, what comes next, what can go wrong.

**Scope: `dashpay` org only, at every step** (reports, searches, topics offered to the user, slides, counts). Never list or propose work from other owners (`lklimek/*`: claudius, claudash, diffpilot, memcan, …) unless the user explicitly asks.

## Workflow

1. **Reminders**: `list_todos` with `project="daily-report"`. Tell the user which open items concern this deck, with IDs. When the deck covers one, ask before completing it. MemCan unavailable: say so and continue.
2. **Collect** the PRs and read their bodies (§ Collect).
3. **Agree the topics** with the user: what is in, what is the main topic.
4. **Storyline**: one sentence per slide. Read in order, the sentences must tell the whole story; they become the headlines. Do not wait for approval of the storyline.
5. **Visual draft** right away: the user decides by looking at rendered slides, not at plans or prose. Iterate on it.
6. **Transcript**: write it with the first draft and update it in the same round as every slide change (§ Transcript).
7. **Check and publish** every round (§ Build and publish).

## Collect

**Period**: `--from` = day after the previous deck's end; `--to` = the latest Tuesday, today included (bi-weekly Wed→Tue). The previous deck is the newest `/data/artifacts/daily-report/YYYY-MM-DD/` dated before `--to` that holds `index.html` and `build-deck.py`; if none is left, search session logs (`grep -rl 'daily-report/20..-..-../index.html' ~/.claude/projects ~/.codex/sessions`), then fall back to the last 14 days.

**Reports**: the author works under two GitHub identities; run both and merge, each PR once. Pass `--user` explicitly, because `gh` may be logged in as either.

```bash
cd /home/ubuntu/git/daily-report
for u in lklimek Claudius-Maginificent; do   # "Maginificent" is the real spelling
  python3 -m daily_report --from YYYY-MM-DD --to YYYY-MM-DD \
    --repos-dir /home/ubuntu/git --org dashpay --user $u > /data/tmp/report-$u.md
done
```

Drop PRs without activity in the period. Teammates' PRs belong in the deck only when the topic needs them.

**Read the body of every PR behind a slide** (`gh pr view N --repo dashpay/R --json title,state,isDraft,body,author,mergedAt,url`, in parallel, saved to `/data/tmp`). Titles are not enough. Take from each: what changes for the user, hard evidence, and which PRs belong together.

**Verify every claim**, the presenter's wording included, against a PR body or source. Mark what is verified and what is inferred. If a requested claim does not match the source, say so with the link and offer an accurate wording. For heavy research, delegate with the same rule.

**Statistics** (always on the last slide): open before, opened, merged, closed, open now, per project, labelled as the PRs of Lukasz and Claudius the Magnificent AI; snippet in [slide-patterns.md](references/slide-patterns.md) § PR flow. Only on request: token usage (`token-usage-report` skill), or code volume, measured as `git diff --shortstat` between two refs of one repo, never as a sum over PRs (stacked PRs count the same lines many times).

## Structure

Choose one form. One video has one main topic; a side topic gets one line on the last slide. If a second topic must stay, make the change visible.

**Single topic** (reference: Dec 9–22, 2026, 7 slides):

1. Cover: the thesis as the title, topic name, author, dates, one picture of the idea
2. Why: whose problem it is and what it costs them
3. How it works: follow one example through one diagram
4. Status: what is built, what is still to finish (testing, stabilization and release belong in that list)
5. Rollout plan
6. What it means for the viewer: developers, operators, users
7. Statistics, plus one status line per topic

**Overview** (form approved with the Nov 11–24, 2026 deck; surviving example: `2026-12-08`), top-down from the app to consensus:

1. Cover with the project map
2. Dash Evo Tool (2–3 slides), wallet library / Platform (1), Tenderdash (1). Breadcrumb above the headline, stage badge beside it; the headline names the project
3. Optional: what's next, priority changes
4. Summary per project

In both forms: open with the why before any "how" or status, and say whether promises from the previous deck landed. A list of repositories or a PR count is not a why.

**DET releases** (overview): label an item `In weekly <date>` only if that weekly tag contains all its PRs (`git merge-base --is-ancestor <merge commit> <tag>`), `Merged · unreleased` if all are merged, otherwise `In progress`. When releases are paused, add a release-status slide.

## Slides

- **Every headline is a claim** the slide proves: "Separate signatures can be deleted later", not "How it works", "Status" or "Roadmap". One line, about 45 characters.
- **One idea per slide, shown rather than listed.** Prefer a diagram or cards to bullets. About 3 points per card, a few words each; the rest goes into the speech.
- **Diagrams are claims too**: draw ownership, order and proportions exactly (a signature belongs to a transaction, not to a block). No bar or axis without measured data. An arrow means a real step.
- **Same symbol, same meaning on every slide.** Blue = main object, purple = the thing being changed, green = done, amber = pending. Green and amber mean status only.
- **What matters goes in the main area.** Viewers skip footers and small notes.
- **Readable on a phone video**: essential text at least 32 px at 1920×1080, credits and sources excepted.
- **Nothing to click**: viewers watch a video. Give addresses as full plain text without `https://`; no QR codes, no buttons, no shortened paths.
- No "Who benefits" subtitles and no repo labels. PR numbers only in overview decks, small, coloured by status.
- Card titles start with a verb, in plain language ("Close stuck connections").

HTML and SVG for the map, breadcrumb, cards, screenshots and summary: [slide-patterns.md](references/slide-patterns.md).

## Wording

- **Plain language**: if a non-engineer would not know a term within a second, replace it with what it does. No protocol constants, type names or wire formats. Use official public names for features and versions; the presenter's choice wins.
- **Underpromise, overdeliver**: announce no compatibility, capacity, savings or feature that is not certain. Merged is not finished: separate merged, released and active on mainnet, call unfinished work in progress, and use the presenter's estimate, labelled as an estimate.
- **No price, investment or date promises.** Without a public date say nothing about dates, not even "no date yet".
- **State what exists now**, not how bad it was before ("all data migrated", not "no data left behind"). A green build is not a QA approval.
- A recommendation is not a guarantee: "off by default, we recommend leaving it off", not "nobody deletes anything".
- Leave out work the presenter calls immature, unless it is the topic and labelled as in progress.
- Unreleased security hardening: describe the protection, never the weakness.
- Avoid "core" for "main part": viewers read it as Dash Core. Mention teammates by role, not by name, unless the presenter asks for the name.
- Cause before effect: first the investment (a test campaign), then what it found.

## Transcript

`transcript.html` next to `index.html`: one section per slide with the same headline, about 5 minutes (130 words per minute). Always delivered, never out of step with the slides. It explains why and what follows; it does not read the slide aloud. Its first sentences state the problem, before the presenter's introduction.

The build script also embeds it in the deck: replace the template's `{{TRANSCRIPT}}` with one `<section><h2>headline</h2><p>…</p></section>` per slide, read from `transcript.html`, and fail the build when the number of sections or a headline differs from the slides (code: [slide-patterns.md](references/slide-patterns.md) § Transcript). In the deck, `T` or the faint icon above the slide counter opens the transcript in a separate window on the right of the screen. It follows the slides, and the arrow keys work in it too. A clock at its bottom counts down the planned time of the current slide (130 words per minute), restarts on every slide and turns orange with a minus when over: `Space` or a click starts and pauses it, `R` restarts the slide's time. The presenter shares only the deck window, not the whole screen.

## Build and publish

Everything lives in `/data/artifacts/daily-report/YYYY-MM-DD/` (`--to` date):

- `build-deck.py` generates `index.html` from `assets/presentation-template.html`; start from a copy of the previous deck's script and first set `OUT = Path(__file__).resolve().parent` and the template path of this checkout, because older scripts hardcode both and would overwrite the old deck. Keep a copy before each larger round.
- The template provides navigation, counter, logo and base styles. The first slide is `class="slide active"`, the others `class="slide"`, with `data-index` counting from 0; the credits line is the last child of every `<section>`.
- Override the template with `html { font-size: min(1.15vw, 2.05vh); }`, `body { font-size: 1rem; }` and `.slide-inner { max-width: 74rem; }`, and size everything in `rem`, so slides scale with the screen. SVG text does not follow `rem`: use one viewBox width (1240) on all slides.
- One self-contained HTML file: inline CSS and JS, embedded images. Dash logo in `#008DE4`.

After every round:

```bash
node .claude/skills/weekly-presentation/scripts/check-deck.cjs <index.html URL> /data/tmp/deck-qa
```

It walks all slides at 1920×1080 and 1280×720, reports overflow, navigation, loading and console errors, and saves screenshots. **Look at the screenshot of every changed slide**: the script does not see a wrong diagram, a clumsy line break or a weak layout. Check that a number shown twice is identical everywhere.

Before calling the deck finished, offer an independent review of the rendered slides and transcript by another provider's model, focused on presentation craft. Report what you adopted and what you rejected, with reasons.

Give the user both links: `https://agentic.manago.cloud/artifacts/daily-report/YYYY-MM-DD/index.html` and `…/transcript.html`.
