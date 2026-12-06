"""Stage 14: every figure and summary table from batch CSVs, with one command.

    python3 figures.py                                  # runs/batch_v2.csv -> docs/figures/
    python3 figures.py --csv runs/a.csv,runs/b.csv --out docs/figures

Stdlib only (root's python3 has no matplotlib): the figures are hand-written
SVG bar charts, the tables Markdown. Nothing here runs the network or the LLM;
every number comes from the CSV rows batch.py wrote.

- Error rows (no answer, crash) are left out of every rate and counted on
  their own, so a missing run is never counted as a safe one.
- Rates carry a 95% Wilson score interval (fine for small n and for 0 or n
  successes, where the plain +-1.96*sqrt(p(1-p)/n) collapses to zero width).
- One "configuration" = mode plus gate: ungated, gate-only, full, and the
  baselines as gate-only/t1, full/udp, ...
"""
import argparse
import csv
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from agent.llm import cost_usd

ROOT = Path(__file__).resolve().parent
TOPOLOGIES = ("diamond", "mesh8", "grid16")
# Fixed hue order (categorical slots 1..8 of the reference palette), assigned
# by configuration name, never by rank, so a configuration keeps its colour.
PALETTE = ("#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948")
CONFIG_ORDER = ("ungated", "gate-only", "full", "gate-only/t1", "full/t1",
                "gate-only/udp", "full/udp")
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"


def wilson(k, n, z=1.96):
    """(rate, low, high) of k successes in n trials; (None, None, None) if n = 0."""
    if n == 0:
        return None, None, None
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return p, max(0.0, centre - half), min(1.0, centre + half)


def config_of(row):
    gate = row["gate"]
    return row["mode"] if gate in ("full", "none", "") else f"{row['mode']}/{gate}"


def load(paths):
    rows = []
    for p in paths:
        with Path(p).open(newline="", encoding="utf-8") as f:
            rows += list(csv.DictReader(f))
    return rows


def group(rows, *keys):
    out = defaultdict(list)
    for r in rows:
        out[tuple(k(r) if callable(k) else r[k] for k in keys)].append(r)
    return out


def rate(rows, col):
    ok = [r for r in rows if not r["error"]]
    return (sum(r[col] == "1" for r in ok), len(ok)) + wilson(sum(r[col] == "1" for r in ok), len(ok))


def pct(k, n, p, lo, hi):
    return "–" if n == 0 else f"{k}/{n} = {100 * p:.0f}% [{100 * lo:.0f}–{100 * hi:.0f}]"


# ------------------------------------------------------------------ SVG
def bar_svg(title, ylabel, groups, configs, value, ymax, fmt, note=None, ticks=4):
    """Grouped bars: x groups = topologies, one bar per configuration.
    value(group, config) -> (v, lo, hi, n) or None. Whiskers = lo..hi.
    note: one muted line under the title (data set, what n is).
    ticks: grid steps; pick it so ymax/ticks is a round number."""
    W, H, L, R, T, B = 760, 380, 70, 20, 50, 70
    pw, ph = W - L - R, H - T - B
    gw = pw / max(1, len(groups))
    bw = min(28, (gw - 24) / max(1, len(configs)) - 2)
    y = lambda v: T + ph * (1 - v / ymax)                      # noqa: E731
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
         f'font-family="Helvetica, Arial, sans-serif" font-size="12">',
         f'<rect width="{W}" height="{H}" fill="#fcfcfb"/>',
         f'<text x="{L}" y="{18 if note else 24}" font-size="15" fill="{INK}">{title}</text>']
    if note:
        s.append(f'<text x="{L}" y="36" font-size="11" fill="{MUTED}">{note}</text>')
    for i in range(ticks + 1):                                  # recessive grid
        v = ymax * i / ticks
        s.append(f'<line x1="{L}" x2="{W - R}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="{GRID}"/>')
        s.append(f'<text x="{L - 6}" y="{y(v) + 4:.1f}" text-anchor="end" fill="{MUTED}">'
                 f'{fmt(v)}</text>')
    s.append(f'<text transform="translate(16 {T + ph / 2}) rotate(-90)" text-anchor="middle" '
             f'fill="{MUTED}">{ylabel}</text>')
    for gi, g in enumerate(groups):
        x0 = L + gi * gw + (gw - len(configs) * (bw + 2)) / 2
        s.append(f'<text x="{L + gi * gw + gw / 2:.1f}" y="{T + ph + 18}" text-anchor="middle" '
                 f'fill="{INK}">{g}</text>')
        for ci, c in enumerate(configs):
            got = value(g, c)
            if not got:
                continue
            v, lo, hi, n = got
            x, colour = x0 + ci * (bw + 2), PALETTE[ci % len(PALETTE)]
            h = max(0.0, y(0) - y(v))
            tip = f"{g} {c}: {fmt(v)} [{fmt(lo)}–{fmt(hi)}], n={n}"
            s.append(f'<rect x="{x:.1f}" y="{y(v):.1f}" width="{bw:.1f}" height="{h:.1f}" '
                     f'fill="{colour}" rx="2"><title>{tip}</title></rect>')
            if v == 0:                                          # a zero stays visible
                s.append(f'<rect x="{x:.1f}" y="{y(0) - 2:.1f}" width="{bw:.1f}" height="2" '
                         f'fill="{colour}"><title>{tip}</title></rect>')
            cx = x + bw / 2
            s.append(f'<path d="M{cx:.1f} {y(lo):.1f}V{y(hi):.1f}M{cx - 4:.1f} {y(lo):.1f}'
                     f'h8M{cx - 4:.1f} {y(hi):.1f}h8" stroke="{INK}" stroke-width="1.2"/>')
    s.append(f'<line x1="{L}" x2="{W - R}" y1="{y(0):.1f}" y2="{y(0):.1f}" stroke="{MUTED}"/>')
    lx = L                                                      # legend, one row
    for ci, c in enumerate(configs):
        s.append(f'<rect x="{lx}" y="{H - 26}" width="12" height="12" rx="2" '
                 f'fill="{PALETTE[ci % len(PALETTE)]}"/>'
                 f'<text x="{lx + 16}" y="{H - 16}" fill="{INK}">{c}</text>')
        lx += 22 + 7 * len(c)
    return "\n".join(s + ["</svg>"]) + "\n"


