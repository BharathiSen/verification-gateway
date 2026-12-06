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
        paths += comparison(load([args.heldout]), load([args.baselines]), Path(args.out))
    for p in paths:
        print(f"[FIGURES] wrote {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
