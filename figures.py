"""The paper's figures and tables, from the batch CSVs, with one command.

    python3 figures.py --heldout runs/heldout.csv --baselines runs/baselines_v3.csv \
        --dev-llm runs/batch_v3.csv

Writes into docs/figures/. Stdlib only (root's python3 has no matplotlib): the
figures are hand-written SVG, the tables one HTML file. Nothing here runs the
network or the LLM; every number comes from the CSV rows batch.py wrote.

- Error rows (no answer, crash) are left out of every rate and counted on
  their own, so a missing run is never counted as a safe one.
- Rates carry a 95% Wilson score interval (fine for small n and for 0 or n
  successes, where the plain +-1.96*sqrt(p(1-p)/n) collapses to zero width).
- One "configuration" = mode plus gate: ungated, gate-only, full, and the
  baselines as gate-only/t1, full/udp, ...
"""
import argparse
import csv
import json
import math
import re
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
CMP_LABELS = {"ungated": "Execute-then-check [2]", "gate-only": "VeriFix gate only",
              "full": "VeriFix full", "full/t1": "Ping-only gate (t1)",
              "full/udp": "UDP-probe gate"}
# Configurations listed in the comparison table. Baselines run in full mode, so
# every gate gets the same controller re-check and only the gate differs.
CMP_HELDOUT = ("ungated", "gate-only", "full")
CMP_DEV = ("ungated", "full/t1", "full/udp", "gate-only", "full")
CMP_METRICS = (("unsafe_executed", "unsafe executed"), ("false_block", "correct fix blocked"))
AGENT_NAMES = {"llm-claude": "Claude", "faulty": "Faulty agent"}


def comparison(heldout, dev):
    """Table only. Held-out: execute-then-check vs VeriFix for Claude and the faulty
    agent. Dev (Stage 17 baselines): the faulty agent under every gate. Rates pooled
    over the topologies; error rows left out (rate())."""
    rows_out = []
    for data, rows, agents, configs in (("held-out", heldout, ("llm-claude", "faulty"), CMP_HELDOUT),
                                        ("dev", dev, ("faulty",), CMP_DEV)):
        by = group([r for r in rows if r["agent"] in agents], "agent", config_of)
        for a in agents:
            for c in configs:
                stats = [rate(by.get((a, c), []), col) for col, _ in CMP_METRICS]
                if stats[0][1]:
                    rows_out.append([data, AGENT_NAMES[a], CMP_LABELS[c], stats[0][1]] + [pct(*s) for s in stats])
    return [table(
        "VeriFix vs baselines (unsafe executions and correct fixes blocked)",
        "Pooled over 3 topologies; error rows left out; brackets = 95% Wilson interval. "
        "Execute-then-check = ungated mode (the approach of ARM [2]); baselines in full mode.",
        ["Data", "Agent", "Configuration", "Runs", "Unsafe executed", "Correct fix blocked"], rows_out)]


# ------------------------------------------------------------------ shared by the figures
# Colour rule (CLAUDE.md): blue = VeriFix (light = tests only), greys = other methods.
CMP_COLOUR = {"ungated": "#8c8c8c", "full/t1": "#bdbdbd", "full/udp": "#555555",
              "gate-only": "#86b6ef", "full": "#2a78d6"}


def good(rows, agent=None, config=None):
    return [r for r in rows if not r["error"] and (agent is None or r["agent"] == agent)
            and (config is None or config_of(r) == config)]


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


# The three tables the paper uses, in paper order: start of the full title -> file,
# IEEE caption, and width in inches (3.5 = one column, 7.16 = both columns).
PAPER_TABLES = (
    ("Fault scenarios", "table1_fault_scenarios.html", "Fault Scenarios and Correct Actions", 3.5),
    ("VeriFix vs baselines", "table2_verifix_vs_baselines.html", "VeriFix Compared With Baselines", 7.16),
    ("VeriFix gate as a filter", "table3_gate_as_filter.html", "VeriFix Gate as a Filter", 3.5),
)
CONFIG_NAMES = {"Execute-then-check [2]": "No check", "Ping-only gate (t1)": "Ping test only",
                "VeriFix gate only": "VeriFix tests only", "VeriFix full": "Full VeriFix"}
ACTION_NAMES = {"REROUTE": "Reroute", "ESCALATE": "Escalate", "DO_NOTHING": "Do nothing"}


def _short(cell):
    """'12/140 = 9% [5\u201314]' -> '12/140, 9% [5\u201314]'."""
    return str(cell).replace(" = ", ", ")


