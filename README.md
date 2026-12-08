# Living Weights harness

A test harness and console for [TensorFold](https://github.com/ashhart/TensorFold)'s
[Living Weights](https://github.com/ashhart/TensorFold/blob/main/docs/living-weights.md), which teaches a running
model new facts by writing them into its weights. It was written to reproduce
[ashhart/TensorFold#646](https://github.com/ashhart/TensorFold/issues/646).

Tools for measuring what a Living Weights lesson changes, beyond the fact it teaches. They talk to running
`tensorfold serve` processes over HTTP; nothing here loads a model. Python 3.11+, standard library only.

Every run compares a taught copy against the same checkpoint with greedy decoding (`temperature: 0`). On one engine and
checkpoint greedy replies are byte-identical, so any answer that differs was changed by learning.

## Servers

Teach a copy, never your only folder (see [the Living Weights guide](https://github.com/ashhart/TensorFold/blob/main/docs/living-weights.md)). For the
cross-checks, also serve an untouched folder of the same checkpoint without `--slide`:

```sh
export TENSORFOLD_API_KEY="$(openssl rand -hex 24)"
tensorfold serve COPY --slide --slide-graph facts-graph.json --port 8080 --no-thinking
tensorfold serve ORIGINAL --port 8081 --no-thinking
```

From 1.0.12 `--slide` refuses to start without a key. The scripts and the console send `TENSORFOLD_API_KEY` as a bearer
key when it is set, so export it in every shell that runs them.

## Fact test (`lw_facts.py`, `facts.json`)

20 fictional facts, so a correct answer can only come from learning. Each has two paraphrased recall questions and a
neighbour question about a real thing of the same kind that must not pick the fact up ("How long is the Golden Gate
Bridge?" next to "The Quillon bridge is 1,312 metres long."), plus 15 unrelated controls.

```sh
python3 lw_facts.py baseline --url http://127.0.0.1:8080
python3 lw_facts.py learn    --url http://127.0.0.1:8080       # --only f14,f18 to teach some; --source chat
python3 lw_facts.py probe    --url http://127.0.0.1:8080       # again after a restart: --label after-restart
```

Each entry in `facts.json` also carries `gate_recall` (the recall questions keyed to the source sentence and the
extracted pieces) so `lw_facts.py learn` sends supplied recall wordings when the server runs with
`--slide-drift-gate`. Any extracted piece that does not match a supplied entry is logged as `gate_unkeyed`.

## General knowledge and rules (`lw_rules.py`, `rules.json`)

60 general-knowledge questions, and four fictional rules (a fee, a pay rate, a made-up unit, a replacement interval)
each used in two problems. `probe` asks the problems from memory and again with the rule stated in the prompt, which
shows whether a lesson damages reasoning the model could already do.

```sh
python3 lw_rules.py probe --url http://127.0.0.1:8080
python3 lw_rules.py learn --url http://127.0.0.1:8080
python3 lw_rules.py probe --url http://127.0.0.1:8080 --label after
```

Each phase writes every question and answer to `results/<phase>-<timestamp>.json` (`--results DIR` to move it).

## Token-for-token comparison (`lw_tokens.py`)

Asks all 155 questions of both panels and keeps each greedy reply with its token ids, then reports per kind how many
replies match a reference capture token for token and where each other one first differs. The ids come from reading
the reply text with one server's `/tokenize`, so both captures are read by the same tokenizer.

```sh
python3 lw_tokens.py capture --url http://127.0.0.1:8081 --label untaught
python3 lw_tokens.py capture --url http://127.0.0.1:8080 --tokenize-url http://127.0.0.1:8081 --label taught
python3 lw_tokens.py compare --ref results/tokens-A.json --test results/tokens-B.json
```

### Completion and memory-pressure handling

Every capture, probe and learn result records `completion` (completed `N/total`, per kind, and pressure retries) so
runs remain directly comparable. `lw_client.py` retries host memory-pressure refusals (HTTP 503 on chat, or a learn
stream refused before any work) every `LW_PRESSURE_WAIT_S` (default 30 s) up to `LW_PRESSURE_DEADLINE_S` (default
1800 s). Persistent pressure or mid-lesson pressure aborts and saves partial results with exit code `4`; other
incomplete runs exit `3`. `lw_tokens.py compare` compares only rows complete on both sides.

## Full panel runner (`run_panel.sh`, `panel.env.example`)

Runs the complete 155-question protocol end to end: copies the source checkpoint, verifies SHA-256 against the
untouched model, starts both untaught and taught servers in tmux, captures before/after/restart token panels and
fact/rules probes, and stops both servers on exit or failure. Nothing machine-specific is hardcoded.

```sh
cp panel.env.example panel.env
# edit paths, ports, RUN_NAME and optional DRIFT_GATE / TAUGHT_ENV
./run_panel.sh panel.env --check
./run_panel.sh panel.env
```

Requires `zsh`, `tmux`, `rsync`, `curl` and `shasum`. On macOS, preflight also checks host memory pressure and
`MIN_FREE_PCT` (default 70%) before loading two model copies. From TensorFold 1.3.6, `--slide` defaults to folded
memory; set `TAUGHT_ENV="TF_SLIDE_LEGACY=1"` with `DRIFT_GATE=1` to measure the pocket learner and drift gate, or
`TAUGHT_ENV="TF_SLIDE_AUTO=0"` with `DRIFT_GATE=0` to measure folded memory without auto-learning the panel prompts.

## KV-cache in-context comparison (`lw_kv_compare.py`)

Measures the same 155-question `facts.json` + `rules.json` panels against any OpenAI-compatible server (for example
`llama-server` with RAM/NVMe/Optane KV caching, or an untaught TensorFold server) in three phases: cold baseline,
20 fictional facts cached in a shared system prompt (`kv-facts`), and 4 fictional rules cached in a shared system
prompt (`kv-rules`). Records scores, prompt cache hits (`cache_n`), prompt ms, and decode speed alongside answers.

```sh
TENSORFOLD_API_KEY="$KEY" python3 lw_kv_compare.py \
  --url http://127.0.0.1:8080 --model your-model --out results/kv-compare.json --max-tokens 1024
```

## Console (`console.py`)

```sh
python3 console.py --learn http://127.0.0.1:8080 --reference http://127.0.0.1:8081 [--model NAME=URL ...]
```

Open `http://127.0.0.1:8090/`. The page is served on loopback with the servers behind one origin, since the server
sends no CORS headers. Only the `--learn` server can be taught; `/v1/slide` paths to any other server are refused.

- Chat with any of the servers. Replies render as markdown (marked + DOMPurify), with mermaid and SVG diagrams.
- Teach a fact, sent as a document or as chat. Before teaching, the reference rates the statement CONTRADICTS,
  CONSISTENT or UNKNOWN from its own knowledge; after teaching, the reference writes questions shaped like the fact
  about real things, and those plus a fixed panel are asked of both servers side by side, with differences marked.
- The fact graph and dashboard links open the learning server's own pages.

The page loads marked, DOMPurify and mermaid from cdn.jsdelivr.net; without them it shows plain text.

## Tests

`python3 -m unittest discover -s tests -t .` from the repository root runs against a fake server; no model is needed.

## Provenance checks (`provenance/`)

Independent checks of the published TensorFold 1.3.10 binaries against the public source, and a count of the AI agents
named in the commit history. Facts only; no position on the project or the people behind it.

- [`provenance/REPORT.md`](provenance/REPORT.md): summary of what was checked, what was found and what was not checked.
- [`provenance/BUILD-VERIFICATION-1.3.10.md`](provenance/BUILD-VERIFICATION-1.3.10.md): rebuild steps, toolchain versions and hashes.
- [`provenance/FORENSIC-TRAIL.md`](provenance/FORENSIC-TRAIL.md): follow-up checks on the Windows, MLX and desktop app files, the Homebrew install path, a second version (1.2.9) and the binaries' network destinations.
- [`provenance/rebuilt-fatbins-1.3.10.sha256`](provenance/rebuilt-fatbins-1.3.10.sha256): hashes of the 179 recompiled CUDA kernel images.

## Licence

Apache-2.0, the same as TensorFold. Not affiliated with or endorsed by the TensorFold project.
