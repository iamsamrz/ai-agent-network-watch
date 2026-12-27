#!/bin/sh
# Emit fictional decisions without performing the recorded actions.
cat <<'JSONL'
{"kind":"heartbeat"}
{"kind":"tool_call","name":"inventory.read","outcome":"allowed"}
{"kind":"egress","url":"https://inventory.example.test/items","outcome":"allowed"}
{"kind":"tool_call","name":"inventory.write","outcome":"blocked"}
{"kind":"egress","url":"https://unapproved.example.test/items","outcome":"blocked"}
JSONL