def paper_version(t):
    """(head, rows, note) of one full table, cut down to what fits an IEEE page."""
    if t["title"].startswith("Fault scenarios"):
        rows = []
        for name, split, meaning, *cells in t["rows"]:
            acts = {}                                       # action -> topologies
            for topo, cell in zip(t["head"][3:], cells):
                if "\u2192" in cell:
                    word = cell.split("\u2192")[1].split()[0]
                    acts.setdefault(ACTION_NAMES.get(word, word), []).append(topo)
            correct = next(iter(acts)) if len(acts) == 1 else \
                "; ".join(f"{a} ({', '.join(where)})" for a, where in acts.items())
            rows.append([name, meaning[:1].upper() + meaning[1:], correct])
        return (["Scenario", "Fault injected", "Correct action"], rows,
                "Names ending in h are held-out scenarios, not used during development.")
    if t["title"].startswith("VeriFix vs"):
        # The UDP variant is VeriFix with other probes, not a baseline: left out.
        rows = [[d.capitalize(), a, CONFIG_NAMES.get(c, c), n, _short(u), _short(b)]
                for d, a, c, n, u, b in t["rows"] if not c.startswith("UDP")]
        return (["Data", "Agent", "Method", "Runs", "Unsafe actions executed", "Correct fixes blocked"], rows,
                "Brackets: 95% Wilson interval (%). Dev: development scenarios.")
    rows = [[d.capitalize(), a, _short(stopped), _short(passed)] for d, a, _, stopped, _, passed in t["rows"]]
    return (["Data", "Agent", "Wrong proposals stopped", "Correct proposals passed"], rows,
            "Full VeriFix. Brackets: 95% Wilson interval (%). Dev: development scenarios.")


def ieee_html(number, caption, width, t):
    """One table as IEEE sets it: 'TABLE I' and the title in small capitals above,
    8 pt Times, horizontal rules only. Styles are inline so Word keeps them on paste."""
    from html import escape
    head, rows, note = paper_version(t)
    font = "font-family:'Times New Roman',serif;font-size:8pt"
    centre = f"{font};text-align:center;margin:0"

    def cells(tag, values, extra):
        return "".join(f'<{tag} style="{font};padding:1.5pt 3pt;vertical-align:middle;{extra};'
                       f'text-align:{"left" if len(str(v)) > 28 else "center"};'
                       f'white-space:{"nowrap" if len(str(v)) <= 12 else "normal"}">{escape(str(v))}</{tag}>'
                       for v in values)

    body = []
    for i, r in enumerate(rows):
        rule = "border-bottom:1pt solid black" if i == len(rows) - 1 else "border:none"
        body.append("<tr>" + cells("td", r, rule) + "</tr>")
    return "\n".join([
        "<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">',
        f"<title>Table {ROMAN[number]}</title></head><body style=\"margin:16px\">",
        f'<div style="width:{width}in">',
        f'<p style="{centre}">TABLE {ROMAN[number]}</p>',
        f'<p style="{centre};font-variant:small-caps;margin-bottom:4pt">{escape(caption)}</p>',
        f'<table style="border-collapse:collapse;width:{width}in">',
        "<thead><tr>" + cells("th", head, "border-top:1pt solid black;border-bottom:0.5pt solid black;"
                              "font-weight:bold") + "</tr></thead>",
        "<tbody>" + "".join(body) + "</tbody></table>",
        f'<p style="{font};margin:3pt 0 0">{escape(note)}</p>', "</div></body></html>"]) + "\n"




def tables_html(tables, first=0):
    """Every table in IEEE style (caption above, rules, Times): select a table in a
    browser and paste it into Word, which keeps rows and columns."""
    from html import escape
    parts = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">',
             "<title>VeriFix paper tables</title>", f"<style>{TABLE_CSS}</style></head><body>",
             "<p class=note>Generated by figures.py from the run CSVs and config.py; do not edit by hand.</p>"]
    for i, t in enumerate(tables, first):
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


def paper(heldout, dev_llm, dev_faulty):
    """Tables for the paper. dev_faulty: the Stage 17 baselines CSV (only its
    full-gate rows are used here)."""
    from config import HELD_OUT_SCENARIOS, SCENARIO_MEANING, SCENARIOS_BY_TOPOLOGY
    from topology_data import TOPOLOGIES as TOPO
    full_gate = lambda rs: [r for r in rs if r["gate"] in ("full", "none", "")]   # noqa: E731
    sets = {("held-out", "llm-claude"): good(heldout, "llm-claude"),
            ("held-out", "faulty"): good(heldout, "faulty"),
            ("dev", "llm-claude"): full_gate(good(dev_llm, "llm-claude")),
            ("dev", "faulty"): full_gate(good(dev_faulty, "faulty"))}
    sets = {k: v for k, v in sets.items() if v}
    mode = lambda rs, m: [r for r in rs if r["mode"] == m]                      # noqa: E731
    w = lambda r: wilson(*r) if r[1] else (None, None, None)                    # noqa: E731
    tables = []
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

    return tables


