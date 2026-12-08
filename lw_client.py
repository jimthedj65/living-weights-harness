"""Standard-library client for a TensorFold server: greedy chat, keyword checks and /v1/slide/learn events."""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

if sys.version_info < (3, 11):
    sys.exit(f"Python 3.11+ is required (this is {sys.version.split()[0]}).")

DEFAULT_URL = "http://127.0.0.1:8080"
MAX_TOKENS = 96
CHAT_TIMEOUT_S = 300
LEARN_TIMEOUT_S = 900
PRESSURE_TEXT = "memory pressure"  # TensorFold's refusal while the host is short of memory
PRESSURE_WAIT_S = float(os.environ.get("LW_PRESSURE_WAIT_S", "30"))
PRESSURE_DEADLINE_S = float(os.environ.get("LW_PRESSURE_DEADLINE_S", "1800"))
EXIT_INCOMPLETE = 3  # results saved, but some requests did not complete: the run is not comparable
EXIT_PRESSURE = 4  # memory pressure did not ease, or struck mid-lesson: the run is invalid


class PressureRefusal(Exception):
    """The server refused a request for memory pressure before doing any work; safe to retry."""


class ServerPressure(Exception):
    """Memory pressure that a retry cannot fix: the deadline passed or a lesson was cut off mid-way."""

    events = ()  # partial learn events, when a lesson was cut off


def is_pressure(text):
    """True when a server message is a memory-pressure refusal."""
    return PRESSURE_TEXT in str(text or "").lower()


def with_pressure_retry(call, what, sleep=time.sleep, clock=time.monotonic):
    """Return (call(), retries), waiting and retrying while the server refuses for memory pressure."""
    start, retries = clock(), 0
    while True:
        try:
            return call(), retries
        except PressureRefusal as exc:
            if clock() - start >= PRESSURE_DEADLINE_S:
                raise ServerPressure(f"{what}: refused for memory pressure for {PRESSURE_DEADLINE_S:.0f}s "
                                     f"({retries} retries): {exc}") from exc
            retries += 1
            print(f"    memory pressure, retry {retries} in {PRESSURE_WAIT_S:.0f}s: {what}", file=sys.stderr, flush=True)
            sleep(PRESSURE_WAIT_S)


def headers():
    """JSON headers, plus a bearer key from TENSORFOLD_API_KEY when set (1.0.12+ `--slide` needs one)."""
    key = os.environ.get("TENSORFOLD_API_KEY")
    return {"Content-Type": "application/json"} | ({"Authorization": f"Bearer {key}"} if key else {})


def post_json(url, body, timeout):
    """POST a JSON body and return the decoded JSON reply."""
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        if exc.code == 503 and is_pressure(detail):
            raise PressureRefusal(detail) from exc
        raise


def chat(base, body):
    """POST a chat completion, retrying memory-pressure refusals; returns (reply JSON, retries)."""
    return with_pressure_retry(lambda: post_json(f"{base}/v1/chat/completions", body, CHAT_TIMEOUT_S),
                               f"chat {body['messages'][-1]['content'][:60]!r}")


def ask(base, question, max_tokens=MAX_TOKENS):
    """Ask one question with greedy decoding and return the reply text."""
    body = {"temperature": 0, "max_tokens": max_tokens, "messages": [{"role": "user", "content": question}]}
    data, _ = chat(base, body)
    return data["choices"][0]["message"]["content"] or ""


def answer_row(base, question):
    """Ask one question; returns {a, status, error, pressure_retries}. Only ServerPressure escapes."""
    try:
        body = {"temperature": 0, "max_tokens": MAX_TOKENS, "messages": [{"role": "user", "content": question}]}
        data, retries = chat(base, body)
        return {"a": data["choices"][0]["message"]["content"] or "", "status": "completed", "error": None,
                "pressure_retries": retries}
    except (OSError, ValueError, KeyError, IndexError) as exc:
        print(f"    error: {question[:60]!r}: {exc!r}", file=sys.stderr, flush=True)
        return {"a": "", "status": "error", "error": repr(exc), "pressure_retries": 0}


