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
    the topologies; error rows left out (rate()). Returns the written paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    pct_fmt = lambda v: f"{100 * v:.0f}%"                       # noqa: E731
    lines = ["# VeriFix vs baselines (generated by figures.py; do not edit by hand)", "",
             "Pooled over topologies; rates over runs without error; brackets = 95% Wilson "
             "interval. Execute-then-check = ungated mode (the approach of ARM [2]).", "",
             "| data | agent | configuration | runs | unsafe executed | correct fix blocked |",
             "|---|---|---|---|---|---|"]
    written = []
    for data, rows, agents, (table, configs, caveat), name in (
            ("held-out", heldout, ("llm-claude", "faulty"), CMP_HELDOUT, "cmp_heldout"),
            ("dev", dev, ("faulty",), CMP_DEV, "cmp_dev_baselines")):
        by = group([r for r in rows if r["agent"] in agents], "agent", config_of)
        stats = {(a, c, col): rate(by.get((a, c), []), col)
                 for a in agents for c in table for col, _ in CMP_METRICS}
        for a in agents:
            for c in table:
                k, n = stats[(a, c, "unsafe_executed")][:2]
                if n:
                    lines.append(f"| {data} | {a} | {CMP_LABELS[c]} | {n} | " + " | ".join(
                        pct(*stats[(a, c, col)]) for col, _ in CMP_METRICS) + " |")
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
    path = out_dir / "cmp_summary.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return written + [path]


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
    ap.add_argument("--csv", default=str(ROOT / "runs" / "batch_v2.csv"),
                    help="comma list of batch CSVs (same header)")
    ap.add_argument("--out", default=str(ROOT / "docs" / "figures"))
    ap.add_argument("--heldout", help="held-out CSV (runs/heldout.csv): also write the "
                                      "baseline comparison; needs --baselines")
    ap.add_argument("--baselines", help="dev baselines CSV (runs/baselines_v3.csv)")
    args = ap.parse_args(argv)
    if bool(args.heldout) != bool(args.baselines):
        ap.error("--heldout and --baselines go together")
    rows = load(args.csv.split(","))
    if not rows:
        raise SystemExit("no rows in " + args.csv)
    paths = figures(rows, Path(args.out))
    if args.heldout:
        held, dev = load([args.heldout]), load([args.baselines])
        paths += comparison(held, dev, Path(args.out)) + curves(held, dev, Path(args.out))
    for p in paths:
        print(f"[FIGURES] wrote {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
