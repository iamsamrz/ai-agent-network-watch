#!/bin/sh
set -eu

monitor=$1
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
samples="$root/examples/multilanguage"
work=$(mktemp -d)
trap 'python3 -c "import shutil, sys; shutil.rmtree(sys.argv[1])" "$work"' EXIT
cd "$work"

javac "$samples/AuditDemo.java" -d "$work"
c++ -std=c++17 -Wall -Wextra "$samples/audit_demo.cpp" -o cpp-demo
flex -o lex.c "$samples/audit_lex.l"
cc lex.c -o lex-demo

sh "$samples/emit.sh" > shell.jsonl
java -cp "$work" AuditDemo > java.jsonl
./cpp-demo > cpp.jsonl
./lex-demo < "$samples/decisions.txt" > lex.jsonl
if printf 'tool unexpected invalid\n' | ./lex-demo; then
    echo 'Lex accepted an invalid outcome' >&2
    exit 1
fi

for language in shell java cpp lex; do
    cmp shell.jsonl "$language.jsonl"
    "$monitor" record --app audit-demo --events "$language-snapshot.jsonl" < "$language.jsonl"
    code=0
    "$monitor" --policy "$samples/policy.json" \
        --events "$language-snapshot.jsonl" > "$language-alerts.jsonl" || code=$?
    test "$code" -eq 3
    python3 - "$language-alerts.jsonl" <<'PY'
import json
from pathlib import Path
import sys

alerts = [json.loads(line) for line in Path(sys.argv[1]).read_text().splitlines()]
assert len(alerts) == 2
assert {(a["app"], a["code"], a["outcome"]) for a in alerts} == {
    ("audit-demo", "TOOL_OUTSIDE_POLICY", "blocked"),
    ("audit-demo", "EGRESS_OUTSIDE_POLICY", "blocked"),
}
PY
    printf '%s: two expected alerts\n' "$language"
done
