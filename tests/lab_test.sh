#!/usr/bin/env bash
# Runs the real lab from start to finish. Takes about 5 minutes.
set -euo pipefail
cd "$(dirname "$0")/.."
export ANSIBLE_NOCOLOR=1
mkdir -p build
play() { ansible-playbook -i ansible/inventory.yml ansible/rollout.yml -e "{\"config_dir\": \"$PWD/build/$1\"}"; }
anycast() { docker exec "clab-edge1-$1-edge" vtysh -c "show running-config" | grep "prefix-list ANYCAST seq"; }
limit() { docker exec "clab-edge1-$1-edge" vtysh -c "show running-config" | grep -m1 -o "maximum-prefix [0-9]*"; }

[ "${KEEP_LAB:-}" ] || ./edgectl up
./edgectl check

echo "--- a fault is found and named, and blocks a drain elsewhere"
./edgectl break wrong_asn iad-t2
sleep 5
./edgectl check | tee build/found.txt || true
grep -q "wrong_asn at iad-t2" build/found.txt
if ./edgectl drain ams; then echo "drained during a fault"; exit 1; fi
./edgectl fix wrong_asn iad-t2
./edgectl check --wait 60

echo "--- a good change reaches every PoP, and users notice nothing"
sed "s/^max_prefixes: .*/max_prefixes: 80/" inventory.yml > build/new-inventory.yml
INVENTORY=build/new-inventory.yml ./edgectl render build/good --drained
for c in t1 t2 t3; do
  docker exec -i "clab-edge1-$c-client" python3 - 203.0.113.1 "${PROBE_SECONDS:-150}" < edgelab/probe.py > "build/rollout-$c.json" &
done
play good
wait
for pop in aus iad ams; do [ "$(limit $pop)" = "maximum-prefix 80" ]; done
python3 - <<'P'
import json
from edgelab.measure import summarize
for c in ("t1", "t2", "t3"):
    r = summarize(**json.load(open(f"build/rollout-{c}.json")))
    print(c, r)
    assert r["lost"] <= r["sent"] / 1000, "users noticed the rollout"
P

echo "--- a bad change is rolled back at the first PoP and goes no further"
mkdir -p build/bad
for f in build/good/*.conf; do sed "s/ANYCAST seq 5 permit 203.0.113.0/ANYCAST seq 5 permit 203.0.112.0/" "$f" > "build/bad/$(basename "$f")"; done
if play bad | tee build/bad.txt; then echo "the bad change was accepted"; exit 1; fi
grep -q "aus was rolled back" build/bad.txt
if grep -q "\[iad" build/bad.txt; then echo "the rollout went on"; exit 1; fi
for pop in aus iad ams; do anycast $pop | grep -q 203.0.113.0/24; done
./edgectl check --wait 60
echo "PASSED"