def completion(rows):
    """How many rows completed, overall and per kind, e.g. {"completed": "155/155", "by_kind": {...}}."""
    by_kind = {}
    for r in rows:
        done, total = by_kind.get(r["kind"], (0, 0))
        by_kind[r["kind"]] = (done + (r.get("status", "completed") == "completed"), total + 1)
    done = sum(d for d, _ in by_kind.values())
    return {"completed": f"{done}/{len(rows)}", "all_completed": done == len(rows),
            "pressure_retries": sum(r.get("pressure_retries", 0) for r in rows),
            "by_kind": {k: f"{d}/{t}" for k, (d, t) in by_kind.items()}}


def hit(answer, needles):
    """True when any needle appears in the answer, ignoring case and Unicode spacing; numbers and word starts match whole."""
    norm = re.sub(r"\s+", " ", answer)
    return any(re.search(_bounded(n), norm, re.IGNORECASE) for n in needles)


def _bounded(needle):
    """Regex for a needle whose leading letter/digit or trailing digit may not be glued to a longer word/number."""
    head = r"(?<![\d.,])" if needle[:1].isdigit() else (r"(?<![A-Za-z])" if needle[:1].isalpha() else "")
    tail = r"(?!\d|[.,]\d)" if needle[-1:].isdigit() else ""
    return head + re.escape(needle) + tail


def parse_sse(lines):
    """Turn server-sent event lines into (event, data) pairs, decoding JSON data where it parses."""
    name = None
    for raw in lines:
        line = (raw.decode(errors="replace") if isinstance(raw, bytes) else raw).rstrip("\r\n")
        if line.startswith("event:"):
            name = line[6:].strip()
        elif line.startswith("data:"):
            payload = line[5:].strip()
            try:
                yield name, json.loads(payload)
            except json.JSONDecodeError:
                yield name, payload


def learn(base, text, source="document", echo=True, recall=None):
    """Teach text through /v1/slide/learn and return every event with its arrival time.

    recall: optional external {fact, question, answer} wordings for --slide-drift-gate (never sent to the writer)."""
    body = {"text": text, "source": source}
    if recall:
        body["recall"] = recall
    body = json.dumps(body).encode()
    req = urllib.request.Request(f"{base}/v1/slide/learn", data=body, headers=headers())
    events = []
    with urllib.request.urlopen(req, timeout=LEARN_TIMEOUT_S) as resp:
        for name, data in parse_sse(resp):
            events.append({"event": name, "data": data, "t": time.time()})
            if echo:
                print(f"    {name}: {json.dumps(data)[:160]}", flush=True)
            if data == "[DONE]":
                break  # the server may hold the stream open after its last event
    work = [e for e in events if e["data"] != "[DONE]"]
    pressure = [i for i, e in enumerate(work) if e["event"] == "failed" and is_pressure(e["data"])]
    if pressure and pressure[0] == 0:
        raise PressureRefusal(json.dumps(work[0]["data"]))  # refused before any work: nothing was written
    if pressure:
        exc = ServerPressure(f"memory pressure cut a lesson off mid-way: {json.dumps(work[pressure[0]]['data'])}")
        exc.events = events  # keep the partial lesson log for the saved results
        raise exc
    return events


def learn_retrying(base, text, source="document", echo=True, recall=None):
    """learn() with memory-pressure refusals retried; returns (events, retries)."""
    return with_pressure_retry(lambda: learn(base, text, source, echo, recall), f"learn {text[:60]!r}")


def save(results, prefix, payload):
    """Write payload as results/<prefix>-<timestamp>.json and return the path."""
    results = Path(results)
    results.mkdir(parents=True, exist_ok=True)
    path = results / f"{prefix}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(payload, indent=2))
    print(f"saved {path}")
    return path
