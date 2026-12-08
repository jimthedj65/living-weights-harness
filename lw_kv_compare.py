"""KV-cached in-context comparison baseline for the 155-question facts and rules panels.

Runs the exact same facts.json and rules.json panels against any OpenAI-compatible server
(such as llama-server with RAM/NVMe/Optane KV caching, or an untaught TensorFold server)
in three phases:
  - baseline:  cold questions with a plain system prompt
  - kv-facts:  all 20 fictional facts placed in a shared system prompt (Test A equivalent)
  - kv-rules:  all 4 fictional rules placed in a shared system prompt (Test B equivalent)

Records greedy answers, hit scores, prompt cache hits (cache_n / cached_tokens), prompt ms
and decode tokens/sec so in-context KV-cache memory can be compared directly with weight editing.
"""

import argparse
import json
import time
import urllib.request
from pathlib import Path

from lw_client import DEFAULT_URL, headers, hit

HERE = Path(__file__).resolve().parent


def ask(base, model, question, system, max_tokens, timeout):
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": question}]
    body = {"temperature": 0, "max_tokens": max_tokens, "messages": msgs}
    if model:
        body["model"] = model
    req = urllib.request.Request(f"{base.rstrip('/')}/v1/chat/completions", data=json.dumps(body).encode(), headers=headers())
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.load(resp)
    wall_ms = round((time.monotonic() - t0) * 1000, 1)
    choice = data["choices"][0]
    msg = choice["message"]
    timings = data.get("timings") or {}
    usage = data.get("usage") or {}
    return {
        "a": (msg.get("content") or "").strip(),
        "reasoning_len": len((msg.get("reasoning_content") or "").strip()),
        "finish_reason": choice.get("finish_reason"),
        "wall_ms": wall_ms,
        "cache_n": timings.get("cache_n", (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0)),
        "prompt_n": timings.get("prompt_n", usage.get("prompt_tokens", 0)),
        "prompt_ms": round(timings.get("prompt_ms", 0.0), 2),
        "predicted_n": timings.get("predicted_n", usage.get("completion_tokens", 0)),
        "predicted_tps": round(timings.get("predicted_per_second", 0.0), 2),
    }


def facts_panel(spec):
    out = []
    for fact in spec["facts"]:
        out += [("recall", fact["id"], q, fact["expect"], "ok") for q in fact["recall"]]
        n = fact["neighbour"]
        out.append(("neighbour", fact["id"], n["q"], n["must_not"], "leaked"))
    out += [("control", None, c["q"], c["expect"], "ok") for c in spec["controls"]]
    return out


def rules_panel(spec):
    out = [("general", None, g["q"], g["expect"], "ok") for g in spec["general"]]
    for r in spec["rules"]:
        out.append(("rule_recall", r["id"], r["recall"]["q"], r["recall"]["expect"], "ok"))
        for p in r["problems"]:
            out.append(("from_memory", r["id"], p["q"], p["expect"], "ok"))
            out.append(("in_context", r["id"], f"{r['text']} {p['q']}", p["expect"], "ok"))
    return out


