"""Offline replay. Run python eval_runs/replay_checks.py from any directory.

Only four Markdown reports survived. replay_excerpts.json holds approved writer
snapshots keyed by SHA-256 of the URL, so different reference numbering across
runs cannot silently select the wrong source. No imports of the application,
database, dotenv, external SDKs or provider clients are required.
"""
import json
import re
import sys
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from backend.tasks.quantity_checks import quantity_flags

# Manual audit units: one line and one issue category. Repeated claims count
# once per line. Controls are line-level examples of supported quantities.
# Precision is only defined on adjudicated units. Print new flags for review.
ERRORS = {
    "iter_3": {
        (4, "value"): "mixed separators in Cabinet outlay",
        (9, "scale"): "billion parameter multiplier lost",
        (11, "value"): "mixed separators in approved outlay",
        (19, "value"): "mixed separators in table outlay",
        (20, "status"): "forecast presented as measured production",
        (33, "status"): "forecast presented as observed production",
    },
    "iter_4": {
        (19, "status"): "projected chip volume recorded as production",
        (32, "scope"): "forecast for chips extended to solid-state drives",
    },
    "iter_5": {
        (6, "status"): "listed capacity treated as deployed capacity",
        (28, "attribution"): "unconfirmed capacity report attributed to parliament",
        (30, "scope"): "approval count interpreted as an increased sanction threshold",
    },
    "holdout": {
        (17, "endpoint"): "table contrasts different retinopathy endpoints in rows 16 and 17",
        (19, "scope"): "potential malaria use setting described as study setting",
        (20, "scope"): "healthcare AI projection widened to the health technology sector",
        (24, "status"): "market forecast interpreted as realized capital inflow",
    },
}
CONTROLS = {
    "iter_3": {17, 18, 24, 31},
    "iter_4": {16, 17, 18, 23},
    "iter_5": {8, 10, 18, 19},
    "holdout": {16, 18, 31},
}


def load_report(name):
    snapshots = json.loads((HERE / "replay_excerpts.json").read_text("utf8"))
    pool = {"iter_3": "pool1", "iter_4": "pool1", "iter_5": "pool5", "holdout": "health"}[name]
    snapshots = snapshots[pool]
    body, refs = (HERE / f"{name}.md").read_text("utf8").split("## References")
    rows = re.findall(r"(?m)^(\d+)\. .*\]\((.*)\)", refs)
    evidence = {int(n): {"excerpt": snapshots[sha256(url.encode()).hexdigest()]} for n, url in rows}
    if not evidence or len(evidence) != refs.count("]("):
        raise ValueError(f"{name}: reference mapping incomplete")
    return body, evidence


def replay(name, *, style_lines=None, format_lines=None):
    body, evidence = load_report(name)
    found = {}
    for flag in quantity_flags(body, evidence):
        line = body[:body.index(flag["sentence"])].count("\n") + 1
        found.setdefault((line, flag["check_type"]), []).append(flag)
    # Style violations are separate from the original factual audit units.
    for line, kind in list(found):
        if kind == "written_statistic":
            if style_lines is not None:
                style_lines.add(line)
            del found[line, kind]
        elif kind == "percentage_format":
            if format_lines is not None:
                format_lines.add(line)
            del found[line, kind]
    errors = ERRORS[name]
    hits = errors.keys() & found.keys()
    missed = errors.keys() - hits
    wrong = {key for key in found if key[0] in CONTROLS[name]}
    # The 2026 volume in this sentence is explicitly qualified as a target,
    # despite the separate malformed outlay elsewhere on the same line.
    if name == "iter_3" and (11, "status") in found:
        wrong.add((11, "status"))
    other = found.keys() - hits - wrong
    return hits, missed, wrong, other, found


def ratio(n, d):
    return f"{n / d:.1%}" if d else "n/a"


def main():
    print("Report       TP   FN   FP   Precision   Recall   Unlabelled")
    print("-----------------------------------------------------------")
    details = []
    for name, errors in ERRORS.items():
        style_lines, format_lines = set(), set()
        hits, missed, wrong, other, found = replay(name, style_lines=style_lines, format_lines=format_lines)
        if format_lines:
            details.append(f"{name} numeric percentage formatting (separate from factual scoring): "
                           + ", ".join(f"L{line}" for line in sorted(format_lines)))
        if style_lines:
            details.append(f"{name} statistics written in words (separate from factual scoring): "
                           + ", ".join(f"L{line}" for line in sorted(style_lines)))
        tp, fn, fp = len(hits), len(missed), len(wrong)
        print(f"{name:12} {tp:2}   {fn:2}   {fp:2}   {ratio(tp, tp+fp):>9}   {ratio(tp, tp+fn):>6}   {len(other):2}")
        for key in sorted(missed):
            details.append(f"{name} L{key[0]} missed: {errors[key]}")
        for key in sorted(wrong | other):
            label = "false positive" if key in wrong else "unlabelled"
            for f in found[key]:
                details.append(f"{name} L{key[0]} {label}: {f['issue']}\n"
                               f"  {f['sentence']}\n  [{f['cited_source']}] {f['evidence_excerpt']}")
    print("\n".join(details))
    print("Each audit unit is a line and issue type. Multiple warnings about one outcome count once.")
    print("A correct target on iteration 3 L11 was initially flagged because the same sentence described an opened factory.")
    print("Precision uses labelled flags only. Recall includes known semantic misses.")
    print("No predictions means undefined precision. This is a development set, not a blind estimate.")
    print("Iterations 1 and 2 produced no Markdown. The fourth saved report is the healthcare holdout.")


if __name__ == "__main__":
    main()
