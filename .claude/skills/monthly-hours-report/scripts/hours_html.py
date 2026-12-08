"""Render an offline, Polish-language monthly dashboard with inline charts."""

from html import escape
from math import ceil

MONTHS = (
    "Styczeń",
    "Luty",
    "Marzec",
    "Kwiecień",
    "Maj",
    "Czerwiec",
    "Lipiec",
    "Sierpień",
    "Wrzesień",
    "Październik",
    "Listopad",
    "Grudzień",
)
WEEKDAYS = dict(
    zip(
        ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
        ("pon.", "wt.", "śr.", "czw.", "pt.", "sob.", "niedz."),
    )
)
SOURCES = {
    "transcript": "Transkrypt",
    "history": "Historia wejść",
    "none": "Brak wpisów",
}
OTHER = "Pozostałe"
UNASSIGNED_COORDINATION = "koordynacja (nieprzypisane)"
LIGHT = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2")
DARK = ("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef")
DARK_TOKENS = """
color-scheme:dark; --page:#0b0b0b; --surface:#191919; --ink:#efefef;
--muted:#adadad; --grid:#303030; --baseline:#565656; --weekend:#9c9c9c;
--weekend-bg:#252525; --focus:#a5cafe; --positive:#72d588;
"""

CSS = """
*{box-sizing:border-box}
:root{
  color-scheme:light; --page:#f9f9f9; --surface:#fff; --ink:#191919;
  --muted:#626262; --grid:#e7e7e7; --baseline:#b1b1b1; --weekend:#6b6b6b;
  --weekend-bg:#f1f1f1; --focus:#1757ac; --positive:#006c10;
}
body{margin:0;color:var(--ink);background:var(--page);font:1rem/1.5 system-ui,sans-serif}
main{max-width:1152px;margin:auto;padding:38px 28px 52px}
header{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:start;gap:12px;margin-bottom:24px}
h1,h2,p,dl{margin:0}
h1{font-size:clamp(1.65rem,5vw,2.6rem);line-height:1.15;letter-spacing:-.035em}
h2{font-size:1.21rem;letter-spacing:-.015em}
.subtitle{color:var(--muted);margin-top:7px;font-size:.94rem}
select{font:inherit;color:var(--ink);background:var(--surface);border:1px solid var(--baseline);border-radius:6px;padding:4px 8px}
a{color:var(--focus)}
.tiles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-bottom:16px}
.tile,.panel{border:1px solid var(--grid);border-radius:12px;background:var(--surface)}
.tile{padding:14px 16px;min-width:0}
.tile dt{color:var(--muted);font-size:.86rem}
.tile dd{margin:0;font-size:clamp(1.35rem,3.8vw,2.12rem);font-weight:650;letter-spacing:-.035em;white-space:nowrap}
.tile .hero{font-size:clamp(2rem,5vw,3rem);line-height:1.12}
.tile small{display:block;color:var(--muted);font-size:.78rem}
.positive{color:var(--positive)}
.panel{margin-top:16px;padding:20px;min-width:0}
.scroller,.table-scroll{overflow:auto;margin-top:9px}
.scroller svg{display:block;width:100%;min-width:660px;max-width:1000px;margin:auto}
.scroll-note{display:none;font-size:.8rem;color:var(--muted);margin-top:8px}
.axis{fill:var(--muted);font-size:12px;font-variant-numeric:tabular-nums}
.gridline,.baseline,.reference line{stroke-width:1;vector-effect:non-scaling-stroke}
.gridline{stroke:var(--grid)}
.baseline{stroke:var(--baseline)}
.reference line{stroke:var(--muted)}
.reference text{fill:var(--ink)}
.weekend-bg{fill:var(--weekend-bg)}
.mark{fill:var(--series-1)}
.mark.weekend{fill:var(--weekend)}
.hit{fill:transparent;pointer-events:all}
[data-tip]:hover .mark,[data-tip]:focus-visible .mark{filter:brightness(1.16)}
[data-tip]:focus-visible,summary:focus-visible,.table-scroll:focus-visible,.scroller:focus-visible{
  outline:2px solid var(--focus);outline-offset:-2px
}
.legend{display:flex;gap:6px 16px;flex-wrap:wrap;padding:0;margin:10px 0 0;list-style:none;color:var(--muted);font-size:.82rem}
.legend li{display:flex;align-items:center;gap:6px;overflow-wrap:anywhere}
.swatch{display:inline-block;flex:none;width:11px;height:9px;border-radius:2px;background:var(--key,var(--series-1))}
.ranking{margin:10px 0 0;padding:0;list-style:none}
.ranking li{display:grid;grid-template-columns:minmax(110px,2fr) minmax(30px,3fr) 5.2rem;align-items:center;min-height:31px;gap:10px}
.ranking li span:first-child{overflow-wrap:anywhere;font-size:.89rem}
.ranking li span:last-child{text-align:right;font-size:.85rem;font-variant-numeric:tabular-nums}
.ranking svg{display:block;width:100%;height:15px;border-left:1px solid var(--baseline)}
.ranking-more summary{cursor:pointer;margin-top:10px}
table{width:100%;border-collapse:collapse;font-size:.87rem}
th,td{padding:8px 10px;text-align:left;border-bottom:1px solid var(--grid)}
thead th{color:var(--muted);font-weight:600;white-space:nowrap}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
tbody .weekend{background:var(--weekend-bg)}
tbody th{font-weight:550;white-space:nowrap}
td.project{min-width:11rem;overflow-wrap:anywhere}
td.project summary{cursor:pointer}
td.project ul{padding-left:1.1rem;margin:6px 0}
.notes p{margin-top:8px;color:var(--muted);font-size:.91rem}
.tip{position:fixed;z-index:2;max-width:min(350px,calc(100vw - 16px));white-space:pre-line;overflow-wrap:anywhere;
  pointer-events:none;padding:8px 11px;border:1px solid var(--baseline);border-radius:8px;background:var(--surface);
  color:var(--ink);box-shadow:0 5px 16px #0002;font-size:.83rem;line-height:1.35}
@media(max-width:720px){
  main{padding:22px 12px 32px}.tiles{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
  .tile,.panel{padding:12px}.scroll-note{display:block}
  .ranking li{grid-template-columns:minmax(92px,2fr) minmax(25px,1fr) 4.4rem;gap:6px}
}
@media(forced-colors:active){
  .mark{fill:CanvasText}.mark.weekend{fill:GrayText}.swatch{background:CanvasText}
}
"""

