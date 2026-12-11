import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config  # noqa: E402
from db import mysql_conn, table_stats  # noqa: E402
from experiments.experiments import EXPERIMENTS, reset_baseline, run  # noqa: E402


def explain_rows_md(rows):
    lines = ["| table | type | key | rows | filtered | Extra |", "|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r.get('table')} | {r.get('type')} | {r.get('key')} | {r.get('rows')} | "
                     f"{r.get('filtered')} | {r.get('Extra') or ''} |")
    return "\n".join(lines)


def main():
    conn = mysql_conn()
    reset_baseline(conn)
    sizes = {r["table"]: r["rows"] for r in table_stats(conn)}
    md = [f"# MovieDB physical-design & query-processing experiments",
          f"Run {datetime.now():%Y-%m-%d %H:%M}. Timings are the median of 5 runs after a warm-up (buffer pool warm). "
          f"Rows: " + ", ".join(f"{k} {v:,}" for k, v in sizes.items()), ""]
    md.append("| Exp | What changed | Before (ms) | After (ms) | Speed-up |\n|---|---|---|---|---|")
    results = []
    for e in EXPERIMENTS:
        r = run(conn, e["id"])
        results.append(r)
        if r["kind"] == "index":
            md.append(f"| {e['id']} | `{e['create']}` | {r['before']['median_ms']} | {r['after']['median_ms']} | {r['speedup']}× |")
    for e, r in zip(EXPERIMENTS, results):
        md += ["", f"## {e['id']}. {e['title']}", f"*Concepts:* {e['concepts']}", "", e["expect"], ""]
        if r["kind"] == "index":
            for label in ("before", "after"):
                m = r[label]
                md += [f"### {label.title()} — {m['median_ms']} ms", "```sql", m["sql"].strip(), "```",
                       explain_rows_md(m["explain"]), "", "```", m["tree"].strip(), "```"]
        else:
            for v in r["variants"]:
                md += [f"### {v['label']} — {v['median_ms']} ms", "```sql", v["sql"].strip(), "```",
                       "```", v["tree"].strip(), "```"]
    if "--reset" in sys.argv:
        reset_baseline(conn)
        md.append("\n_Baseline design restored after the run._")
    else:
        md.append("\n_Tuned indexes left in place after the run (D1–D4)._")
    out = config.RESULTS_DIR / "experiments.md"
    out.write_text("\n".join(md))
    (config.RESULTS_DIR / "experiments.json").write_text(json.dumps(results, indent=2, default=str))
    print("\n".join(md[:10 + len(EXPERIMENTS)]))
    print(f"\nFull report: {out}")


if __name__ == "__main__":
    main()
