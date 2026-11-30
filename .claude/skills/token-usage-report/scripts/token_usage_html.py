"""Render a standalone token usage dashboard from attributed usage."""

from collections import Counter
from datetime import datetime, time, timedelta
from html import escape
from pathlib import Path
from string import Template


PROVIDER_NAMES = {"anthropic": "Anthropic", "openai": "OpenAI"}


def compact(value):
    for unit, scale in (("T", 10**12), ("B", 10**9), ("M", 10**6), ("K", 10**3)):
        if value >= scale:
            return f"{value / scale:,.1f}".removesuffix(".0") + unit
    return f"{value:,}"


def time_label(stamp):
    label = stamp.isoformat(sep=" ")
    return f'<time datetime="{stamp.isoformat()}">{label}</time>'


def period_label(start, end):
    return (
        f'{time_label(start)} <span class="range-separator">→</span> {time_label(end)}'
    )


def stat_tile(label, value):
    return (
        f'<div class="tile"><dt>{label}</dt>'
        f'<dd title="{value:,} tokens">{compact(value)}</dd></div>'
    )


def interval_tiles(intervals, bounds):
    cards = []
    for number, (interval, start, end) in enumerate(
        zip(intervals, bounds, bounds[1:]), 1
    ):
        providers = interval["provider_totals"]
        total = sum(tokens["total"] for tokens in providers.values())
        excluding_reads = total - sum(
            tokens["cache_read"] for tokens in providers.values()
        )
        tiles = [
            stat_tile("Total tokens", total),
            stat_tile("Excluding cache reads", excluding_reads),
            *(
                stat_tile(PROVIDER_NAMES[key], tokens["total"])
                for key, tokens in providers.items()
            ),
        ]
        cards.append(
            f'<article class="interval"><h3>Interval {number}</h3>'
            f'<p class="period">{period_label(start, end)}</p>'
            f'<dl class="tiles">{"".join(tiles)}</dl></article>'
        )
    return "".join(cards)


def calendar_days(start, end):
    day = start.date()
    while day < end.date():
        yield day
        day += timedelta(days=1)
    if end.time() != time.min:
        yield day


def axis_step(peak):
    if peak <= 4:
        return 1
    rough = (peak + 3) // 4
    magnitude = 10 ** (len(str(rough)) - 1)
    return next(step * magnitude for step in (1, 2, 5, 10) if step * magnitude >= rough)