JS = """
const theme = document.querySelector('#theme');
theme.addEventListener('change', () => {
  if (theme.value === 'system') delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme.value;
});
const tip = document.querySelector('.tip');
function showTip(element, x, y) {
  tip.textContent = element.dataset.tip;
  tip.hidden = false;
  tip.style.left = Math.max(8, Math.min(x + 12, innerWidth - tip.offsetWidth - 8)) + 'px';
  tip.style.top = Math.max(8, Math.min(y + 12, innerHeight - tip.offsetHeight - 8)) + 'px';
}
function hideTip() { tip.hidden = true; }
for (const mark of document.querySelectorAll('[data-tip]')) {
  const atMark = () => {
    const box = mark.getBoundingClientRect();
    showTip(mark, box.left + box.width / 2, box.top);
  };
  mark.addEventListener('pointermove', event => showTip(mark, event.clientX, event.clientY));
  mark.addEventListener('pointerleave', hideTip);
  mark.addEventListener('focus', atMark);
  mark.addEventListener('blur', hideTip);
  mark.addEventListener('click', atMark);
}
document.addEventListener('keydown', event => { if (event.key === 'Escape') hideTip(); });
document.addEventListener('pointerdown', event => {
  if (!event.target.closest('[data-tip]')) hideTip();
});
document.addEventListener('scroll', hideTip, true);
"""


def format_hours(value, signed=False):
    formatted = f"{value:+.2f}" if signed else f"{value:.2f}"
    return f"{formatted.replace('.', ',').replace('-', '−')} h"


def series_tokens(colors):
    return "".join(f"--series-{i}:{color};" for i, color in enumerate(colors, 1))


def theme_css():
    dark = DARK_TOKENS + series_tokens(DARK)
    return (
        CSS + f":root{{{series_tokens(LIGHT)}}}"
        f"@media(prefers-color-scheme:dark){{:root:where(:not([data-theme=light])){{{dark}}}}}"
        f":root[data-theme=dark]{{{dark}}}"
    )