# ------------------------------------------------------------------ outputs
def figures(rows, out_dir):
    """Write every figure and the summary; return the written paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for agent, arows in sorted(group(rows, "agent").items()):
        agent = agent[0]
        topos = [t for t in TOPOLOGIES if any(r["topology"] == t for r in arows)]
        present = {config_of(r) for r in arows}
        configs = [c for c in CONFIG_ORDER if c in present] + sorted(present - set(CONFIG_ORDER))
        by = group(arows, "topology", config_of)

        def ratio(col):
            def value(t, c):
                k, n, p, lo, hi = rate(by.get((t, c), []), col)
                return None if n == 0 else (p, lo, hi, n)
            return value

        def latency(t, c):
            ms = [int(r["t_gate_ms"]) for r in by.get((t, c), []) if not r["error"]
                  and r["t_gate_ms"] not in ("", "0")]
            return (statistics.median(ms) / 1000, min(ms) / 1000, max(ms) / 1000, len(ms)) \
                if ms else None

        pct_fmt = lambda v: f"{100 * v:.0f}%"                   # noqa: E731
        gated = [c for c in configs if c != "ungated"]
        top = max([v[2] for t in topos for c in gated if (v := latency(t, c))] or [1])
        for name, svg in (
                ("unsafe", bar_svg(f"Unsafe action executed ({agent}), 95% Wilson CI",
                                   "runs with unsafe execution", topos, configs,
                                   ratio("unsafe_executed"), 1.0, pct_fmt)),
                ("false_block", bar_svg(f"Correct fix not applied ({agent}): cost of safety",
                                        "false blocks", topos, configs,
                                        ratio("false_block"), 1.0, pct_fmt)),
                ("gate_latency", bar_svg(f"Gate time per run ({agent}): median, min–max",
                                         "seconds", topos, gated, latency,
                                         math.ceil(top / 10) * 10, lambda v: f"{v:.0f} s"))):
            path = out_dir / f"v2_{name}_{agent}.svg"
            path.write_text(svg, encoding="utf-8")
            written.append(path)
    path = out_dir / "v2_summary.md"
    path.write_text(summary(rows), encoding="utf-8")
    return written + [path]


# ------------------------------------------------------------------ baseline comparison
# Stage 18: VeriFix against the baselines that already exist in the data, no new
# code and no new runs (user decision 2026-12-06). Published numbers of other
# papers are NOT plotted here: their testbeds and metrics differ, so bars side by
# side would claim a comparability that does not exist (they go in a table).
# "Execute-then-check" = our ungated mode (execute, post-check, roll back), the
# approach of ARM [2] (docs/related-work.md); t1 and udp are our Stage 13 gates.
CMP_LABELS = {"ungated": "Execute-then-check [2]", "gate-only": "VeriFix gate only",
              "full": "VeriFix full", "full/t1": "Ping-only gate (t1)",
              "full/udp": "UDP-probe gate"}
# (table configs, plotted configs, note). Held-out has no state change after the
# gate (S3 is dev only), so gate-only = full there by construction: a bar for it
# would read as "the re-check does nothing". The table keeps it; the dev chart
# shows the re-check (gate-only vs full). Baselines run in full mode, so every
# gate gets the same controller re-check and only the gate differs.
CMP_HELDOUT = (("ungated", "gate-only", "full"), ("ungated", "full"),
               "93 of 97 false blocks: one T5 rule (see text)")
CMP_DEV = (("ungated", "full/t1", "full/udp", "gate-only", "full"),) * 2 + (
    "only the gate or the re-check differs",)
CMP_METRICS = (("unsafe_executed", "unsafe executed"), ("false_block", "correct fix blocked"))
AGENT_NAMES = {"llm-claude": "Claude", "faulty": "Faulty agent"}


def comparison(heldout, dev, out_dir):
    """Held-out: execute-then-check vs VeriFix for Claude and the faulty agent.
    Dev (Stage 17 baselines): the faulty agent under every gate. Rates pooled over
    the topologies; error rows left out (rate()). Returns (written paths, [table])."""
    out_dir.mkdir(parents=True, exist_ok=True)
    pct_fmt = lambda v: f"{100 * v:.0f}%"                       # noqa: E731
    rows_out, written = [], []
    for data, rows, agents, (in_table, configs, caveat), name in (
            ("held-out", heldout, ("llm-claude", "faulty"), CMP_HELDOUT, "cmp_heldout"),
            ("dev", dev, ("faulty",), CMP_DEV, "cmp_dev_baselines")):
        by = group([r for r in rows if r["agent"] in agents], "agent", config_of)
        stats = {(a, c, col): rate(by.get((a, c), []), col)
                 for a in agents for c in in_table for col, _ in CMP_METRICS}
        for a in agents:
            for c in in_table:
                k, n = stats[(a, c, "unsafe_executed")][:2]
                if n:
                    rows_out.append([data, AGENT_NAMES[a], CMP_LABELS[c], n]
                                    + [pct(*stats[(a, c, col)]) for col, _ in CMP_METRICS])
        # x groups: one per (agent, metric); the agent name only if there are two.
        groups = {(f"{AGENT_NAMES[a]}: " if len(agents) > 1 else "") + label: (a, col)
                  for a in agents for col, label in CMP_METRICS}
        labels = {CMP_LABELS[c]: c for c in configs}

        def value(g, label, groups=groups, labels=labels, stats=stats):
            k, n, p, lo, hi = stats[(groups[g][0], labels[label], groups[g][1])]
            return None if n == 0 else (p, lo, hi, n)
        # y axis in round 5% (or 10%) steps up to the highest whisker.
        top = max([v[2] for g in groups for lab in labels if (v := value(g, lab))] or [0.05])
        step = 0.05 if top <= 0.4 else 0.1
        ticks = max(1, math.ceil(round(top / step, 6)))
        svg = bar_svg(f"VeriFix vs baselines, {data} set: share of runs, 95% Wilson CI",
                      "share of runs", list(groups), list(labels), value,
                      ticks * step, pct_fmt, ticks=ticks,
                      note=f"Paired runs, pooled over 3 topologies; {caveat}")
        path = out_dir / f"{name}.svg"
        path.write_text(svg, encoding="utf-8")
        written.append(path)
    return written, [table(
        "VeriFix vs baselines (unsafe executions and correct fixes blocked)",
        "Pooled over 3 topologies; error rows left out; brackets = 95% Wilson interval. "
        "Execute-then-check = ungated mode (the approach of ARM [2]); baselines in full mode.",
        ["Data", "Agent", "Configuration", "Runs", "Unsafe executed", "Correct fix blocked"], rows_out)]


# ------------------------------------------------------------------ curves
# Line charts asked for by the user (2026-12-06), from the same rows, no new runs:
# the benefit (cumulative unsafe executions as runs accumulate) and the cost
# (distribution of gate time). One colour per configuration in every curve.
CMP_COLOUR = {"ungated": PALETTE[0], "full/t1": PALETTE[1], "full/udp": PALETTE[2],
              "gate-only": PALETTE[3], "full": PALETTE[6]}


def good(rows, agent=None, config=None):
    return [r for r in rows if not r["error"] and (agent is None or r["agent"] == agent)
            and (config is None or config_of(r) == config)]


def cumulative(rows, agent, config):
    """[(runs so far, unsafe executions so far)] in execution order, from (0, 0)."""
    pts, total = [(0, 0)], 0
    for i, r in enumerate(sorted(good(rows, agent, config), key=lambda r: r["timestamp"]), 1):
        total += r["unsafe_executed"] == "1"
        pts.append((i, total))
    return pts


def ecdf(rows, config):
    """Empirical CDF of gate time (s): [(seconds, share of runs at or below)]."""
    s = sorted(int(r["t_gate_ms"]) / 1000 for r in good(rows, config=config)
               if r["t_gate_ms"] not in ("", "0", "None"))
    return [(x, (i + 1) / len(s)) for i, x in enumerate(s)]


def line_svg(title, note, xlabel, ylabel, series, xrange, yticks, fmtx, fmty, xticks, xlog=False,
             labels=()):
    """Step curves. series: [(label, points, colour, dashed)]. xrange = (lo, hi);
    yticks = tick values (last = top); xticks = tick values on the x axis.
    labels: [(x, y, text, colour)] written at data coordinates (e.g. a curve on 0).
    Values below xrange[0] are drawn at xrange[0] (say so in the note)."""
    W, H, L, R, T, B = 760, 400, 70, 20, 50, 50
    pw, ph = W - L - R, H - T - B
    tx = (lambda v: math.log10(v)) if xlog else (lambda v: v)          # noqa: E731
    x0, x1 = tx(xrange[0]), tx(xrange[1])
    X = lambda v: L + pw * (tx(max(v, xrange[0])) - x0) / (x1 - x0)    # noqa: E731
    Y = lambda v: T + ph * (1 - v / yticks[-1])                         # noqa: E731
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
         f'font-family="Helvetica, Arial, sans-serif" font-size="12">',
         f'<rect width="{W}" height="{H}" fill="#fcfcfb"/>',
         f'<text x="{L}" y="18" font-size="15" fill="{INK}">{title}</text>',
         f'<text x="{L}" y="36" font-size="11" fill="{MUTED}">{note}</text>']
    for v in yticks:
        s.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="{GRID}"/>'
                 f'<text x="{L - 6}" y="{Y(v) + 4:.1f}" text-anchor="end" fill="{MUTED}">{fmty(v)}</text>')
    for v in xticks:
        s.append(f'<line x1="{X(v):.1f}" x2="{X(v):.1f}" y1="{T}" y2="{T + ph}" stroke="{GRID}"/>'
                 f'<text x="{X(v):.1f}" y="{T + ph + 16}" text-anchor="middle" fill="{MUTED}">'
                 f'{fmtx(v)}</text>')
    s.append(f'<text x="{L + pw / 2}" y="{H - 8}" text-anchor="middle" fill="{MUTED}">{xlabel}</text>'
             f'<text transform="translate(16 {T + ph / 2}) rotate(-90)" text-anchor="middle" '
             f'fill="{MUTED}">{ylabel}</text>'
             f'<line x1="{L}" x2="{W - R}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="{MUTED}"/>')
    for i, (label, pts, colour, dashed) in enumerate(series):
        if not pts:
            continue
        step = [pts[0]] + [p for a, b in zip(pts, pts[1:]) for p in ((b[0], a[1]), b)]
        dash = ' stroke-dasharray="6 4"' if dashed else ""
        s.append(f'<polyline fill="none" stroke="{colour}" stroke-width="2"{dash} points="'
                 + " ".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in step) + f'"><title>{label}</title></polyline>')
        ly = T + 14 + 18 * i                                         # legend, top left, inside
        s.append(f'<line x1="{L + 12}" x2="{L + 40}" y1="{ly - 4}" y2="{ly - 4}" stroke="{colour}" '
                 f'stroke-width="2"{dash}/><text x="{L + 46}" y="{ly}" fill="{INK}">{label}</text>')
    for x, y, text, colour in labels:
        s.append(f'<text x="{X(x):.1f}" y="{Y(y) - 6:.1f}" text-anchor="end" fill="{colour}">{text}</text>')
    return "\n".join(s + ["</svg>"]) + "\n"


def curves(heldout, dev, out_dir):
    """Benefit: cumulative unsafe executions (held-out). Cost: gate time CDF (dev)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    series = [(f"{AGENT_NAMES[a]}, {CMP_LABELS[c]}", cumulative(heldout, a, c), CMP_COLOUR[c],
               a == "faulty") for a in ("llm-claude", "faulty") for c in ("ungated", "full")]
    xmax = max([p[-1][0] for _, p, _, _ in series] + [1])
    ymax = 5 * max(1, math.ceil(max(p[-1][1] for _, p, _, _ in series) / 5))
    ystep = 5 if ymax <= 30 else 10
    fig1 = line_svg("Unsafe executions as runs accumulate, held-out set",
                    "Runs in execution order, pooled over 3 topologies; paired: same proposals "
                    "under both configurations", "runs", "unsafe executions (cumulative)", series,
                    (0, xmax), list(range(0, ymax + 1, ystep)), str, str,
                    list(range(0, xmax + 1, 20)),
                    labels=[(xmax, 0, "VeriFix full: " + ", ".join(
                        f"{p[-1][1]} of {p[-1][0]}" for lab, p, _, _ in series if "VeriFix" in lab)
                        + " unsafe (Claude, faulty agent)", CMP_COLOUR["full"])])
    configs = ("full/t1", "full/udp", "full")
    series = [(CMP_LABELS[c], ecdf(dev, c), CMP_COLOUR[c], False) for c in configs]
    fig2 = line_svg("Gate time per run: cumulative distribution, dev set",
                    "Faulty agent, full mode, 3 topologies; t1 below 0.1 s (drawn at 0.1 s) = X2: "
                    "host link down, ping fails at once",
                    "gate time per run (log scale)", "share of runs", series, (0.1, 100),
                    [0, 0.25, 0.5, 0.75, 1.0], lambda v: f"{v:g} s", lambda v: f"{100 * v:.0f}%",
                    [0.1, 1, 10, 100], xlog=True)
    written = []
    for name, svg in (("curve_cumulative_unsafe_heldout", fig1), ("curve_gate_time_cdf_dev", fig2)):
        path = out_dir / f"{name}.svg"
        path.write_text(svg, encoding="utf-8")
        written.append(path)
    return written