def daily_axis(peak, left, right, top, bottom):
    step = axis_step(peak)
    maximum = max(step, ((peak + step - 1) // step) * step)
    scale = (bottom - top) / maximum
    lines = []
    for value in range(0, maximum + 1, step):
        y = bottom - value * scale
        style = "grid" if value else "baseline"
        label = compact(value) if maximum >= 10_000 else f"{value:,}"
        lines.append(
            f'<line class="{style}" x1="{left}" x2="{right}" y1="{y:.2f}" y2="{y:.2f}"/>'
            f'<text x="{left - 8}" y="{y + 4:.2f}" text-anchor="end">{label}</text>'
        )
    return scale, "".join(lines)


def daily_mark(x, y, width, height, provider, rounded):
    radius = min(4, height, width / 2) if rounded else 0
    right = x + width
    return (
        f'<path class="mark {provider}" d="M{x:.2f},{y + height:.2f} V{y + radius:.2f} '
        f"Q{x:.2f},{y:.2f} {x + radius:.2f},{y:.2f} H{right - radius:.2f} "
        f'Q{right:.2f},{y:.2f} {right:.2f},{y + radius:.2f} V{y + height:.2f} Z"/>'
    )


def daily_chart(days, series, providers, bounds, metric):
    left, top, bottom = 58, 26, 206
    plot_width = max(624, len(days) * 32)
    band = plot_width / len(days)
    width = left + plot_width + 22
    bar_width = min(24, band - 2)
    scale, grid = daily_axis(
        max(map(sum, series)), left, left + plot_width, top, bottom
    )
    peaks = dict(zip(providers, map(max, zip(*series))))
    labeled = set()
    stacks, dates, rules = [], [], []
    for index, (day, values) in enumerate(zip(days, series)):
        x = left + (index + 0.5) * band
        y = bottom
        marks = []
        segments = [(key, value) for key, value in zip(providers, values) if value]
        for position, (key, value) in enumerate(segments):
            height = value * scale
            y -= height
            above = position + 1 < len(segments)
            gap = min(2, height / 2) if above else 0
            marks.append(
                daily_mark(
                    x - bar_width / 2, y + gap, bar_width, height - gap, key, not above
                )
            )
            if (
                len(providers) > 1
                and value == peaks[key]
                and key not in labeled
                and height - gap >= 20
            ):
                marks.append(
                    f'<text class="series-label" x="{x:.2f}" y="{y + (height + gap) / 2:.2f}">'
                    f"{PROVIDER_NAMES[key][0]}</text>"
                )
                labeled.add(key)
        details = [
            f"{value:,} tokens · {PROVIDER_NAMES[key]}"
            for key, value in zip(providers, values)
        ]
        if len(providers) > 1:
            details.append(f"{sum(values):,} tokens · Total")
        tip = escape("\n".join([str(day), *details]))
        accessible = escape(", ".join([str(day), *details]))
        stacks.append(
            f'<g class="daily-stack" role="img" tabindex="0" aria-label="{accessible}" data-tip="{tip}">'
            f'{"".join(marks)}<rect x="{x - band / 2:.2f}" y="{top}" width="{band:.2f}" '
            f'height="{bottom - top}" fill="transparent"/></g>'
        )
        if index % max(1, int(51 / band) + 1) == 0:
            dates.append(
                f'<text x="{x:.2f}" y="{bottom + 22}" text-anchor="middle">{day:%m/%d}</text>'
            )
    for number, split in enumerate(bounds[1:-1], 1):
        midnight = datetime.combine(split.date(), time.min, tzinfo=split.tzinfo)
        following = midnight + timedelta(days=1)
        fraction = (split.timestamp() - midnight.timestamp()) / (
            following.timestamp() - midnight.timestamp()
        )
        x = left + band * ((split.date() - days[0]).days + fraction)
        rules.append(
            f'<line class="split-rule" x1="{x:.2f}" x2="{x:.2f}" y1="{top}" y2="{bottom}">'
            f"<title>Split {number} · {split.isoformat()}</title></line>"
        )
    hidden = " hidden" if metric != "total" else ""
    patterns = "".join(
        f'<pattern id="{metric}-{key}" width="5" height="5" patternUnits="userSpaceOnUse" '
        f'patternTransform="rotate({angle})"><rect class="texture-base" width="5" height="5"/>'
        '<path class="texture-line" d="M0 0V5"/></pattern>'
        for key, angle in (("anthropic", 45), ("openai", 135))
    )
    return (
        f'<div class="scroll daily-plot" data-metric="{metric}"{hidden} tabindex="0" '
        f'role="region" aria-label="Daily token chart">'
        f'<svg height="240" viewBox="0 0 {width} 240" style="min-width:{width}px">'
        f"<defs>{patterns}</defs>"
        f'<text x="{left}" y="15">Tokens</text>{grid}{"".join(stacks)}'
        f"{''.join(rules)}{''.join(dates)}</svg></div>"
    )


def daily_table(days, providers, total, uncached):
    header = "".join(
        f'<th scope="col">{PROVIDER_NAMES[key]} total</th>'
        f'<th scope="col">{PROVIDER_NAMES[key]} excl. cache reads</th>'
        for key in providers
    )
    if len(providers) > 1:
        header += (
            '<th scope="col">Total</th><th scope="col">Total excl. cache reads</th>'
        )
    body = []
    for day, daily_total, daily_uncached in zip(days, total, uncached):
        cells = "".join(
            f"<td>{value:,}</td>"
            for pair in zip(daily_total, daily_uncached)
            for value in pair
        )
        if len(providers) > 1:
            cells += f"<td>{sum(daily_total):,}</td><td>{sum(daily_uncached):,}</td>"
        body.append(f'<tr><th scope="row">{day}</th>{cells}</tr>')
    return (
        '<details><summary>Daily values</summary><div class="scroll" tabindex="0" '
        'role="region" aria-label="Daily values"><table class="daily-table">'
        f'<thead><tr><th scope="col">Date</th>{header}</tr></thead>'
        f"<tbody>{''.join(body)}</tbody></table></div></details>"
    )


def daily_section(daily, bounds, providers):
    days = list(calendar_days(bounds[0], bounds[-1]))
    total, uncached = [], []
    for day in days:
        tokens = [daily.get((day, key)) for key in providers]
        total.append([row.total if row else 0 for row in tokens])
        uncached.append([row.total - row.cache_read if row else 0 for row in tokens])
    legend = (
        [
            f'<span><i class="swatch {key}"></i>{PROVIDER_NAMES[key]}</span>'
            for key in providers
        ]
        if len(providers) > 1
        else []
    )
    if len(bounds) > 2:
        legend.append('<span><i class="split-key"></i>Interval boundary</span>')
    single_provider = (
        f" · {PROVIDER_NAMES[providers[0]]}" if len(providers) == 1 else ""
    )
    return (
        f'<h2 id="daily-heading">Daily usage{single_provider}</h2>'
        '<fieldset class="metric"><legend>Daily metric</legend>'
        '<label><input name="metric" type="radio" value="total" checked> Total</label>'
        '<label><input name="metric" type="radio" value="uncached"> Excluding cache reads</label>'
        "</fieldset>"
        f'<div class="legend">{"".join(legend)}</div>'
        f"{daily_chart(days, total, providers, bounds, 'total')}"
        f"{daily_chart(days, uncached, providers, bounds, 'uncached')}"
        f"{daily_table(days, providers, total, uncached)}"
    )


def ranked_totals(rows, group):
    totals = Counter()
    for row in rows:
        key = row[group]
        if group == "pr":
            if not key:
                continue
            key = f"{key['repo']}#{key['number']}"
        totals[key or "Unattributed"] += row["total"]
    return sorted(totals.items(), key=lambda item: (-item[1], item[0]))


def ranked_chart(rows, group, heading):
    totals = ranked_totals(rows, group)
    if group != "model":
        leading, rest = totals[:10], totals[10:]
        if rest and group == "repo":
            leading.append(("Other", sum(value for _, value in rest)))
        totals = leading
    maximum = max((value for _, value in totals), default=0)
    items = []
    for label, value in totals:
        proportion = 100 * value / maximum if maximum else 0
        label = escape(label)
        tip = f"{label}&#10;{value:,} tokens"
        items.append(
            f'<li tabindex="0" data-tip="{tip}"><span>{label}</span>'
            f'<strong class="amount">{value:,}</strong>'
            f'<svg height="12" aria-hidden="true">'
            f'<svg width="{proportion:.6f}%" height="12" overflow="hidden">'
            '<rect class="mark" x="-4" height="12" rx="4"/>'
            "</svg></svg></li>"
        )
    values = (
        f'<ol class="rank-list">{"".join(items)}</ol>' if items else "<p>No data.</p>"
    )
    return f'<section class="panel"><h2>{heading}</h2>{values}</section>'


def pr_cell(pr):
    if not pr:
        return "<td>—</td>"
    ref = escape(f"{pr['repo']}#{pr['number']}")
    url = escape(f"https://github.com/{pr['repo']}/pull/{pr['number']}")
    return f'<td data-sort="{ref}"><a href="{url}">{ref}</a> {escape(pr["title"])}</td>'


def grouped_table(interval, number, token_columns):
    names = [
        "Provider",
        "Model",
        "Effort",
        "Repository",
        "PR",
        *(name for _, name in token_columns),
    ]
    total_sort = ' aria-sort="descending"'
    head = "".join(
        f'<th scope="col"{total_sort if name == "Total" else ""}>'
        f'<button type="button">{name}</button></th>'
        for name in names
    )
    rows = []
    for row in interval["rows"]:
        description = "".join(
            f"<td>{escape(row[key] or '—')}</td>"
            for key in ("provider", "model", "effort", "repo")
        )
        values = "".join(
            f'<td data-value="{row[key]}">{row[key]:,}</td>' for key, _ in token_columns
        )
        rows.append(f"<tr>{description}{pr_cell(row['pr'])}{values}</tr>")
    data = (
        f'<div class="scroll" tabindex="0" role="region" aria-label="Interval {number} grouped rows">'
        f'<table class="grouped"><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
        if rows
        else "<p>No data.</p>"
    )
    return (
        f"<details><summary>Interval {number} <span>· {len(rows):,} rows</span></summary>"
        f"{data}</details>"
    )


def write_html(path, intervals, daily, bounds, generated, token_columns):
    """Write a dashboard with complete grouped rows and exact daily values."""
    template = Template(
        Path(__file__).with_name("token_usage_report.html").read_text(encoding="utf-8")
    )
    providers = intervals[0]["provider_totals"]
    rows = [row for interval in intervals for row in interval["rows"]]
    document = template.substitute(
        period=period_label(bounds[0], bounds[-1]),
        generated=time_label(generated.replace(microsecond=0)),
        intervals=interval_tiles(intervals, bounds),
        daily=daily_section(daily, bounds, providers),
        ranked="".join(
            (
                ranked_chart(rows, "model", "By model"),
                ranked_chart(rows, "repo", "By repository · top 10 + other"),
                ranked_chart(rows, "pr", "By pull request · top 10"),
            )
        ),
        table="".join(
            grouped_table(interval, number, token_columns)
            for number, interval in enumerate(intervals, 1)
        ),
    )
    path.write_text(document, encoding="utf-8")