def tip_attributes(text):
    safe = escape(text)
    return f'tabindex="0" data-tip="{safe}" aria-label="{safe}"'


def project_label(name):
    return "Bez katalogu" if name == "(unknown)" else name


def group_projects(projects, limit):
    # None denotes an aggregate and cannot collide with a project name.
    names = list(projects)
    retained = names[:limit]
    if UNASSIGNED_COORDINATION in projects and UNASSIGNED_COORDINATION not in retained:
        retained[-1] = UNASSIGNED_COORDINATION
    return retained + ([None] if len(names) > limit else [])


def grouped_values(projects, groups):
    other = sum(value for name, value in projects.items() if name not in groups)
    return [other if name is None else projects.get(name, 0) for name in groups]


def group_label(name):
    return OTHER if name is None else project_label(name)


def dispatcher_note(value):
    return f" (w tym z dyspozytora {format_hours(value / 3600)})" if value else ""


def legend(items):
    return (
        '<ul class="legend" aria-label="Legenda">'
        + "".join(
            f'<li><span class="swatch" style="--key:var(--{color})"></span>{escape(name)}</li>'
            for name, color in items
        )
        + "</ul>"
    )


def column(x, bottom, height, width, attributes):
    if height <= 0:
        return ""
    top = bottom - height
    radius = min(4, height / 2, width / 2)
    return (
        f'<path {attributes} d="M{x:.2f},{bottom:.2f}V{top + radius:.2f}'
        f"Q{x:.2f},{top:.2f} {x + radius:.2f},{top:.2f}H{x + width - radius:.2f}"
        f"Q{x + width:.2f},{top:.2f} {x + width:.2f},{top + radius:.2f}"
        f'V{bottom:.2f}Z"/>'
    )


def daily_chart(result, stacked=False):
    days = result["days"]
    groups = group_projects(result["totals"]["project_seconds"], 6) if stacked else []
    width, height = 840, 252
    left, right, top, baseline = 38, 37, 11, 220
    step = (width - left - right) / len(days)
    bar_width = min(19, step * 0.69)
    standard = result["standard_hours_per_day"] if not stacked else 0
    maximum = max(8, standard, max(day["seconds"] / 3600 for day in days))
    tick_size = max(2, 2 * ceil(maximum / 12))
    plot_max = ceil(maximum / tick_size) * tick_size
    scale = (baseline - top) / plot_max

    background, axes, marks = [], [], []
    for value in range(0, plot_max + 1, tick_size):
        y = baseline - value * scale
        kind = "baseline" if value == 0 else "gridline"
        axes.append(
            f'<line class="{kind}" x1="{left}" x2="{width - right}" y1="{y:.2f}" y2="{y:.2f}"/>'
            f'<text class="axis" x="{left - 7}" y="{y + 4:.2f}" text-anchor="end">{value}</text>'
        )
    for i, day in enumerate(days):
        start = left + i * step
        center = start + step / 2
        x = center - bar_width / 2
        weekend = day["weekend"]
        if weekend:
            background.append(
                f'<rect class="weekend-bg" x="{start:.2f}" y="{top}" width="{step:.2f}" '
                f'height="{baseline - top + 22}"/>'
            )
        label = f"{day['date']} · {WEEKDAYS[day['dow']]}"
        value = format_hours(day["hours"])
        painted = []
        tooltip = [label, f"{value}  Łącznie"]
        if stacked:
            values = grouped_values(day["project_seconds"], groups)
            dispatcher = grouped_values(
                day.get("dispatcher_project_seconds", {}), groups
            )
            cumulative = 0.0
            for slot, (name, part, share) in enumerate(
                zip(groups, values, dispatcher), 1
            ):
                tooltip.append(
                    f"{format_hours(part / 3600)}  {group_label(name)}{dispatcher_note(share)}"
                )
                if not part:
                    continue
                segment = part / 3600 * scale
                bottom = baseline - cumulative
                # Leave the baseline exact and use a surface gap between visible segments.
                gap = min(2, segment / 2) if cumulative else 0
                painted.append(
                    f'<rect class="mark" fill="var(--series-{slot})" '
                    f'style="fill:var(--series-{slot})" x="{x:.2f}" '
                    f'y="{bottom - segment:.2f}" width="{bar_width:.2f}" '
                    f'height="{segment - gap:.2f}"/>'
                )
                cumulative += segment
        else:
            cls = 'class="mark weekend"' if weekend else 'class="mark"'
            painted.append(
                column(x, baseline, day["seconds"] / 3600 * scale, bar_width, cls)
            )
            tooltip += [
                f"{format_hours(day['claude_hours'])}  Claude osobno",
                f"{format_hours(day['codex_hours'])}  Codex osobno",
            ]
        description = "\n".join(tooltip)
        marks.append(
            f"<g {tip_attributes(description)}>{''.join(painted)}"
            f'<rect class="hit" x="{start:.2f}" y="{top}" width="{step:.2f}" height="{height - top}"/>'
            f'<text class="axis" x="{center:.2f}" y="{baseline + 16}" text-anchor="middle">'
            f"{int(day['date'][-2:])}</text></g>"
        )
    reference = ""
    if not stacked:
        y = baseline - standard * scale
        reference = (
            f'<g class="reference" pointer-events="none"><line x1="{left}" x2="{width - right}" '
            f'y1="{y:.2f}" y2="{y:.2f}"/>'
            f'<text class="axis" x="{width - right + 4}" y="{y + 4:.2f}">{standard:g} h</text></g>'
        )
    title = (
        "Godziny według dnia i projektu" if stacked else "Łączne godziny według dnia"
    )
    categories = (
        [(group_label(name), f"series-{i}") for i, name in enumerate(groups, 1)]
        if stacked
        else [
            ("Poniedziałek–piątek", "series-1"),
            ("Weekend", "weekend"),
        ]
    )
    return (
        (legend(categories) if len(categories) > 1 else "")
        + '<p class="scroll-note">Przewiń wykres w poziomie, aby zobaczyć wszystkie daty.</p>'
        + f'<div class="scroller" tabindex="0" aria-label="{title}"><svg role="group" '
        f'aria-label="{title} (godziny)" viewBox="0 0 {width} {height}">'
        f"{''.join(background + axes + marks)}{reference}</svg></div>"
    )