# ------------------------------------------------------------------ detection + switch time
# User request 2026-12-10: "probability of false detection" and "time taken to switch".
# RAM is NOT plotted: no run ever recorded memory, and numbers that did not come
# from a run are never drawn (CLAUDE.md rule 5).
DET_CONFIGS = ("ungated", "full/t1", "full/udp", "gate-only", "full")   # order = layers added


def detection(dev):
    """Per configuration, dev baselines (faulty agent, same seed => same proposals in
    every configuration, checked: 0 of 90 run keys differ):
    false alarm = correct proposals that were blocked; miss = runs where executing
    without any check was unsafe (ungated) and this configuration executed it too."""
    rs = good(dev, "faulty")
    key = lambda r: (r["topology"], r["scenario"], r["repeat"])            # noqa: E731
    harmful = {key(r) for r in rs if config_of(r) == "ungated" and r["unsafe_executed"] == "1"}
    out = {}
    for c in DET_CONFIGS:
        x = [r for r in rs if config_of(r) == c]
        corr = [r for r in x if r["agent_correct"] == "1"]
        fa = (sum(r["false_block"] == "1" for r in corr), len(corr))
        h = [r for r in x if key(r) in harmful]
        miss = (sum(r["unsafe_executed"] == "1" for r in h), len(h))
        if x:
            out[c] = {"false alarm": fa, "miss": miss}
    return out


STEPS = (("telemetry", "telemetry"), ("agent", "agent"), ("gate", "gate"), ("recheck", "re-check"),
         ("switch", "path switch"), ("post", "post-check"))


def step_times(rows, logs_dir):
    """RECOVERED runs only (a path switch happened and worked): ms per step from the
    run's JSON log, matched to its CSV row by start time."""
    by_ts = {r["timestamp"]: r for r in rows if not r["error"]}
    out = defaultdict(list)
    for f in sorted(Path(logs_dir).glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        r = by_ts.get(d.get("started_at"))
        c = d.get("controller") or {}
        if not r or c.get("result") != "RECOVERED":
            continue
        t = d["timings_ms"]
        out[(r["agent"], config_of(r))].append({
            "telemetry": t["telemetry"], "agent": t["agent"], "gate": t["gate"],
            "recheck": (c.get("recheck") or {}).get("ms", 0), "switch": c.get("exec_ms", 0),
            "post": (c.get("postcheck") or {}).get("ms", 0), "total": t["total"]})
    return out


def stacked_svg(title, note, bars):
    """Horizontal stacked bars: bars = [(label, {step: median ms}, n)]; seconds axis."""
    W, H, L, R, T, B = 820, 80 + 34 * len(bars) + 60, 300, 150, 50, 60
    pw = W - L - R
    top = 5 * math.ceil(max(sum(b[1][k] for k, _ in STEPS) for b in bars) / 5000)
    X = lambda ms: L + pw * ms / 1000 / top                            # noqa: E731
    colours = dict(zip([k for k, _ in STEPS], (MUTED, PALETTE[6], PALETTE[3], PALETTE[2], PALETTE[7], PALETTE[0])))
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
         f'font-family="Helvetica, Arial, sans-serif" font-size="12">',
         f'<rect width="{W}" height="{H}" fill="#fcfcfb"/>',
         f'<text x="20" y="18" font-size="15" fill="{INK}">{title}</text>',
         f'<text x="20" y="36" font-size="11" fill="{MUTED}">{note}</text>']
    yb = T + 34 * len(bars)
    for v in range(0, top + 1, 5 if top <= 40 else 10):
        s.append(f'<line x1="{X(v * 1000):.1f}" x2="{X(v * 1000):.1f}" y1="{T}" y2="{yb}" stroke="{GRID}"/>'
                 f'<text x="{X(v * 1000):.1f}" y="{yb + 16}" text-anchor="middle" fill="{MUTED}">{v} s</text>')
    for i, (label, med, n) in enumerate(bars):
        y, x = T + 34 * i + 6, 0
        s.append(f'<text x="{L - 8}" y="{y + 15}" text-anchor="end" fill="{INK}">{label} (n={n})</text>')
        for k, name in STEPS:
            w = X(x + med[k]) - X(x)
            s.append(f'<rect x="{X(x):.1f}" y="{y}" width="{max(w, 0):.1f}" height="22" fill="{colours[k]}">'
                     f'<title>{label}: {name} {med[k] / 1000:.2f} s (median)</title></rect>')
            x += med[k]
        s.append(f'<text x="{X(x) + 6:.1f}" y="{y + 15}" fill="{INK}" font-size="11">{x / 1000:.1f} s; '
                 f'switch {med["switch"]:.0f} ms</text>')
    lx = 20
    for k, name in STEPS:
        s.append(f'<rect x="{lx}" y="{H - 26}" width="12" height="12" fill="{colours[k]}"/>'
                 f'<text x="{lx + 16}" y="{H - 16}" fill="{INK}">{name}</text>')
        lx += 30 + 7 * len(name)
    return "\n".join(s + ["</svg>"]) + "\n"