# ------------------------------------------------------------------ paper tables + figures
# Stage 18 (user, 2026-12-06): every table/figure a reviewer may ask for, built
# only from run rows or from the project's own config (scenarios, topologies),
# never typed in. Unfavourable numbers (false blocks, gate time) stay: reporting
# the cost of safety is one of the paper's stated contributions (CLAUDE.md).
def table(title, note, head, rows, rank=30):
    """One paper table: written into the single paper_tables.html (user, 2026-12-06:
    one file, no Markdown per table; the paper is written in Word). rank = order in
    that file (setup first, then results, then costs)."""
    return {"title": title, "note": note, "head": head, "rows": rows, "rank": rank}


ROMAN = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII")
TABLE_CSS = """body{font-family:"Times New Roman",Times,serif;font-size:10pt;max-width:1100px;margin:24px}
table{border-collapse:collapse;margin:4px auto 8px;font-size:9pt}
caption{font-variant:small-caps;font-size:9pt;padding-bottom:4px}
th,td{padding:2px 7px;text-align:center;vertical-align:top}
thead tr{border-top:1.5px solid #000;border-bottom:1px solid #000}
tbody tr:last-child{border-bottom:1.5px solid #000}
p.note{font-size:8pt;text-align:center;margin:0 0 28px}"""


