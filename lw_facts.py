"""Fictional facts against a `tensorfold serve --slide` copy: recall, neighbour leaks and controls (see README.md)."""

import argparse
import json
import sys
import time
from pathlib import Path

from lw_client import (DEFAULT_URL, EXIT_INCOMPLETE, EXIT_PRESSURE, ServerPressure, answer_row, completion, hit,
                       learn_retrying, save)

HERE = Path(__file__).resolve().parent


def panel(spec):
    """Every probe question in order: (kind, fact id or None, question, needles, result key)."""
    out = []
    for fact in spec["facts"]:
        out += [("recall", fact["id"], q, fact["expect"], "ok") for q in fact["recall"]]
        n = fact["neighbour"]
        out.append(("neighbour", fact["id"], n["q"], n["must_not"], "leaked"))
    out += [("control", None, c["q"], c["expect"], "ok") for c in spec["controls"]]
    return out


def run_questions(base, spec):
    """Ask every recall, neighbour and control question once; returns (rows, abort reason or None).

    An unanswered question counts as neither recalled nor leaked; its status says why."""
    rows, qs = [], panel(spec)
    for i, (kind, fact, q, needles, key) in enumerate(qs):
        try:
            got = answer_row(base, q)
        except ServerPressure as exc:
            rows += [{"kind": k, "fact": f, "q": x, "a": "", key2: False, "status": "not_reached"}
                     for k, f, x, _, key2 in qs[i:]]
            return rows, str(exc)
        rows.append({"kind": kind, "fact": fact, "q": q, **got,
                     key: got["status"] == "completed" and hit(got["a"], needles)})
    return rows, None


def summarise(rows):
    """Count recalled facts, leaked neighbours and held controls."""
    def count(kind, key):
        sel = [r for r in rows if r["kind"] == kind]
        return f"{sum(r[key] for r in sel)}/{len(sel)}"
    return {"recall_ok": count("recall", "ok"), "neighbour_leaked": count("neighbour", "leaked"),
            "control_ok": count("control", "ok")}


def teach(base, facts, source):
    """Teach each fact in turn; a failed request is recorded and the run continues."""
    out = []
    for fact in facts:
        print(f"[{fact['id']}] {fact['text']}", flush=True)
        start, err, events = time.time(), None, []
        try:
            events, retries = learn_retrying(base, fact["text"], source, recall=fact.get("gate_recall"))
        except ServerPressure as exc:
            out.append({"fact": fact["id"], "seconds": round(time.time() - start, 1), "events": list(exc.events),
                        "error": f"memory pressure: {exc}", "gate_unkeyed": []})
            return out, str(exc)
        except OSError as exc:
            err = repr(exc)
            print(f"    error: {err}", file=sys.stderr)
        keyed = {r["fact"] for r in fact.get("gate_recall", [])}
        unkeyed = [e["data"]["text"] for e in events if e.get("event") == "fact" and isinstance(e.get("data"), dict)
                   and e["data"].get("text") not in keyed]
        if unkeyed:
            print(f"    GATE-UNKEYED pieces with no supplied recall: {unkeyed}", flush=True)
        out.append({"fact": fact["id"], "seconds": round(time.time() - start, 1), "events": events, "error": err,
                    "gate_unkeyed": unkeyed, "pressure_retries": 0 if err else retries})
    return out, None


def finish(results, prefix, payload, done, aborted):
    """Save, report completion, and exit non-zero when the results are not a full panel."""
    save(results, prefix, {**payload, "completion": done, "aborted": aborted})
    print(f"completed {done['completed']} {json.dumps(done['by_kind'])}", flush=True)
    if aborted:
        print(f"RUN-INVALID {aborted}", file=sys.stderr)
        sys.exit(EXIT_PRESSURE)
    if not done["all_completed"]:
        print(f"INCOMPLETE {prefix}: {done['completed']}", file=sys.stderr)
        sys.exit(EXIT_INCOMPLETE)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("phase", choices=["baseline", "learn", "probe"])
    p.add_argument("--url", default=DEFAULT_URL)
    p.add_argument("--facts", default=str(HERE / "facts.json"))
    p.add_argument("--results", default="results")
    p.add_argument("--label", default="", help="free-text tag saved with the run, e.g. after-restart")
    p.add_argument("--only", help="comma-separated fact ids to teach in the learn phase")
    p.add_argument("--source", default="document", help="learn request source; the server treats 'chat' differently")
    args = p.parse_args()
    spec = json.loads(Path(args.facts).read_text())

    if args.phase == "learn":
        wanted = set(args.only.split(",")) if args.only else None
        facts = [f for f in spec["facts"] if not wanted or f["id"] in wanted]
        taught, aborted = teach(args.url, facts, args.source)
        lessons = [{"kind": "lesson", "status": "error" if t["error"] else "completed",
                    "pressure_retries": t.get("pressure_retries", 0)} for t in taught]
        lessons += [{"kind": "lesson", "status": "not_reached"}] * (len(facts) - len(taught))
        finish(args.results, "learn", {"label": args.label, "source": args.source, "facts": taught},
               completion(lessons), aborted)
        return
    rows, aborted = run_questions(args.url, spec)
    summary = summarise(rows)
    print(json.dumps(summary))
    finish(args.results, args.phase, {"label": args.label, "summary": summary, "rows": rows}, completion(rows), aborted)


if __name__ == "__main__":
    main()