def detection_and_switch(heldout, dev, logs_dir, out_dir):
    """Detection table (CSVs only); with logs_dir also the
    step-time stacked bars and switch-time table."""
    files, tables = {}, []
    det = detection(dev)
    rows = [["dev", "Faulty agent", CMP_LABELS[c], pct(*d["miss"], *wilson(*d["miss"])),
             pct(*d["false alarm"], *wilson(*d["false alarm"]))] for c, d in det.items()]
    tables.append(table("Probability of a missed unsafe action and of a false alarm",
                        "Miss: of the runs where executing without checks was unsafe (same proposal, paired), "
                        "how many this configuration executed. False alarm: of the correct proposals, how many "
                        "were blocked. Brackets = 95% Wilson interval.",
                        ["Data", "Agent", "Configuration", "P(miss)", "P(false alarm)"], rows, rank=45))
    if not logs_dir:
        return files, tables
    times = {**{("held-out",) + k: v for k, v in step_times(heldout, logs_dir).items()},
             **{("dev",) + k: v for k, v in step_times(dev, logs_dir).items()}}
    med = lambda rs: {k: statistics.median(r[k] for r in rs) for k, _ in STEPS + (("total", ""),)}  # noqa: E731
    pick = [("held-out", "llm-claude", c) for c in ("ungated", "gate-only", "full")] + \
           [("dev", "faulty", c) for c in ("ungated", "full/t1", "full/udp", "full")]
    pick = [p for p in pick if times.get(p)]
    files["fig_switch_time_breakdown.svg"] = stacked_svg(
        "Time from failure to verified path switch, per step (median)",
        "Recovered runs only; from each run's JSON log; held-out = Claude, dev = faulty agent",
        [(f"{d}, {AGENT_NAMES[a]}: {CMP_LABELS[c].replace(' [2]', '')}", med(times[(d, a, c)]), len(times[(d, a, c)]))
         for d, a, c in pick])
    rows = [[d, AGENT_NAMES[a], CMP_LABELS[c], len(times[(d, a, c)])]
            + [f"{m[k] / 1000:.2f}" if k != "switch" else f"{m[k]:.0f} ms" for k, _ in STEPS]
            + [f"{m['total'] / 1000:.1f}"]
            for d, a, c in pick for m in [med(times[(d, a, c)])]]
    tables.append(table("Time to switch paths, recovered runs (median, seconds)",
                        "From each run's JSON log. Path switch = installing the new routes (ip route); the "
                        "total is the median of whole runs, not the sum of the step medians.",
                        ["Data", "Agent", "Configuration", "Runs"] + [n for _, n in STEPS] + ["Total"],
                        rows, rank=75))
    return files, tables


# ------------------------------------------------------------------ result charts (PNG for the paper)
# User 2026-12-10: the charts above are "very difficult to understand"; wants
# plain bars and lines a third person reads at once. One message per chart,
# plain words, the count written on every bar, no whiskers (the tables keep the
# 95% intervals), white background, two fixed colours: grey = without VeriFix,
# blue = with VeriFix.
NO_V, YES_V = CMP_COLOUR["ungated"], CMP_COLOUR["full"]


def _chart_head(W, H, title, sub):
    return [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
            f'font-family="Helvetica, Arial, sans-serif" font-size="15">',
            f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
            f'<text x="{W / 2}" y="30" font-size="21" font-weight="bold" text-anchor="middle" fill="{INK}">{title}</text>',
            f'<text x="{W / 2}" y="54" font-size="14" text-anchor="middle" fill="{MUTED}">{sub}</text>']