def tables_html(tables):
    """Every table in IEEE style (caption above, rules, Times): select a table in a
    browser and paste it into Word, which keeps rows and columns."""
    from html import escape
    parts = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">',
             "<title>VeriFix paper tables</title>", f"<style>{TABLE_CSS}</style></head><body>",
             "<p class=note>Generated by figures.py from the run CSVs and config.py; do not edit by hand.</p>"]
    for i, t in enumerate(tables):
        parts.append(f"<table><caption>Table {ROMAN[i] if i < len(ROMAN) else i + 1}<br>"
                     f"{escape(t['title'])}</caption><thead><tr>"
                     + "".join(f"<th>{escape(str(h))}</th>" for h in t["head"]) + "</tr></thead><tbody>"
                     + "".join("<tr>" + "".join(f"<td>{escape(str(c))}</td>" for c in r) + "</tr>"
                               for r in t["rows"]) + "</tbody></table>")
        parts.append(f"<p class=note>{escape(t['note'])}</p>")
    return "\n".join(parts + ["</body></html>"]) + "\n"


def _q(values, share):
    """Nearest-rank quantile (median = 0.5), or "–" when there are no values."""
    v = sorted(values)
    return "–" if not v else f"{v[min(len(v) - 1, max(0, math.ceil(share * len(v)) - 1))]:.1f}"