def project_ranking(projects, dispatcher):
    groups = group_projects(projects, 12)
    maximum = max(projects.values(), default=0)
    if not maximum:
        return '<p class="subtitle">Brak czasu do przypisania.</p>'

    def ranking(names):
        rows = []
        for name in names:
            value = projects[name]
            label = project_label(name)
            formatted = format_hours(value / 3600)
            description = (
                f"{label}\n{formatted}{dispatcher_note(dispatcher.get(name, 0))}"
            )
            width = value / maximum * 100
            rows.append(
                f"<li {tip_attributes(description)}><span>{escape(label)}</span>"
                f'<svg aria-hidden="true"><rect class="mark" width="{width:.4f}%" height="15" rx="4"/>'
                f'<rect class="mark" width="{min(width, 1):.4f}%" height="15"/></svg>'
                f"<span>{formatted}</span></li>"
            )
        return f'<ul class="ranking">{"".join(rows)}</ul>'

    result = ranking(name for name in groups if name is not None)
    if None in groups:
        remaining = [name for name in projects if name not in groups]
        total = format_hours(sum(projects[name] for name in remaining) / 3600)
        result += (
            f'<details class="ranking-more"><summary>{OTHER} projekty · {total}</summary>'
            f"{ranking(remaining)}</details>"
        )
    return result


def daily_table(days):
    rows = []
    for day in days:
        others = day["project_seconds"]
        dispatcher = day.get("dispatcher_project_seconds", {})
        top = escape(project_label(day["top_project"])) if day["top_project"] else "—"
        if others:
            details = "".join(
                f"<li>{escape(project_label(name))} · {format_hours(value / 3600)}"
                f"{dispatcher_note(dispatcher.get(name, 0))}</li>"
                for name, value in others.items()
            )
            top = f"<details><summary>{top}</summary><ul>{details}</ul></details>"
        kind = ' class="weekend"' if day["weekend"] else ""
        rows.append(
            f'<tr{kind}><th scope="row">{day["date"]}</th><td>{WEEKDAYS[day["dow"]]}</td>'
            f'<td class="num"><strong>{format_hours(day["hours"])}</strong></td>'
            f'<td class="num">{format_hours(day["claude_hours"])}</td>'
            f'<td class="num">{format_hours(day["codex_hours"])}</td>'
            f'<td>{SOURCES[day["claude_source"]]}</td><td class="project">{top}</td></tr>'
        )
    headers = [
        ("Data", ""),
        ("Dzień", ""),
        ("Łącznie", "num"),
        ("Claude", "num"),
        ("Codex", "num"),
        ("Źródło Claude", ""),
        ("Projekt z największym udziałem", ""),
    ]
    head = "".join(
        f'<th scope="col" class="{kind}">{label}</th>' for label, kind in headers
    )
    return (
        '<div class="table-scroll" role="region" tabindex="0" aria-label="Godziny dzienne">'
        f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
    )


