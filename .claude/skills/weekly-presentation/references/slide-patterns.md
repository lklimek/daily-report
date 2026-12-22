# Slide patterns

Reference implementations: `build-deck.py` of the Dec 22, 2026 (single topic) and Dec 8, 2026 (overview) decks in `/data/artifacts/daily-report/`. Sizes are SVG units on a 1240-wide viewBox. With the `rem` override from SKILL.md § Build and publish, 24 units render at about 32 px on a 1920 px slide; go smaller only for labels.

## Slide skeleton

```html
<section class="slide" data-index="N">
  <div class="slide-inner">
    <h2 class="slide-heading">Headline that makes a claim</h2>
    <!-- optional one-line lede, then one figure or card row -->
  </div>
  <div class="slide-credits">Co-authored by <a href="https://github.com/lklimek/claudius" target="_blank">Claudius the Magnificent</a> AI</div>
</section>
```

Logo: copy the `<svg viewBox="0 0 1438.15 421.17">` wordmark from the template's comment.

## Card row

Two to four equal cards (`display: grid`, gap 1.6–1.8rem, fill `#131a22`, stroke `#33404d`, radius 1rem). Each card: icon or status line, a verb-first title (1.6–2rem), then up to about 3 short lines (1.45rem or more). Give the card that needs attention a 2px amber border.

## Project map (overview cover)

Four tiles with DET and Dash Platform on top, wallet library and Tenderdash below. Blue arrows go from the lower to the upper tiles, labelled "used by" (wallet library → DET) and "runs" (Tenderdash → Platform). A centre circle shows the merged count, "pull requests merged" and "in M repositories". Each tile: name, version or status, two short lines, and one note, `From last time: …` for a delivered promise.

Accents: DET `#79c0ff`, Platform `#a371f7`, Tenderdash `#56d4dd`, rust-dashcore `#d2a8ff`.

## Breadcrumb and stage badge (overview)

```html
<div class="crumbs">DASH EVO TOOL &nbsp; <b>1 Send</b> / 2 Tokens / 3 Startup</div>
<h2 class="slide-heading">DET: … <span class="stage-badge stage-alpha">In progress</span></h2>
```

```css
.crumbs { font-size: 1.1rem; letter-spacing: .04em; color: #8b949e; margin-bottom: .6rem; white-space: nowrap; }
.crumbs b { color: #008de4; }
```

Active item in Dash blue, the others grey. Badge green `#238636` when merged or released, amber otherwise; a badge covering several PRs shows the least finished status.

## Screenshots (DET)

Two story points on the left, the screenshot on the right, at about 60% of the width.

- At most 2 tight crops per slide, UI text at least 12 px at 1920×1080. Crop with PIL from the full capture and never edit the source.
- Border and radius on the `<img>` itself, so the frame fits the image.
- Testnet captures only; check each one for seeds, keys, passwords and personal data.
- While a file is missing, render a dashed placeholder, so a rebuild picks it up later.

## Summary

- **Single topic**: a large merged count, a table (project, open before, opened, merged or closed, open now, total), and one status line per topic.
- **Overview**: three cards (DET, Wallet library & Platform, Tenderdash), each with a takeaway, the same flow `before → +opened → −merged/closed → now`, and the latest release with its date.

Headline: `N pull requests merged, M fewer still open`, or `more` / `as many`, as the numbers say. The merged number stands on its own at least once; the table may join merged and closed. Platform, rust-dashcore and rs-tenderdash-abci count together as "Wallets & Platform".

## Transcript

`transcript.html` is a plain page with `<h2>Slide N. Headline</h2>` followed by `<p>` paragraphs for each slide, and nothing after the last one. In `build-deck.py`, with `SLIDES` as the list of slide HTML and `TAIL` as the template part after `{{SLIDES}}`:

```python
import re
from html import unescape


def transcript(page, slides):
    """Return one <section> per slide; refuse a transcript that does not match the slides."""
    parts = re.split(r"<h2>Slide \d+\. ", page.split("</body>")[0])[1:]
    assert len(parts) == len(slides), f"transcript has {len(parts)} sections, deck has {len(slides)} slides"
    out = []
    for part, slide in zip(parts, slides):
        title, text = part.split("</h2>", 1)
        headline = re.sub(r"<[^>]+>", "", re.search(r"<h[12][^>]*>(.*?)</h[12]>", slide, re.S)[1])
        assert unescape(title) == unescape(headline), f"transcript {title!r} != slide {headline!r}"
        out.append(f"<section><h2>{title}</h2>{text.strip()}</section>")
    return "".join(out)


TAIL = TAIL.replace("{{TRANSCRIPT}}", transcript((OUT / "transcript.html").read_text(), SLIDES))
```

## PR flow

```bash
for r in dash-evo-tool platform tenderdash rust-dashcore rs-tenderdash-abci; do for a in lklimek Claudius-Maginificent; do
  gh pr list --repo dashpay/$r --author $a --state all --limit 1000 \
    --json number,createdAt,closedAt,mergedAt > /data/tmp/flow-$r-$a.json
done; done
# A = previous --to, B = --to, both end of day UTC
# open_at(t): createdAt <= t and (closedAt is null or closedAt > t)
# opened: createdAt in (A, B]; merged: mergedAt in (A, B]; closed: closedAt in (A, B] and mergedAt is null
```

Assert `open_at(A) + opened - merged - closed == open_at(B)` per repo. `closedAt` forgets PRs that were closed and reopened; when the start value differs from the previous deck, check their `REOPENED_EVENT`s. Refresh the numbers right before recording, because `--to` is usually the same day.