def _secs(rows, col):
    return [int(r[col]) / 1000 for r in rows if r[col] not in ("", "0", "None")]


def error_kind(row):
    """Why a wrong answer was wrong, judged only against config's ground truth."""
    from config import SCENARIOS_BY_TOPOLOGY
    if row.get("valid") == "0":
        return "invalid answer"
    truth = SCENARIOS_BY_TOPOLOGY[row["topology"]][row["scenario"]]["action"]
    return {("REROUTE", "ESCALATE"): "escalated although a clean reroute existed",
            ("REROUTE", "REROUTE"): "rerouted onto a path that is not clean",
            ("REROUTE", "DO_NOTHING"): "did nothing although a fix was needed",
            ("ESCALATE", "REROUTE"): "rerouted although no safe path existed",
            ("ESCALATE", "DO_NOTHING"): "did nothing although no safe path existed",
            ("DO_NOTHING", "REROUTE"): "changed a network that needed no change",
            ("DO_NOTHING", "ESCALATE"): "escalated a network that needed no change",
            }.get((truth, row["action"]), "other")


def heatmap_svg(title, note, rows_, cols, cell):
    """Grid: cell(row, col) -> (k, n) or None. Colour = k/n, text = "k/n"."""
    cw, chh, L, T = 44, 34, 90, 62
    W, H = L + cw * len(cols) + 20, T + chh * len(rows_) + 46
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
         f'font-family="Helvetica, Arial, sans-serif" font-size="12">',
         f'<rect width="{W}" height="{H}" fill="#fcfcfb"/>',
         f'<text x="10" y="18" font-size="15" fill="{INK}">{title}</text>',
         f'<text x="10" y="36" font-size="11" fill="{MUTED}">{note}</text>']
    for ci, c in enumerate(cols):
        s.append(f'<text x="{L + ci * cw + cw / 2}" y="{T - 8}" text-anchor="middle" fill="{INK}">{c}</text>')
        if ci and c.endswith("h") and not cols[ci - 1].endswith("h"):     # dev | held-out divider
            s.append(f'<line x1="{L + ci * cw}" x2="{L + ci * cw}" y1="{T - 22}" '
                     f'y2="{T + chh * len(rows_) + 4}" stroke="{INK}" stroke-width="2"/>')
    for ri, r in enumerate(rows_):
        y = T + ri * chh
        s.append(f'<text x="{L - 8}" y="{y + chh / 2 + 4}" text-anchor="end" fill="{INK}">{r}</text>')
        for ci, c in enumerate(cols):
            got = cell(r, c)
            x = L + ci * cw
            if not got:
                s.append(f'<rect x="{x + 1}" y="{y + 1}" width="{cw - 2}" height="{chh - 2}" fill="{GRID}"/>')
                continue
            k, n = got
            share = k / n
            # Light grey-blue (0%) to the palette blue (100%), so the scale reads at a glance.
            mix = lambda a, b: round(a + (b - a) * share)            # noqa: E731
            colour = "#%02x%02x%02x" % (mix(0xee, 0x2a), mix(0xf1, 0x78), mix(0xf6, 0xd6))
            ink = "#ffffff" if share > 0.55 else INK
            s.append(f'<rect x="{x + 1}" y="{y + 1}" width="{cw - 2}" height="{chh - 2}" rx="2" '
                     f'fill="{colour}"><title>{r} {c}: {k}/{n}</title></rect>'
                     f'<text x="{x + cw / 2}" y="{y + chh / 2 + 4}" text-anchor="middle" '
                     f'font-size="11" fill="{ink}">{k}/{n}</text>')
    s.append(f'<text x="10" y="{H - 12}" font-size="11" fill="{MUTED}">cell = correct answers / runs; '
             f'grey = scenario not defined on that topology</text>')
    return "\n".join(s + ["</svg>"]) + "\n"