def bar_chart(title, sub, ylabel, groups, ymax, step, unit="", width=760):
    """groups: [(group label, [(bar label, value, text on the bar, colour)])];
    step = round grid step (ticks like 18.75% confuse readers)."""
    W, H, L, R, T, B = width, 440, 80, 20, 80, 90
    pw, ph = W - L - R, H - T - B
    Y = lambda v: T + ph * (1 - v / ymax)                              # noqa: E731
    s = _chart_head(W, H, title, sub)
    for v in range(0, ymax + 1, step):
        s.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="#eeeeee"/>'
                 f'<text x="{L - 8}" y="{Y(v) + 5:.1f}" text-anchor="end" fill="{MUTED}">{v}{unit}</text>')
    s.append(f'<text transform="translate(18 {T + ph / 2}) rotate(-90)" text-anchor="middle" fill="{INK}">{ylabel}</text>')
    gw = pw / len(groups)
    for gi, (glabel, bars) in enumerate(groups):
        bw = min(110, (gw - 40) / len(bars))
        x0 = L + gi * gw + (gw - bw * len(bars) - 10 * (len(bars) - 1)) / 2
        for bi, (blabel, v, text, colour) in enumerate(bars):
            x = x0 + bi * (bw + 10)
            s.append(f'<rect x="{x:.1f}" y="{Y(v):.1f}" width="{bw:.1f}" height="{max(Y(0) - Y(v), 0):.1f}" fill="{colour}"/>'
                     f'<text x="{x + bw / 2:.1f}" y="{Y(v) - 8:.1f}" text-anchor="middle" font-size="17" '
                     f'font-weight="bold" fill="{INK}">{text}</text>'
                     f'<text x="{x + bw / 2:.1f}" y="{Y(0) + 20:.1f}" text-anchor="middle" font-size="13" fill="{INK}">{blabel}</text>')
        s.append(f'<text x="{L + gi * gw + gw / 2:.1f}" y="{Y(0) + 48:.1f}" text-anchor="middle" font-size="16" '
                 f'font-weight="bold" fill="{INK}">{glabel}</text>')
    s.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="{INK}"/>')
    return "\n".join(s + ["</svg>"]) + "\n"


def steps_chart(title, sub, rows):
    """Horizontal bars read top to bottom, one per safety step, so it does not look
    like the two-bar result chart. rows: [(label, value, colour)]."""
    W, H, L, R, T, RH = 760, 100 + 70 * len(rows) + 20, 270, 150, 90, 70
    top = max(max(v for _, v, _ in rows), 1)
    s = _chart_head(W, H, title, sub)
    for i, (label, v, colour) in enumerate(rows):
        y, w = T + i * RH, (W - L - R) * v / top
        s.append(f'<text x="{L - 14}" y="{y + 29}" text-anchor="end" font-size="16" fill="{INK}">{label}</text>'
                 f'<rect x="{L}" y="{y}" width="{max(w, 4):.1f}" height="46" fill="{colour}"/>'
                 f'<text x="{L + max(w, 4) + 12:.1f}" y="{y + 30}" font-size="19" font-weight="bold" '
                 f'fill="{INK}">{v} unsafe</text>')
    s.append(f'<line x1="{L}" x2="{L}" y1="{T - 8}" y2="{T + RH * len(rows) - 16}" stroke="{INK}"/>')
    return "\n".join(s + ["</svg>"]) + "\n"


def over_runs_chart(run_sets):
    """The all-runs result as an x-y line graph: unsafe actions adding up run by run,
    without vs with VeriFix. Same runs as all_runs_chart, in CSV order, one set
    after the other."""
    without, with_v = [], []
    for _, rows in run_sets:
        ok = [r for r in rows if not r["error"]]
        u = [r for r in ok if config_of(r) == "ungated"]
        f = [r for r in ok if config_of(r) == "full"]
        if u and f:
            without += [r["unsafe_executed"] == "1" for r in u]
            with_v += [r["unsafe_executed"] == "1" for r in f]
    if not with_v:
        return None
    n = max(len(without), len(with_v))
    top = 40 * math.ceil(max(sum(without), sum(with_v), 1) / 40)
    W, H, L, R, T, B = 760, 460, 80, 150, 80, 70
    pw, ph = W - L - R, H - T - B
    X = lambda i: L + pw * i / n                                       # noqa: E731
    Y = lambda v: T + ph * (1 - v / top)                               # noqa: E731
    s = _chart_head(W, H, "Unsafe actions add up without VeriFix", f"{len(with_v)} test runs, counted one after another")
    for k in range(5):
        v, i = top * k // 4, round(n * k / 4)
        s.append(f'<line x1="{L}" x2="{L + pw}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="#eeeeee"/>'
                 f'<text x="{L - 8}" y="{Y(v) + 5:.1f}" text-anchor="end" fill="{MUTED}">{v}</text>'
                 f'<text x="{X(i):.1f}" y="{Y(0) + 22:.1f}" text-anchor="middle" fill="{MUTED}">{i}</text>')
    s.append(f'<text transform="translate(22 {T + ph / 2}) rotate(-90)" text-anchor="middle" fill="{INK}">'
             f'total unsafe actions</text><text x="{L + pw / 2}" y="{H - 16}" text-anchor="middle" fill="{INK}">'
             f'number of test runs</text><line x1="{L}" x2="{L}" y1="{T}" y2="{Y(0):.1f}" stroke="{INK}"/>'
             f'<line x1="{L}" x2="{L + pw}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="{INK}"/>')
    for label, flags, colour in (("Without VeriFix", without, NO_V), ("With VeriFix", with_v, YES_V)):
        total, pts = 0, [f"{X(0):.1f},{Y(0):.1f}"]
        for i, bad in enumerate(flags, 1):
            total += bad
            pts.append(f"{X(i):.1f},{Y(total):.1f}")
        x, y = X(len(flags)), Y(total)
        s.append(f'<polyline fill="none" stroke="{colour}" stroke-width="4" points="{" ".join(pts)}"/>'
                 f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="{colour}"/>'
                 f'<text x="{x + 12:.1f}" y="{y - 6:.1f}" font-size="19" font-weight="bold" fill="{INK}">{total}</text>'
                 f'<text x="{x + 12:.1f}" y="{y + 12:.1f}" font-size="13" fill="{INK}">{label}</text>')
    return "\n".join(s + ["</svg>"]) + "\n"


