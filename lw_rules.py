"""General knowledge kept, and fictional rules used in problems from memory and in context (see README.md)."""

import argparse
import json
import sys
from pathlib import Path

from lw_client import (DEFAULT_URL, EXIT_INCOMPLETE, EXIT_PRESSURE, ServerPressure, answer_row, completion, hit,
                       learn_retrying, save)

HERE = Path(__file__).resolve().parent
KINDS = ("general", "rule_recall", "from_memory", "in_context")


def probe(base, spec):
    """Ask the general battery, each rule's recall question, and each problem with and without its rule."""
    qs = [("general", None, item["q"], item["expect"]) for item in spec["general"]]
    for rule in spec["rules"]:
        qs.append(("rule_recall", rule["id"], rule["recall"]["q"], rule["recall"]["expect"]))
        for prob in rule["problems"]:
            qs.append(("from_memory", rule["id"], prob["q"], prob["expect"]))
            qs.append(("in_context", rule["id"], f"{rule['text']} {prob['q']}", prob["expect"]))
    rows = []
    for i, (kind, rule_id, q, needles) in enumerate(qs):
        try:
            got = answer_row(base, q)
        except ServerPressure as exc:
            rows += [{"kind": k, "rule": r, "q": x, "a": "", "ok": False, "status": "not_reached"}
                     for k, r, x, _ in qs[i:]]
            return rows, str(exc)
        rows.append({"kind": kind, "rule": rule_id, "q": q, **got,
                     "ok": got["status"] == "completed" and hit(got["a"], needles)})
    return rows, None


def summarise(rows):
    """Count correct answers per kind."""
    out = {}
    for kind in KINDS:
        sel = [r for r in rows if r["kind"] == kind]
        out[kind] = f"{sum(r['ok'] for r in sel)}/{len(sel)}"
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("phase", choices=["probe", "learn"])
    p.add_argument("--url", default=DEFAULT_URL)
    p.add_argument("--rules", default=str(HERE / "rules.json"))
    p.add_argument("--results", default="results")
    p.add_argument("--label", default="")
    p.add_argument("--source", default="document", help="learn request source; the server treats 'chat' differently")
    args = p.parse_args()
    spec = json.loads(Path(args.rules).read_text())

    if args.phase == "learn":
        out = []
        for rule in spec["rules"]:
            print(f"[{rule['id']}] {rule['text']}", flush=True)
            try:
                events, _ = learn_retrying(args.url, rule["text"], args.source)
                out.append({"rule": rule["id"], "events": events, "error": None})
            except OSError as exc:
                print(f"    error: {exc!r}", file=sys.stderr)
                out.append({"rule": rule["id"], "events": [], "error": repr(exc)})
        save(args.results, "rules-learn", {"label": args.label, "source": args.source, "rules": out})
        return
    rows, aborted = probe(args.url, spec)
    summary, done = summarise(rows), completion(rows)
    print(json.dumps(summary), flush=True)
    save(args.results, "rules-probe", {"label": args.label, "summary": summary, "rows": rows, "completion": done,
                                       "aborted": aborted})
    print(f"completed {done['completed']} {json.dumps(done['by_kind'])}", flush=True)
    if aborted:
        print(f"RUN-INVALID {aborted}", file=sys.stderr)
        sys.exit(EXIT_PRESSURE)
    if not done["all_completed"]:
        print(f"INCOMPLETE rules-probe: {done['completed']}", file=sys.stderr)
        sys.exit(EXIT_INCOMPLETE)


if __name__ == "__main__":
    main()