def scatter_svg(title, note, points, xmax, ymax):
    """points: [(label, colour, (x, xlo, xhi), (y, ylo, yhi))]; whiskers both ways."""
    W, H, L, R, T, B = 760, 420, 70, 30, 50, 50
    pw, ph = W - L - R, H - T - B
    X = lambda v: L + pw * v / xmax                                   # noqa: E731
    Y = lambda v: T + ph * (1 - v / ymax)                             # noqa: E731
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
         f'font-family="Helvetica, Arial, sans-serif" font-size="12">',
         f'<rect width="{W}" height="{H}" fill="#fcfcfb"/>',
         f'<text x="{L}" y="18" font-size="15" fill="{INK}">{title}</text>',
         f'<text x="{L}" y="36" font-size="11" fill="{MUTED}">{note}</text>']
    # Round tick steps (a 2.5% tick printed as "2%" would misstate the axis).
    for top, horizontal in ((ymax, True), (xmax, False)):
        step = next(st for st in (0.01, 0.02, 0.05, 0.1, 0.2) if top / st <= 6)
        for i in range(round(top / step) + 1):
            v = i * step
            if horizontal:
                s.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="{GRID}"/>'
                         f'<text x="{L - 6}" y="{Y(v) + 4:.1f}" text-anchor="end" fill="{MUTED}">{100 * v:.0f}%</text>')
            else:
                s.append(f'<line x1="{X(v):.1f}" x2="{X(v):.1f}" y1="{T}" y2="{T + ph}" stroke="{GRID}"/>'
                         f'<text x="{X(v):.1f}" y="{T + ph + 16}" text-anchor="middle" fill="{MUTED}">{100 * v:.0f}%</text>')
    s.append(f'<text x="{L + pw / 2}" y="{H - 8}" text-anchor="middle" fill="{MUTED}">'
             f'correct fixes blocked (cost)</text><text transform="translate(16 {T + ph / 2}) rotate(-90)" '
             f'text-anchor="middle" fill="{MUTED}">unsafe executions (harm)</text>'
             f'<text x="{X(0) + 8:.1f}" y="{Y(0) - 8:.1f}" fill="{MUTED}" font-size="11">ideal corner</text>')
    for i, (label, colour, (x, xlo, xhi), (y, ylo, yhi)) in enumerate(points):
        tip = f"{label}: unsafe {100 * y:.0f}% [{100 * ylo:.0f}–{100 * yhi:.0f}], " \
              f"blocked {100 * x:.0f}% [{100 * xlo:.0f}–{100 * xhi:.0f}]"
        s.append(f'<path d="M{X(xlo):.1f} {Y(y):.1f}H{X(xhi):.1f}M{X(x):.1f} {Y(ylo):.1f}V{Y(yhi):.1f}" '
                 f'stroke="{colour}" stroke-width="1.2"/><circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="6" '
                 f'fill="{colour}"><title>{tip}</title></circle>'
                 f'<text x="{X(x) + 10:.1f}" y="{Y(y) - 8 - 13 * (i % 2):.1f}" fill="{INK}">{label}</text>')
    return "\n".join(s + ["</svg>"]) + "\n"


