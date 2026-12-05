#!/bin/zsh
# Living Weights 155-question panel, one run. Nothing machine-specific lives here: every path, port and name
# comes from the environment or a config file (see panel.env.example).
#
#   ./run_panel.sh panel.env            run with the settings in panel.env
#   ./run_panel.sh panel.env --check    validate settings and exit without starting anything
#
# A run: fresh copy of MODEL_DIR, untaught control server from the same binary, 155-question token captures
# before teaching, after teaching and after a restart, lesson verdicts, rules probes and server logs kept.
set -eu

SCRIPT=$0
usage() { echo "usage: $SCRIPT CONFIG_FILE [--check]" >&2; exit 2 }
[ $# -ge 1 ] || usage
CONFIG=$1; MODE=${2:-run}
[ -f "$CONFIG" ] || { echo "CONFIG-MISSING $CONFIG" >&2; exit 2 }
set -a; source "$CONFIG"; set +a

# Required settings; no defaults, because each one is specific to a machine or a run.
REQUIRED=(MODEL_DIR WORK_DIR KEY_FILE HARNESS RUN_NAME OUT_DIR TAUGHT_PORT CLEAN_PORT)
missing=(); for v in $REQUIRED; do [ -n "${(P)v:-}" ] || missing+=$v; done
[ ${#missing} -eq 0 ] || { echo "CONFIG-INCOMPLETE missing: ${missing[*]}" >&2; exit 2 }

# Optional settings. These are part of the test protocol; change them only on purpose, since results stop
# being comparable with earlier panels.
TF_BIN=${TF_BIN:-$(command -v tensorfold || true)}
BIND_HOST=${BIND_HOST:-127.0.0.1}
CONTEXT=${CONTEXT:-8192}
PROMPT_CACHE_GIB=${PROMPT_CACHE_GIB:-4}
DRIFT_GATE=${DRIFT_GATE:-0}
PYTHON=${PYTHON:-python3}
TAUGHT_ENV=${TAUGHT_ENV:-}        # NAME=VALUE pairs for the taught server only, e.g. "TF_SLIDE_LEGACY=1 TF_SLIDE_AUTO=0"
MIN_FREE_PCT=${MIN_FREE_PCT:-70}  # host memory free before the servers load; two copies of the model need ~35% of 96 GiB

pressure_level() { sysctl -n kern.memorystatus_vm_pressure_level 2>/dev/null || echo unknown }  # 1 normal, 2 warn, 4 critical
free_pct() { memory_pressure 2>/dev/null | sed -n 's/.*free percentage: \([0-9]*\)%.*/\1/p' }

problems=()
[ -n "$TF_BIN" ] && [ -x "$TF_BIN" ] || problems+="TF_BIN not executable: '${TF_BIN}'"
[ -d "$MODEL_DIR" ] || problems+="MODEL_DIR not a directory: $MODEL_DIR"
[ -d "$WORK_DIR" ] || problems+="WORK_DIR not a directory: $WORK_DIR"
[ -s "$KEY_FILE" ] || problems+="KEY_FILE missing or empty: $KEY_FILE"
for f in lw_tokens.py lw_facts.py lw_rules.py; do [ -f "$HARNESS/$f" ] || problems+="HARNESS lacks $f: $HARNESS"; done
[[ $RUN_NAME =~ '^[A-Za-z0-9._-]+$' ]] || problems+="RUN_NAME must be letters, digits, . _ - only: $RUN_NAME"
for kv in ${=TAUGHT_ENV}; do [[ $kv =~ '^[A-Z][A-Z0-9_]*=[A-Za-z0-9._/-]*$' ]] || problems+="TAUGHT_ENV entry is not NAME=VALUE: $kv"; done
[ "$TAUGHT_PORT" != "$CLEAN_PORT" ] || problems+="TAUGHT_PORT and CLEAN_PORT must differ"
for p in $TAUGHT_PORT $CLEAN_PORT; do
  [[ $p =~ '^[0-9]+$' ]] || { problems+="port not numeric: $p"; continue }
  ! lsof -nP -iTCP:$p -sTCP:LISTEN >/dev/null 2>&1 || problems+="port $p already has a listener"
done
COPY=$WORK_DIR/model-$RUN_NAME; GRAPH=$WORK_DIR/model-$RUN_NAME-facts.json
[ ! -e "$COPY" ] || problems+="working copy already exists: $COPY (pick a new RUN_NAME)"
[ ! -e "$OUT_DIR" ] || [ -z "$(ls -A "$OUT_DIR" 2>/dev/null)" ] || problems+="OUT_DIR not empty: $OUT_DIR"
[ "$(pressure_level)" = 1 ] || problems+="host memory pressure is not normal (level $(pressure_level)); free the host first"
FREE=$(free_pct); [ -n "$FREE" ] && [ "$FREE" -ge "$MIN_FREE_PCT" ] || problems+="host memory free ${FREE:-unknown}% < MIN_FREE_PCT $MIN_FREE_PCT%"
[ ${#problems} -eq 0 ] || { printf 'PREFLIGHT-FAILED %s\n' "${problems[@]}" >&2; exit 1 }

if [ "$MODE" = "--check" ]; then echo "CONFIG-OK $RUN_NAME ($TF_BIN, ports $TAUGHT_PORT/$CLEAN_PORT, memory free $FREE%)"; exit 0; fi
[ "$MODE" = "run" ] || usage

export TENSORFOLD_API_KEY="$(head -1 "$KEY_FILE")"
TAUGHT=http://$BIND_HOST:$TAUGHT_PORT; CLEAN=http://$BIND_HOST:$CLEAN_PORT
S_TAUGHT=tfpanel-$RUN_NAME-taught; S_CLEAN=tfpanel-$RUN_NAME-clean
GATE_FLAG=(); [ "$DRIFT_GATE" = 1 ] && GATE_FLAG=(--slide-drift-gate)
mkdir -p "$OUT_DIR"

{ "$TF_BIN" --version
  # a source build records its commit; skip unrelated checkouts the binary happens to sit in (e.g. /opt/homebrew)
  src=$(cd "$(dirname "$TF_BIN")" && git rev-parse --show-toplevel 2>/dev/null) && [ -f "$src/build.zig" ] \
    && (cd "$src" && git log -1 --format='%H %s') || true
} | tee "$OUT_DIR/binary-version.txt"
{ (cd "$HARNESS" && git rev-parse HEAD && git status --short && git diff) 2>/dev/null || echo "harness is not a git checkout: $HARNESS"
} > "$OUT_DIR/harness.patch"  # exact harness that produced these results
echo "DRIFT_GATE=$DRIFT_GATE CONTEXT=$CONTEXT PROMPT_CACHE_GIB=$PROMPT_CACHE_GIB TAUGHT_ENV='$TAUGHT_ENV'" > "$OUT_DIR/run-settings.txt"

model_sums() { (cd "$1" && find . -maxdepth 1 -type f ! -name '.*' | sort | xargs shasum -a 256) || { echo "MODEL-SUMS-FAILED $1" >&2; exit 1 } }
serve() {  # serve SESSION FOLDER PORT LOG ENV [extra flags]; tmux does not pass our environment on, so ENV is set inline
  local s=$1 f=$2 port=$3 log=$4 envs=$5; shift 5
  tmux new-session -d -s "$s" "env $envs ${(q)TF_BIN} serve ${(q)f} --host $BIND_HOST --port $port --api-key-file ${(q)KEY_FILE} --context $CONTEXT --no-thinking --no-update-check --prompt-cache-gib $PROMPT_CACHE_GIB ${(j: :)${(q)@}} 2>&1 | tee -a ${(q)log}" </dev/null
  until curl -sf --max-time 5 -H "Authorization: Bearer $TENSORFOLD_API_KEY" "http://$BIND_HOST:$port/v1/models" >/dev/null; do
    tmux has-session -t "$s" 2>/dev/null || { echo "SERVER-DIED $s"; exit 1 }; sleep 5; done
}
stop() {  # tmux hangup does not stop tensorfold serve; TERM it, then wait
  tmux kill-session -t "$1" 2>/dev/null || true; pkill -TERM -f "serve .*--port $2 " || true
  while pgrep -f "serve .*--port $2 " >/dev/null; do sleep 2; done
}
STAGE_FILE=$OUT_DIR/.stage
finish() {  # never leave servers behind; mark any run that did not reach the end as invalid
  local rc=$1 stage=$(cat "$STAGE_FILE" 2>/dev/null || echo unknown)
  stop $S_TAUGHT $TAUGHT_PORT; stop $S_CLEAN $CLEAN_PORT
  [ $rc -eq 0 ] || { echo "RUN-INVALID stage=$stage exit=$rc $(date)" | tee "$OUT_DIR/RUN-INVALID" >&2 }
  rm -f "$STAGE_FILE"
}
# zsh skips EXIT traps when errexit fires inside a function, so the run body goes in a subshell and the parent
# cleans up; the signal trap covers the run being killed from outside.
trap 'finish 143; exit 143' INT TERM HUP
stage() { echo $1 > "$STAGE_FILE"; echo "== $RUN_NAME $1 $(date) memory free $(free_pct)% level $(pressure_level)" }
tok() { $PYTHON lw_tokens.py capture --url $1 --tokenize-url $CLEAN --results "$OUT_DIR" --label $2 }
serve_taught() { serve $S_TAUGHT "$COPY" $TAUGHT_PORT "$OUT_DIR/serve-taught.log" "$TAUGHT_ENV" --name model-$RUN_NAME --slide --slide-graph "$GRAPH" $GATE_FLAG }

run() {
  stage copy
  rsync -a --exclude .cache --exclude .download.lock "$MODEL_DIR/" "$COPY/"
  model_sums "$MODEL_DIR" > "$OUT_DIR/canonical.sha256"; model_sums "$COPY" > "$OUT_DIR/copy.sha256"
  [ -s "$OUT_DIR/canonical.sha256" ] && diff "$OUT_DIR/canonical.sha256" "$OUT_DIR/copy.sha256" && echo "COPY MATCHES CANONICAL" || { echo "COPY-CHECK-FAILED"; exit 1 }

  stage serve
  serve $S_CLEAN "$MODEL_DIR" $CLEAN_PORT "$OUT_DIR/serve-clean.log" "" --name model-clean
  serve_taught
  [ "$(pressure_level)" = 1 ] || { echo "MEMORY-PRESSURE with both servers loaded (level $(pressure_level))" >&2; exit 4 }
  cd "$HARNESS"
  stage before-teaching
  tok $CLEAN clean-1; tok $TAUGHT taught-before
  $PYTHON lw_rules.py probe --url $TAUGHT --results "$OUT_DIR" --label taught-before

  stage teach
  $PYTHON lw_facts.py learn --url $TAUGHT --results "$OUT_DIR"
  $PYTHON lw_facts.py probe --url $TAUGHT --results "$OUT_DIR" --label after-learn
  $PYTHON lw_rules.py probe --url $TAUGHT --results "$OUT_DIR" --label after-facts
  tok $TAUGHT taught-after

  stage restart
  stop $S_TAUGHT $TAUGHT_PORT
  serve_taught
  tok $TAUGHT taught-restart
  $PYTHON lw_facts.py probe --url $TAUGHT --results "$OUT_DIR" --label after-restart
  tok $CLEAN clean-2
  cp "$GRAPH" "$OUT_DIR/graph-final.json"
}

set +e; ( set -e; run ); rc=$?; set -e
finish $rc
[ $rc -ne 0 ] || echo "RUN-DONE $RUN_NAME $(date)"
exit $rc