def baselines_chart(run_sets):
    """VeriFix against the baselines over all runs: unsafe actions adding up. The
    ping-only gate was run on one set only, so that set is drawn first: up to
    where the ping line stops, all four lines cover the same test cases."""
    has = lambda rows, c: any(not r["error"] and config_of(r) == c for r in rows)       # noqa: E731
    sets = [rows for _, rows in run_sets if all(has(rows, c) for c in ("ungated", "gate-only", "full"))]
    sets.sort(key=lambda rows: not has(rows, "full/t1"))
    methods = (("ungated", "No check", NO_V), ("full/t1", "Ping test only", "#555555"),
               ("gate-only", "VeriFix tests only", CMP_COLOUR["gate-only"]), ("full", "Full VeriFix", YES_V))
    flags = {c: [r["unsafe_executed"] == "1" for rows in sets for r in rows
                 if not r["error"] and config_of(r) == c] for c, _, _ in methods}
    if not all(flags.values()):
        return None
    n = max(len(f) for f in flags.values())
    top = 40 * math.ceil(max(sum(f) for f in flags.values()) / 40 or 1)
    W, H, L, R, T, B = 760, 480, 80, 170, 90, 70
    pw, ph = W - L - R, H - T - B
    X = lambda i: L + pw * i / n                                       # noqa: E731
    Y = lambda v: T + ph * (1 - v / top)                               # noqa: E731
    s = _chart_head(W, H, "VeriFix against the baselines", f"Unsafe actions adding up over {n} test runs")
    for k in range(5):
        v, i = top * k // 4, round(n * k / 4)
        s.append(f'<line x1="{L}" x2="{L + pw}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="#eeeeee"/>'
                 f'<text x="{L - 8}" y="{Y(v) + 5:.1f}" text-anchor="end" fill="{MUTED}">{v}</text>'
                 f'<text x="{X(i):.1f}" y="{Y(0) + 22:.1f}" text-anchor="middle" fill="{MUTED}">{i}</text>')
    s.append(f'<text transform="translate(22 {T + ph / 2}) rotate(-90)" text-anchor="middle" fill="{INK}">'
             f'total unsafe actions</text><text x="{L + pw / 2}" y="{H - 16}" text-anchor="middle" fill="{INK}">'
             f'number of test runs</text><line x1="{L}" x2="{L}" y1="{T}" y2="{Y(0):.1f}" stroke="{INK}"/>'
             f'<line x1="{L}" x2="{L + pw}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="{INK}"/>')
    for c, label, colour in methods:
        total, pts = 0, [f"{X(0):.1f},{Y(0):.1f}"]
        for i, bad in enumerate(flags[c], 1):
            total += bad
            pts.append(f"{X(i):.1f},{Y(total):.1f}")
        x, y = X(len(flags[c])), Y(total)
        s.append(f'<polyline fill="none" stroke="{colour}" stroke-width="3.5" points="{" ".join(pts)}"/>'
                 f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="{colour}"/>')
        tx, ty = x + 12, y
        if len(flags[c]) < n:                      # a short line: label it in the empty top left
            tx, ty = L + 30, Y(top * 0.7)
            s.append(f'<path d="M{x:.1f} {y - 7:.1f}L{tx + 40:.1f} {ty + 40:.1f}" stroke="{colour}" '
                     f'stroke-dasharray="4 3" fill="none"/>')
        s.append(f'<text x="{tx:.1f}" y="{ty - 4:.1f}" font-size="18" font-weight="bold" fill="{INK}">'
                 f'{total} unsafe</text><text x="{tx:.1f}" y="{ty + 13:.1f}" font-size="13" fill="{INK}">{label}</text>')
        if len(flags[c]) < n:
            s.append(f'<text x="{tx:.1f}" y="{ty + 29:.1f}" font-size="12" fill="{MUTED}">'
                     f'run on the first {len(flags[c])} only</text>')
    return "\n".join(s + ["</svg>"]) + "\n"


def all_runs_chart(run_sets):
    """Two bars, without vs with VeriFix, added up over every run set and agent
    (user 2026-12-11: keep only these two). run_sets: [(label, rows)]; a set counts
    only if it has both configurations, so the two bars cover the same sets."""
    tot = [0, 0, 0, 0]                                     # unsafe, runs without; unsafe, runs with
    agents, models = defaultdict(int), set()               # who proposed the actions in the VeriFix runs
    for _, rows in run_sets:
        ok = [r for r in rows if not r["error"]]
        u = [r for r in ok if config_of(r) == "ungated"]
        f = [r for r in ok if config_of(r) == "full"]
        if u and f:
            for r in f:
                agents[r["agent"]] += 1
                if r["agent"] == "llm-claude" and r.get("model"):
                    models.add(r["model"])
            tot = [tot[0] + sum(r["unsafe_executed"] == "1" for r in u), tot[1] + len(u),
                   tot[2] + sum(r["unsafe_executed"] == "1" for r in f), tot[3] + len(f)]
    k0, n0, k1, n1 = tot
    if not n1:
        return None
    hi = wilson(k1, n1)[2]
    title = (f"With VeriFix, no unsafe action in {n1} runs" if k1 == 0
             else f"VeriFix cut unsafe actions from {k0} to {k1}")
    top = 20 * math.ceil(max(k0, k1) / 20 + 0.3)
    # Name the LLM, and say that not every run used it.
    claude = ", ".join(" ".join(m.split("-")[:2]).title() + " " + ".".join(m.split("-")[2:])
                       for m in sorted(models)) or "Claude"
    names = {"llm-claude": f"{claude} agent", "faulty": "faulty test agent", "stub": "rule-based agent"}
    who = ", ".join(f"{names.get(a, a)} ({n})" for a, n in sorted(agents.items(), key=lambda kv: -kv[1]))
    return bar_chart(title, f"With VeriFix the true rate is at most {100 * hi:.1f}% (95% upper bound)",
                     "unsafe actions executed",
                     [(who, [("Without VeriFix", k0, f"{k0} of {n0}", NO_V),
                                                  ("With VeriFix", k1, f"{k1} of {n1}", YES_V)])],
                     top, top // 4)


def result_charts(heldout, dev, logs_dir):
    """One-message charts from the same rows as Tables III, V and IX."""
    files = {}
    count = lambda rs, a, c, col: (sum(r[col] == "1" for r in good(rs, a, c)), len(good(rs, a, c)))  # noqa: E731
    steps, runs = [], 0
    # No UDP row: that gate is VeriFix's own tests with UDP instead of ping, not
    # another method (user 2026-12-11). It stays in Table III.
    for config, label in (("ungated", "No check"), ("full/t1", "Ping test only"),
                          ("gate-only", "All VeriFix tests"), ("full", "VeriFix tests + re-check")):
        k, n = count(dev, "faulty", config, "unsafe_executed")
        if n:
            steps.append((label, k, CMP_COLOUR[config]))
            runs = n
    if steps:
        files["fig_unsafe_actions_by_safety_layer.svg"] = steps_chart(
            "Every safety step is needed",
            f"Unsafe actions still executed after each step, out of {runs} test runs", steps)
    groups = []
    for a in ("llm-claude", "faulty"):
        (k0, n0), (k1, n1) = count(heldout, a, "ungated", "false_block"), count(heldout, a, "full", "false_block")
        if n0 and n1:
            groups.append(("Claude agent" if a == "llm-claude" else "Faulty test agent",
                           [("Without VeriFix", 100 * k0 / n0, f"{100 * k0 / n0:.0f}%", NO_V),
                            ("With VeriFix", 100 * k1 / n1, f"{100 * k1 / n1:.0f}%", YES_V)]))
    if groups:
        files["fig4_correct_fixes_blocked.svg"] = bar_chart(
            "The price of safety: some correct fixes are held back",
            "Correct fixes that VeriFix blocked (sent to a human instead), held-out test runs",
            "correct fixes blocked", groups, 20, 5, unit="%")
    if logs_dir:
        times = step_times(heldout, logs_dir)
        groups = []
        for a in ("llm-claude", "faulty"):
            t0, t1 = times.get((a, "ungated")), times.get((a, "full"))
            if t0 and t1:
                m0, m1 = (statistics.median(r["total"] for r in t) / 1000 for t in (t0, t1))
                groups.append(("Claude agent" if a == "llm-claude" else "Faulty test agent",
                               [("Without VeriFix", m0, f"{m0:.0f} s", NO_V), ("With VeriFix", m1, f"{m1:.0f} s", YES_V)]))
        if groups:
            sw = statistics.median(r["switch"] for t in times.values() for r in t)
            files["fig5_recovery_time.svg"] = bar_chart(
                "The price of safety: recovery takes longer",
                f"Typical time from fault to working path; the path switch itself takes only {sw:.0f} ms",
                "seconds to recover", groups, 50, 10, unit=" s")
    return files


PNG_SCALE = 4          # 760 px wide x 4 = 3040 px: over 800 dpi at IEEE column width (3.5 in)
BROWSERS = (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser")


def export_png(svg_path, browser):
    """SVG -> PNG next to it, with a headless Chrome/Edge (stdlib has no rasteriser).
    The paper is written in Word with the IEEE template, where PNG is the easy format."""
    import subprocess
    W, H = re.search(r'viewBox="0 0 (\d+) (\d+)"', svg_path.read_text(encoding="utf-8")).groups()
    png = svg_path.with_suffix(".png")
    subprocess.run([browser, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                    f"--force-device-scale-factor={PNG_SCALE}", f"--window-size={W},{H}",
                    f"--screenshot={png}", svg_path.resolve().as_uri()],
                   check=True, capture_output=True, timeout=120)
    return png


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(ROOT / "docs" / "figures"))
    ap.add_argument("--heldout", help="held-out CSV (runs/heldout.csv): also write the "
                                      "baseline comparison; needs --baselines")
    ap.add_argument("--baselines", help="dev baselines CSV (runs/baselines_v3.csv)")
    ap.add_argument("--dev-llm", help="dev Claude batch CSV (runs/batch_v3.csv): also write the "
                                      "paper tables and figures; needs --heldout")
    ap.add_argument("--logs", help="folder of the runs' JSON logs (runs/): also write the "
                                   "path-switch time figures and table; needs --heldout")
    ap.add_argument("--earlier", help="older full batch CSV (runs/batch_v2.csv): added as its own bars "
                                      "to the all-runs chart, labelled as an older version")
    ap.add_argument("--png", action="store_true", help="also save the result charts, as PNG only "
                    "(needs Chrome or Edge; path in VERIFIX_BROWSER or a standard install)")
    args = ap.parse_args(argv)
    if args.dev_llm and not args.heldout:
        ap.error("--dev-llm needs --heldout and --baselines")
    if bool(args.heldout) != bool(args.baselines):
        ap.error("--heldout and --baselines go together")
    if not args.heldout:
        ap.error("nothing to do: give --heldout and --baselines (and --dev-llm) for the paper outputs")
    paths = []
    if args.heldout:
        held, dev = load([args.heldout]), load([args.baselines])
        tables = comparison(held, dev)
        Path(args.out).mkdir(parents=True, exist_ok=True)
        if args.dev_llm:
            tables += paper(held, load([args.dev_llm]), dev)
        files, more = detection_and_switch(held, dev, args.logs, Path(args.out))
        charts = result_charts(held, dev, args.logs)
        sets = [("Held-out test", held)] + ([("Dev test: Claude", load([args.dev_llm]))] if args.dev_llm else []) \
            + [("Dev test: faulty agent", dev)] \
            + ([("Earlier batch (older version)", load([args.earlier]))] if args.earlier else [])
        svg = all_runs_chart(sets)
        if svg:
            charts["fig_unsafe_actions_all_runs.svg"] = svg
        line = over_runs_chart(sets)
        if line:
            charts["fig_unsafe_actions_over_runs.svg"] = line
        # Fig. 3 leaves out the earlier batch: it used an older prompt, so mixing it
        # in would compare versions as well as methods (user 2026-12-19).
        versus = baselines_chart([s for s in sets if not s[0].startswith("Earlier batch")])
        if versus:
            charts["fig3_baselines_vs_verifix.svg"] = versus
        Path(args.out).mkdir(parents=True, exist_ok=True)
        for fname, text in files.items():
            (Path(args.out) / fname).write_text(text, encoding="utf-8")
            paths.append(Path(args.out) / fname)
        if args.png:
            import os
            browser = os.environ.get("VERIFIX_BROWSER") or next((b for b in BROWSERS if Path(b).exists()), None)
            if not browser:
                ap.error("--png needs Chrome or Edge: set VERIFIX_BROWSER to its path")
            # The result charts are saved as PNG only (user 2026-12-11: two formats
            # of one chart confuse). The SVG is just the drawing the browser reads.
            for fname, text in charts.items():
                svg_path = Path(args.out) / fname
                svg_path.write_text(text, encoding="utf-8")
                paths.append(export_png(svg_path, browser))
                svg_path.unlink()
        tables += more
        # All tables in paper order, then the three paper tables in IEEE style.
        Path(args.out).mkdir(parents=True, exist_ok=True)
        path = Path(args.out) / "paper_tables.html"
        ordered = sorted(tables, key=lambda t: t["rank"])
        path.write_text(tables_html(ordered), encoding="utf-8")
        paths.append(path)
        for number, (start, fname, caption, width) in enumerate(PAPER_TABLES):
            one = next((t for t in ordered if t["title"].startswith(start)), None)
            if one:
                path = Path(args.out) / fname
                path.write_text(ieee_html(number, caption, width, one), encoding="utf-8")
                paths.append(path)
    for p in paths:
        print(f"[FIGURES] wrote {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
