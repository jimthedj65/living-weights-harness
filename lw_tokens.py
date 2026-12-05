"""Token-for-token comparison of two servers' greedy replies over the fact and rules panels (see README.md)."""

import argparse
import json
import sys
from pathlib import Path

from lw_client import (CHAT_TIMEOUT_S, DEFAULT_URL, EXIT_INCOMPLETE, EXIT_PRESSURE, MAX_TOKENS, ServerPressure,
                       chat, completion, post_json, save, with_pressure_retry)

HERE = Path(__file__).resolve().parent


def questions(facts, rules):
    """Every question both panels ask, tagged with its panel kind, in a fixed order."""
    out = []
    for fact in facts["facts"]:
        out += [("recall", q) for q in fact["recall"]]
        out.append(("neighbour", fact["neighbour"]["q"]))
    out += [("control", c["q"]) for c in facts["controls"]]
    out += [("general", g["q"]) for g in rules["general"]]
    for rule in rules["rules"]:
        out.append(("rule_recall", rule["recall"]["q"]))
        for prob in rule["problems"]:
            out.append(("from_memory", prob["q"]))
            out.append(("in_context", f"{rule['text']} {prob['q']}"))
    return out


def reply(base, question):
    """Greedy reply text, its server-reported token count, finish reason and memory-pressure retries."""
    body = {"temperature": 0, "max_tokens": MAX_TOKENS, "messages": [{"role": "user", "content": question}]}
    data, retries = chat(base, body)
    choice = data["choices"][0]
    return choice["message"]["content"] or "", data["usage"]["completion_tokens"], choice["finish_reason"], retries


def tokenize(base, text):
    """Token ids for text from the server's own tokenizer."""
    body = {"prompt": text, "add_special_tokens": False}
    data, _ = with_pressure_retry(lambda: post_json(f"{base}/tokenize", body, CHAT_TIMEOUT_S), "tokenize")
    return data["tokens"]


def capture(base, tok_base, qs):
    """Ask every question and keep the reply with its token ids; returns (rows, abort reason or None).

    A failed question is kept with status "error" and the capture goes on; memory pressure that does not ease
    stops it, and the questions not reached are kept with status "not_reached"."""
    rows = []
    for i, (kind, q) in enumerate(qs):
        try:
            text, n, finish, retries = reply(base, q)
            rows.append({"kind": kind, "q": q, "a": text, "completion_tokens": n, "finish": finish,
                         "ids": tokenize(tok_base, text), "status": "completed", "pressure_retries": retries})
        except ServerPressure as exc:
            rows += [{"kind": k, "q": x, "a": "", "ids": [], "status": "not_reached"} for k, x in qs[i:]]
            return rows, str(exc)
        except (OSError, ValueError, KeyError, IndexError) as exc:
            print(f"    error: {q[:60]!r}: {exc!r}", file=sys.stderr, flush=True)
            rows.append({"kind": kind, "q": q, "a": "", "ids": [], "status": "error", "error": repr(exc)})
    return rows, None


def first_divergence(a, b):
    """Index of the first differing token, or None when the sequences are equal."""
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            return i
    return None if len(a) == len(b) else min(len(a), len(b))


def compare(ref_rows, test_rows):
    """Per-question match and first-divergence token, plus per-kind totals."""
    detail, kinds = [], {}
    for r, t in zip(ref_rows, test_rows, strict=True):
        if r["q"] != t["q"]:
            raise ValueError(f"question order differs: {r['q']!r} vs {t['q']!r}")
        k = kinds.setdefault(r["kind"], {"same": 0, "compared": 0, "total": 0, "first_diff_tokens": []})
        k["total"] += 1
        both = all(x.get("status", "completed") == "completed" for x in (r, t))  # older captures carry no status
        div = first_divergence(r["ids"], t["ids"]) if both else None
        detail.append({"kind": r["kind"], "q": r["q"], "compared": both, "same": both and div is None,
                       "first_diff_token": div, "ref_tokens": len(r["ids"]), "test_tokens": len(t["ids"]),
                       "ref": r["a"], "test": t["a"]})
        if not both:
            continue
        k["compared"] += 1
        k["same"] += div is None
        if div is not None:
            k["first_diff_tokens"].append(div)
    return {"kinds": kinds, "detail": detail, "ref_completion": completion(ref_rows),
            "test_completion": completion(test_rows)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("phase", choices=["capture", "compare"])
    p.add_argument("--url", default=DEFAULT_URL, help="server to capture")
    p.add_argument("--tokenize-url", help="server whose tokenizer reads the replies (default: --url)")
    p.add_argument("--facts", default=str(HERE / "facts.json"))
    p.add_argument("--rules", default=str(HERE / "rules.json"))
    p.add_argument("--results", default="results")
    p.add_argument("--label", default="")
    p.add_argument("--ref", help="compare: reference capture JSON (the untaught server)")
    p.add_argument("--test", help="compare: capture JSON to check against it")
    args = p.parse_args()
    if args.phase == "capture":
        qs = questions(json.loads(Path(args.facts).read_text()), json.loads(Path(args.rules).read_text()))
        rows, aborted = capture(args.url, args.tokenize_url or args.url, qs)
        done = completion(rows)
        save(args.results, "tokens", {"url": args.url, "label": args.label, "completion": done,
                                      "aborted": aborted, "rows": rows})
        print(f"completed {done['completed']} {json.dumps(done['by_kind'])}", flush=True)
        if aborted:
            print(f"RUN-INVALID {aborted}", file=sys.stderr)
            sys.exit(EXIT_PRESSURE)
        if not done["all_completed"]:
            print(f"INCOMPLETE capture {args.label}: {done['completed']}", file=sys.stderr)
            sys.exit(EXIT_INCOMPLETE)
        return
    ref, test = (json.loads(Path(f).read_text()) for f in (args.ref, args.test))
    out = compare(ref["rows"], test["rows"])
    print(f"completed: ref {out['ref_completion']['completed']}, test {out['test_completion']['completed']}")
    for kind, k in out["kinds"].items():
        print(f"{kind:12} {k['same']}/{k['compared']} token-identical ({k['compared']}/{k['total']} compared); "
              f"first differing token: {sorted(k['first_diff_tokens'])}")
    save(args.results, "compare", {"ref": args.ref, "test": args.test, "label": args.label, **out})


if __name__ == "__main__":
    main()