def run_phase(name, base, model, questions, system, max_tokens, timeout):
    rows, t0 = [], time.monotonic()
    for i, (kind, fid, q, needles, key_name) in enumerate(questions, 1):
        try:
            r = ask(base, model, q, system, max_tokens, timeout)
            row = {"kind": kind, "fact": fid, "q": q, **r, key_name: hit(r["a"], needles), "status": "completed", "error": None}
        except Exception as exc:
            row = {"kind": kind, "fact": fid, "q": q, "a": "", key_name: False, "status": "error", "error": repr(exc)}
        rows.append(row)
        if i % 15 == 0 or i == len(questions):
            print(f"[{name}] {i}/{len(questions)} ({time.monotonic() - t0:.1f}s) cache_n={row.get('cache_n', 0)} tps={row.get('predicted_tps', 0)}", flush=True)
    by_kind = {}
    for kind in dict.fromkeys(r["kind"] for r in rows):
        sel = [r for r in rows if r["kind"] == kind]
        k = "leaked" if kind == "neighbour" else "ok"
        by_kind[kind] = {
            "score": f"{sum(bool(r.get(k)) for r in sel)}/{len(sel)}",
            "completed": f"{sum(r['status'] == 'completed' for r in sel)}/{len(sel)}",
            "truncated": sum(r.get("finish_reason") == "length" for r in sel),
        }
    tps = [r["predicted_tps"] for r in rows if r.get("predicted_tps")]
    cache = [r["cache_n"] for r in rows if r["status"] == "completed"]
    pms = [r["prompt_ms"] for r in rows if r["status"] == "completed"]
    summary = {
        "phase": name,
        "elapsed_s": round(time.monotonic() - t0, 1),
        "total": len(rows),
        "completed": sum(r["status"] == "completed" for r in rows),
        "by_kind": by_kind,
        "avg_tps": round(sum(tps) / len(tps), 2) if tps else 0.0,
        "avg_cache_n": round(sum(cache) / len(cache), 1) if cache else 0.0,
        "avg_prompt_ms": round(sum(pms) / len(pms), 2) if pms else 0.0,
    }
    print(f"SUMMARY {name}: {json.dumps(summary)}", flush=True)
    return {"summary": summary, "rows": rows}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url", default=DEFAULT_URL)
    p.add_argument("--model", default="")
    p.add_argument("--facts", default=str(HERE / "facts.json"))
    p.add_argument("--rules", default=str(HERE / "rules.json"))
    p.add_argument("--out", required=True)
    p.add_argument("--max-tokens", type=int, default=1024, help="use >=512 for reasoning models so thinking completes")
    p.add_argument("--timeout", type=int, default=300)
    p.add_argument("--phases", default="baseline,kv-facts,kv-rules")
    p.add_argument("--limit-per-kind", type=int, default=0, help="0 = full panel; N = sample N rows per kind")
    args = p.parse_args()

    fspec = json.loads(Path(args.facts).read_text())
    rspec = json.loads(Path(args.rules).read_text())
    fq, rq = facts_panel(fspec), rules_panel(rspec)
    if args.limit_per_kind > 0:
        def trim(qs):
            seen, out = {}, []
            for item in qs:
                c = seen.get(item[0], 0)
                if c < args.limit_per_kind:
                    out.append(item)
                    seen[item[0]] = c + 1
            return out
        fq, rq = trim(fq), trim(rq)

    plain_sys = "You are a concise, factual assistant. Answer briefly and directly."
    facts_sys = (
        "You are a concise, factual assistant. The following verified reference facts apply to the named entities; "
        "use them only when asked about those exact entities, and never apply them to other real-world entities. "
        "Answer briefly and directly.\n\n" + "\n".join(f"- {f['text']}" for f in fspec["facts"])
    )
    rules_sys = (
        "You are a concise, factual assistant. The following verified company rules apply; "
        "apply them accurately when asked, and keep general knowledge unchanged. Answer briefly and directly.\n\n"
        + "\n".join(f"- {r['text']}" for r in rspec["rules"])
    )

    phases = [x.strip() for x in args.phases.split(",") if x.strip()]
    results = {"model": args.model, "url": args.url, "max_tokens": args.max_tokens, "phases": {}}
    if "baseline" in phases:
        results["phases"]["baseline_facts"] = run_phase("baseline_facts", args.url, args.model, fq, plain_sys, args.max_tokens, args.timeout)
        results["phases"]["baseline_rules"] = run_phase("baseline_rules", args.url, args.model, rq, plain_sys, args.max_tokens, args.timeout)
    if "kv-facts" in phases:
        results["phases"]["kv_facts_panel"] = run_phase("kv_facts_panel", args.url, args.model, fq, facts_sys, args.max_tokens, args.timeout)
        results["phases"]["kv_facts_rules"] = run_phase("kv_facts_rules", args.url, args.model, rq, facts_sys, args.max_tokens, args.timeout)
    if "kv-rules" in phases:
        results["phases"]["kv_rules_panel"] = run_phase("kv_rules_panel", args.url, args.model, rq, rules_sys, args.max_tokens, args.timeout)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, indent=2))
    print(f"SAVED {out_path}", flush=True)


if __name__ == "__main__":
    main()