def render_html(result):
    totals = result["totals"]
    projects = totals["project_seconds"]
    dispatcher = totals.get("dispatcher_project_seconds", {})
    period = f"{MONTHS[result['month'] - 1]} {result['year']}"
    norm = str(result["standard_hours_per_day"]).replace(".", ",")
    mode = "Claude Code i Codex" if result["codex_included"] else "Claude Code"
    fallback = result["history_fallback_days"]
    fallback_text = (
        f"Historia wejść Claude uzupełniła {len(fallback)} dni ({', '.join(fallback)})."
        if fallback
        else "Historia wejść Claude nie dostarczyła zdarzeń zastępczych w tym miesiącu."
    )
    tiles = (
        ("Łącznie", format_hours(totals["total_hours"]), "hero", mode),
        (
            "Norma miesięczna",
            format_hours(totals["monthly_limit_hours"]),
            "",
            f"{totals['workdays']} dni × {norm} h",
        ),
        (
            "Nadgodziny",
            format_hours(totals["overtime_hours"], signed=True),
            "positive" if totals["overtime_hours"] > 0 else "",
            "",
        ),
        ("W weekendy", format_hours(totals["weekend_hours"]), "", "Soboty i niedziele"),
    )
    tile_html = "".join(
        f'<div class="tile"><dt>{title}</dt><dd class="{kind}">{value}</dd>'
        f"{f'<small>{note}</small>' if note else ''}</div>"
        for title, value, kind, note in tiles
    )
    return f"""<!doctype html>
<html lang="pl"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Czas pracy · {period}</title><style>{theme_css()}</style>
<main>
<header><div><h1>Czas pracy · {period}</h1>
<p class="subtitle">{escape(result["timezone"])} · próg przerwy {result["gap_min"]} min</p></div>
<label>Motyw <select id="theme"><option value="system">Systemowy</option>
<option value="light">Jasny</option><option value="dark">Ciemny</option></select></label></header>
<dl class="tiles" aria-label="Podsumowanie miesiąca">{tile_html}</dl>
<section class="panel"><h2>Godziny dziennie</h2>{daily_chart(result)}</section>
<section class="panel"><h2>Godziny według projektu</h2>{project_ranking(projects, dispatcher)}</section>
<section class="panel"><h2>Udział projektów w kolejnych dniach</h2>{daily_chart(result, stacked=True)}</section>
<section class="panel"><h2>Rozliczenie dzienne</h2>
<p class="subtitle">Claude i Codex pokazują czasy osobne, które mogą się pokrywać. Rozwiń projekt, aby zobaczyć podział dnia.</p>
<p class="scroll-note">Przewiń tabelę w poziomie, aby zobaczyć źródło i projekt.</p>
{daily_table(result["days"])}</section>
<section class="panel notes"><h2>Zakres pomiaru</h2>
<p>{fallback_text} Historia może pomijać część wpisów, w tym wejścia z Remote Control.
Transkrypty Claude podlegają retencji. Braki w logach Codex ograniczają pomiar.</p>
<p>Czas powstaje między kolejnymi zdarzeniami w limicie przerwy. Pojedynczy prompt daje 0 minut.
Czas odcinka trafia do projektu wcześniejszego promptu. W sesjach dyspozytora podział wynika z odniesień w prompcie i wywołaniach narzędzi.
Odcinki przez północ dzielą się według dat lokalnych.
Norma obejmuje poniedziałki–piątki, bez korekty na święta.</p>
</section></main><div class="tip" role="tooltip" hidden></div><script>{JS}</script></html>
"""
