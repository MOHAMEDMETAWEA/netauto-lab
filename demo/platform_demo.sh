#!/usr/bin/env bash
# End-to-end demo against the real FRR lab: drift -> failed validation -> apply fix via API -> validate -> rollback.
# Needs the lab up (lab/local/frr-lab.sh up). Output of a real run is in demo/platform_session.txt.
set -u
cd "$(dirname "$0")/.."
export LAB_DIR="${LAB_DIR:-/tmp/netlab}" NETAUTO_INVENTORY=inventory/frr-local.yml \
  NETAUTO_RULES=inventory/compliance-frr.yml NETAUTO_DB="${NETAUTO_DB:-/tmp/netauto-demo.db}" PORT="${PORT:-8099}"
rm -f "$NETAUTO_DB"
LAB=lab/local/frr-lab.sh
B="http://127.0.0.1:$PORT"
say() { printf '\n\033[1m$ %s\033[0m\n' "$*"; }
pj() { python -c "import sys,json;d=json.load(sys.stdin);$1"; }
python -m uvicorn netauto.api:app --port "$PORT" >/tmp/netauto-uvicorn.log 2>&1 &
API=$!; trap 'kill $API 2>/dev/null' EXIT
for _ in $(seq 30); do curl -sf $B/health >/dev/null && break; sleep 0.3; done

say "1. dry run: what would change on a fresh lab? (nothing sent)"
python -m netauto.cli push -i $NETAUTO_INVENTORY | head -8
say "2. apply the desired state to r1 r2 r3 (via API, recorded in change history)"
for r in r1 r2 r3; do curl -s -XPOST $B/devices/$r/push -H 'content-type: application/json' \
  -d '{"apply":true,"message":"initial build"}' | pj "print('$r', d['status'], 'change', d.get('change_id'), len(d['commands']),'commands')"; done
say "3. validate (waits for OSPF/BGP to converge)"
python -m netauto.cli validate -i $NETAUTO_INVENTORY --wait 30

say "4. someone breaks r2 by hand: wrong OSPF hello on eth1 plus a stray description"
$LAB exec r2 -c "configure terminal" -c "interface eth1" -c "ip ospf hello-interval 3" -c "description rogue edit" -c end
say "5. drift detected by the API"
curl -s $B/devices/r2/drift | pj "print(d['diff'])"
say "6. validation sees the damage once the dead timer expires"
sleep 42
python -m netauto.cli validate -i $NETAUTO_INVENTORY | grep -E "FAIL|failed"
say "7. apply the desired state to r2 (prune removes the rogue lines)"
curl -s -XPOST $B/devices/r2/push -H 'content-type: application/json' -d '{"apply":true,"message":"fix rogue edit"}' | pj "print(d['status'],'change',d.get('change_id'));print('\n'.join(d['commands']))"
python -m netauto.cli validate -i $NETAUTO_INVENTORY --wait 30
say "8. roll back that fix (restores the snapshot taken before it, i.e. the broken state)"
CID=$(curl -s $B/changes | pj "print([c['id'] for c in d if c['device']=='r2' and c['message']=='fix rogue edit'][0])")
curl -s -XPOST $B/changes/$CID/rollback | pj "print(d['status'],'change',d.get('change_id'));print('\n'.join(d['commands']))"
curl -s $B/devices/r2/drift | pj "print('in_sync =', d['in_sync'])"
say "9. re-apply desired state and confirm the network is healthy again"
curl -s -XPOST $B/devices/r2/push -H 'content-type: application/json' -d '{"apply":true,"message":"re-apply after rollback test"}' | pj "print(d['status'])"
python -m netauto.cli validate -i $NETAUTO_INVENTORY --wait 30
say "10. change history"
curl -s $B/changes | pj "[print(c['id'],c['device'],c['status'],c['message']) for c in reversed(d)]"
if [ -n "${KEEP_API:-}" ]; then echo "API kept running"; wait $API; fi