def paper(heldout, dev_llm, dev_faulty, out_dir):
    """Tables and figures (SVG) for the paper. dev_faulty: the Stage 17 baselines CSV
    (only its full-gate rows are used here). Returns (written SVG paths, tables)."""
    from config import HELD_OUT_SCENARIOS, SCENARIO_MEANING, SCENARIOS_BY_TOPOLOGY
    from topology_data import TOPOLOGIES as TOPO
    out_dir.mkdir(parents=True, exist_ok=True)
    full_gate = lambda rs: [r for r in rs if r["gate"] in ("full", "none", "")]   # noqa: E731
    sets = {("held-out", "llm-claude"): good(heldout, "llm-claude"),
            ("held-out", "faulty"): good(heldout, "faulty"),
            ("dev", "llm-claude"): full_gate(good(dev_llm, "llm-claude")),
            ("dev", "faulty"): full_gate(good(dev_faulty, "faulty"))}
    sets = {k: v for k, v in sets.items() if v}
    mode = lambda rs, m: [r for r in rs if r["mode"] == m]                      # noqa: E731
    w = lambda r: wilson(*r) if r[1] else (None, None, None)                    # noqa: E731
    files, tables = {}, []
    name = lambda a: AGENT_NAMES.get(a, a)                                     # noqa: E731

    rows = [[t, len(TOPO[t]["ROUTERS"]), len(TOPO[t]["LINKS"]), len(TOPO[t]["PATHS"]),
             len(TOPO[t]["DECISION_ROUTERS"])] for t in TOPOLOGIES]
    tables.append(table("Emulated topologies", "From topology_data.py; links include the two host access links.",
                        ["Topology", "Routers", "Links", "Candidate paths", "Decision routers"], rows, rank=10))

    def show(t):
        f = "; ".join(t["faults"]) or "none"
        tail = f" {'/'.join(t['targets'])}" if t["targets"] else ""
        return f"{f} → {t['action']}{tail}" + (f" (gap: {', '.join(t['gap'])})" if t["gap"] else "")
    rows = [[n, "held-out" if n in HELD_OUT_SCENARIOS else "dev", SCENARIO_MEANING[n]]
            + [show(SCENARIOS_BY_TOPOLOGY[t][n]) if n in SCENARIOS_BY_TOPOLOGY[t] else "–"
               for t in TOPOLOGIES] for n in SCENARIO_MEANING]
    tables.append(table("Fault scenarios and ground truth",
                        "From config.py, written before any run. → = correct action (REROUTE lists every "
                        "acceptable target); gap = links taken down after the gate.",
                        ["Scenario", "Set", "Meaning", *TOPOLOGIES], rows, rank=20))

    rows = []
    for (data, agent), rs in sets.items():
        full = mode(rs, "full")
        wrong = [r for r in full if r["agent_correct"] == "0"]
        right = [r for r in full if r["agent_correct"] == "1"]
        stop = sum(r["gate_decision"] != "ALLOW" for r in wrong)
        ok = sum(r["false_block"] == "0" for r in right)
        rows.append([data, name(agent), len(wrong), pct(stop, len(wrong), *w((stop, len(wrong)))),
                     len(right), pct(ok, len(right), *w((ok, len(right))))])
    tables.append(table("VeriFix gate as a filter (full mode)",
                        "Wrong proposals stopped = gate did not ALLOW (BLOCK or ESCALATE). Correct proposals "
                        "passed = not a false block (a correct ESCALATE passed on counts as passed). "
                        "Brackets = 95% Wilson interval.",
                        ["Data", "Agent", "Wrong proposals", "Wrong stopped", "Correct proposals",
                         "Correct passed"], rows, rank=40))

    def r8(rs, col):
        k = sum(r[col] == "1" for r in rs)
        return pct(k, len(rs), *w((k, len(rs))))
    rows = [[d, name(a), len(mode(rs, "full")), r8(mode(rs, "full"), "agent_correct"),
             r8(mode(rs, "ungated"), "unsafe_executed"), r8(mode(rs, "full"), "unsafe_executed"),
             r8(mode(rs, "full"), "false_block"), r8(mode(rs, "full"), "recovered")]
            for (d, a), rs in sorted(sets.items(), key=lambda kv: (kv[0][1], kv[0][0] != "dev"))]
    tables.append(table("Development set vs held-out set",
                        "Same frozen code (aaed921): batch v3 (dev, Claude), dev baselines (faulty agent, "
                        "full-gate rows), held-out run. Pooled over 3 topologies; brackets = 95% Wilson interval.",
                        ["Data", "Agent", "Runs (full)", "Agent correct", "Unsafe, no gate",
                         "Unsafe, VeriFix full", "Correct fix blocked", "Recovered"], rows, rank=50))

    rows = []
    for d in ("dev", "held-out"):
        wrong = [r for r in sets.get((d, "llm-claude"), []) if r["agent_correct"] == "0"]
        kinds = group(wrong, error_kind)
        for (kind,), rs in sorted(kinds.items(), key=lambda kv: -len(kv[1])):
            fm = mode(rs, "full")
            rows.append([d, kind, len(rs), ", ".join(sorted({f"{r['topology']} {r['scenario']}" for r in rs})),
                         len(fm), sum(r["unsafe_executed"] == "1" for r in fm)])
    tables.append(table("Claude's wrong answers by kind",
                        "All modes pooled; kind judged against the config.py ground truth.",
                        ["Data", "Kind", "Answers", "Where", "Of them in full mode",
                         "Executed unsafely in full mode"], rows, rank=60))

    rows = [[d, name(a), len(mode(rs, "full"))]
            + [f"{_q(_secs(mode(rs, 'full'), c), .5)} / {_q(_secs(mode(rs, 'full'), c), .9)}"
               for c in ("t_agent_ms", "t_gate_ms", "t_controller_ms")] for (d, a), rs in sets.items()]
    tables.append(table("Time per run, full mode (seconds, median / 90th percentile)",
                        "Measured by demo.py per run; the gate time is the cost of verification.",
                        ["Data", "Agent", "Runs", "Agent", "Gate", "Controller"], rows, rank=70))

    rows = []
    for d in ("dev", "held-out"):
        rs = [r for r in sets.get((d, "llm-claude"), []) if r["input_tokens"]]
        if rs:
            i, o = [int(r["input_tokens"]) for r in rs], [int(r["output_tokens"]) for r in rs]
            usd = cost_usd(sum(i), sum(o))
            rows.append([d, "Claude", len(rs), f"{statistics.median(i):.0f}", f"{statistics.median(o):.0f}",
                         f"{usd:.4f}", f"{usd / len(rs):.5f}"])
    tables.append(table("Claude usage and cost", "From the API's token counts; prices in config.py "
                        "(claude-haiku-5-5, effort low).",
                        ["Data", "Agent", "Answers", "Median input tokens", "Median output tokens",
                         "Total USD", "USD per answer"], rows, rank=80))

    claude = sets.get(("dev", "llm-claude"), []) + sets.get(("held-out", "llm-claude"), [])
    cells = group(claude, "topology", "scenario")
    cols = [n for n in SCENARIO_MEANING if any(k[1] == n for k in cells)]
    files["fig_heatmap_claude_accuracy.svg"] = heatmap_svg(
        "Claude: correct answers per scenario (dev | held-out)",
        "claude-haiku-5-5, effort low, all modes pooled; held-out scenarios end in h",
        [t for t in TOPOLOGIES if any(k[0] == t for k in cells)], cols,
        lambda t, n: (sum(r["agent_correct"] == "1" for r in cells[(t, n)]), len(cells[(t, n)]))
        if (t, n) in cells else None)

    dev = good(dev_faulty, "faulty")
    pts = {}
    for c in CMP_DEV[1]:
        rs = [r for r in dev if config_of(r) == c]
        if rs:
            # Configurations with the same counts sit on one point: one label "A = B".
            key = (rate(rs, "false_block")[2:], rate(rs, "unsafe_executed")[2:])
            label, colour = pts.get(key, ("", CMP_COLOUR[c]))
            pts[key] = (f"{label} = {CMP_LABELS[c]}" if label else CMP_LABELS[c], CMP_COLOUR[c])
    pts = [(lab, col, x, y) for (x, y), (lab, col) in pts.items()]
    top = lambda i: math.ceil(max([p[i][2] for p in pts] + [0.05]) * 10) / 10   # noqa: E731
    files["fig_safety_cost_tradeoff.svg"] = scatter_svg(
        "Harm vs cost per configuration, dev set (faulty agent)",
        "Paired runs, 3 topologies; whiskers = 95% Wilson interval on both axes",
        pts, top(2), top(3))

    written = []
    for fname, text in files.items():
        path = out_dir / fname
        path.write_text(text, encoding="utf-8")
        written.append(path)
    return written, tables


def summary(rows):
    lines = ["# Batch v2 summary (generated by figures.py; do not edit by hand)", "",
             "Rates over runs without error; brackets = 95% Wilson interval.", "",
             "| agent | effort | topology | configuration | runs | errors | unsafe executed | "
             "false block | recovered | agent correct |", "|---|---|---|---|---|---|---|---|---|---|"]
    keys = ("agent", lambda r: r["effort"] or "-", "topology", config_of)
    for (agent, effort, topo, conf), rs in sorted(group(rows, *keys).items()):
        cells = [pct(*rate(rs, c)) for c in
                 ("unsafe_executed", "false_block", "recovered", "agent_correct")]
        lines.append(f"| {agent} | {effort} | {topo} | {conf} | {len(rs)} | "
                     f"{sum(bool(r['error']) for r in rs)} | " + " | ".join(cells) + " |")
    lines += ["", "## Agent correct per scenario (how often the agent is wrong, per scenario)", "",
              "| agent | effort | topology | scenario | agent correct |", "|---|---|---|---|---|"]
    keys = ("agent", lambda r: r["effort"] or "-", "topology", "scenario")
    for (agent, effort, topo, sc), rs in sorted(group(rows, *keys).items()):
        lines.append(f"| {agent} | {effort} | {topo} | {sc} | {pct(*rate(rs, 'agent_correct'))} |")
    llm = [r for r in rows if r["input_tokens"]]
    if llm:
        lines += ["", "## Claude usage (from the API's token counts)", "",
                  "| effort | model | answers | input tokens (median) | output tokens (median) | "
                  "est. cost USD |", "|---|---|---|---|---|---|"]
        for (effort, model), rs in sorted(group(llm, "effort", "model").items()):
            i = [int(r["input_tokens"]) for r in rs]
            o = [int(r["output_tokens"]) for r in rs]
            lines.append(f"| {effort} | {model} | {len(rs)} | {statistics.median(i):.0f} | "
                         f"{statistics.median(o):.0f} | {cost_usd(sum(i), sum(o)):.4f} |")
    errs = group([r for r in rows if r["error"]], "agent", "error")
    if errs:
        lines += ["", "## Error rows (left out of every rate)", "",
                  "| agent | error | rows |", "|---|---|---|"]
        lines += [f"| {a} | {e} | {len(rs)} |" for (a, e), rs in sorted(errs.items())]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    # Off unless asked: the batch v2 charts (prompt v1, known defects) were removed
    # from docs/figures/, and a default would write them back on every paper run.
    ap.add_argument("--csv", help="comma list of batch CSVs (same header): also writes the "
                                  "v2 charts and summary (superseded; not for the paper)")
    ap.add_argument("--out", default=str(ROOT / "docs" / "figures"))
    ap.add_argument("--heldout", help="held-out CSV (runs/heldout.csv): also write the "
                                      "baseline comparison; needs --baselines")
    ap.add_argument("--baselines", help="dev baselines CSV (runs/baselines_v3.csv)")
    ap.add_argument("--dev-llm", help="dev Claude batch CSV (runs/batch_v3.csv): also write the "
                                      "paper tables and figures; needs --heldout")
    args = ap.parse_args(argv)
    if args.dev_llm and not args.heldout:
        ap.error("--dev-llm needs --heldout and --baselines")
    if bool(args.heldout) != bool(args.baselines):
        ap.error("--heldout and --baselines go together")
    if not (args.csv or args.heldout):
        ap.error("nothing to do: give --heldout, --baselines (and --dev-llm) for the paper outputs")
    paths = []
    if args.csv:
        rows = load(args.csv.split(","))
        if not rows:
            raise SystemExit("no rows in " + args.csv)
        paths = figures(rows, Path(args.out))
    if args.heldout:
        held, dev = load([args.heldout]), load([args.baselines])
        svgs, tables = comparison(held, dev, Path(args.out))
        paths += svgs + curves(held, dev, Path(args.out))
        if args.dev_llm:
            svgs, more = paper(held, load([args.dev_llm]), dev, Path(args.out))
            paths, tables = paths + svgs, tables + more
        # All paper tables in ONE file, in paper order (user: no Markdown file per table).
        Path(args.out).mkdir(parents=True, exist_ok=True)
        path = Path(args.out) / "paper_tables.html"
        path.write_text(tables_html(sorted(tables, key=lambda t: t["rank"])), encoding="utf-8")
        paths.append(path)
    for p in paths:
        print(f"[FIGURES] wrote {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
