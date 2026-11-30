#!/usr/bin/env bash
# Rootless FRR lab: three real FRR 10.x routers in Linux network namespaces, no Docker or root needed.
# Uses user namespaces (unshare) and the FRR image's root filesystem pulled from quay.io.
# Usage: frr-lab.sh fetch | up | down | status | exec <router> <vtysh args...>
set -euo pipefail
LAB_DIR="${LAB_DIR:-$HOME/.netauto-lab}"
FRR_TAG="${FRR_TAG:-10.4.5}"
ROOT="$LAB_DIR/frr-root"
ROUTERS="r1 r2 r3"
# links: name:routerA:ifaceA:routerB:ifaceB
LINKS="l12:r1:eth1:r2:eth1 l23:r2:eth2:r3:eth1 l13:r1:eth2:r3:eth2"

holder_pid() { [ -f "$LAB_DIR/holder.pid" ] && kill -0 "$(cat "$LAB_DIR/holder.pid")" 2>/dev/null && cat "$LAB_DIR/holder.pid"; }
inns() { nsenter -t "$(holder_pid)" -U -m -n --preserve-credentials "$@"; }
rns()  { local r="$1"; shift; nsenter -t "$(cat "$LAB_DIR/$r.nspid")" -U -m -n -u --preserve-credentials "$@"; }

fetch() {
  [ -x "$ROOT/usr/lib/frr/zebra" ] && { echo "FRR $FRR_TAG rootfs already at $ROOT"; return; }
  mkdir -p "$ROOT" "$LAB_DIR/layers"
  local tok h list arch
  tok=$(curl -fsS "https://quay.io/v2/auth?service=quay.io&scope=repository:frrouting/frr:pull" | python3 -c 'import sys,json;print(json.load(sys.stdin)["token"])')
  h="Authorization: Bearer $tok"
  arch=$(uname -m | sed 's/x86_64/amd64/;s/aarch64/arm64/')
  digest=$(curl -fsS -H "$h" -H 'Accept: application/vnd.docker.distribution.manifest.list.v2+json' \
    "https://quay.io/v2/frrouting/frr/manifests/$FRR_TAG" | python3 -c "import sys,json;print([m['digest'] for m in json.load(sys.stdin)['manifests'] if m['platform']['architecture']=='$arch'][0])")
  curl -fsS -H "$h" -H 'Accept: application/vnd.docker.distribution.manifest.v2+json' \
    "https://quay.io/v2/frrouting/frr/manifests/$digest" | python3 -c 'import sys,json;print("\n".join(l["digest"] for l in json.load(sys.stdin)["layers"]))' > "$LAB_DIR/layers.txt"
  i=0
  while read -r dg; do i=$((i+1)); curl -fsSL -H "$h" "https://quay.io/v2/frrouting/frr/blobs/$dg" -o "$LAB_DIR/layers/$i.tgz"; tar -xzf "$LAB_DIR/layers/$i.tgz" -C "$ROOT"; done < "$LAB_DIR/layers.txt"
  rm -rf "$LAB_DIR/layers"
  echo "FRR $FRR_TAG rootfs ready at $ROOT"
}

up() {
  fetch
  # the FRR user must be in the vty group for the daemons' socket permissions
  grep -q '^frrvty:.*root' "$ROOT/etc/group" || sed -i 's/^frrvty:\([^:]*\):\([^:]*\):\(.*\)$/frrvty:\1:\2:\3,root/;s/:,root$/:root/' "$ROOT/etc/group"
  holder_pid >/dev/null && { echo "lab already up"; status; return; }
  mkdir -p "$LAB_DIR"
  setsid nohup unshare -Urmn --kill-child bash -c "echo \$\$ > '$LAB_DIR/holder.pid'; exec sleep infinity" >/dev/null 2>&1 &
  for _ in $(seq 1 50); do holder_pid >/dev/null && break; sleep 0.1; done
  holder_pid >/dev/null || { echo "cannot create user namespace (unprivileged user namespaces disabled?)"; exit 1; }
  # one network namespace per router, each held by a sleeping process
  for r in $ROUTERS; do
    inns bash -c "setsid nohup unshare -n -u sleep infinity >/dev/null 2>&1 & echo \$! > '$LAB_DIR/$r.nspid'"
  done
  sleep 0.5
  for r in $ROUTERS; do rns "$r" hostname "$r"; rns "$r" ip link set lo up; done
  # veth links between router namespaces
  for l in $LINKS; do
    IFS=: read -r n ra ia rb ib <<<"$l"
    inns ip link add "$n-a" type veth peer name "$n-b"
    inns ip link set "$n-a" netns "$(cat "$LAB_DIR/$ra.nspid")" name "$ia"
    inns ip link set "$n-b" netns "$(cat "$LAB_DIR/$rb.nspid")" name "$ib"
    rns "$ra" ip link set "$ia" up
    rns "$rb" ip link set "$ib" up
  done
  # FRR daemons per router, separate path space (-N) so configs and sockets do not collide
  for r in $ROUTERS; do
    inns bash -c "mkdir -p '$ROOT/etc/frr/$r' '$ROOT/var/run/frr/$r' '$ROOT/var/lib/frr/$r' '$ROOT/proc' '$ROOT/dev'; chmod 777 '$ROOT/var/run/frr/$r' '$ROOT/var/lib/frr/$r'"
    for d in zebra mgmtd ospfd bgpd; do : > "$ROOT/etc/frr/$r/$d.conf"; done
    printf 'service integrated-vtysh-config\n' > "$ROOT/etc/frr/$r/vtysh.conf"
    inns mount --bind /proc "$ROOT/proc" 2>/dev/null || true
    for dev in null zero urandom random; do
      inns bash -c "[ -e '$ROOT/dev/$dev' ] || touch '$ROOT/dev/$dev'; mountpoint -q '$ROOT/dev/$dev' || mount --bind /dev/$dev '$ROOT/dev/$dev'"
    done
    for d in zebra mgmtd ospfd bgpd; do
      extra="-f /etc/frr/$r/$d.conf"
      [ "$d" = zebra ] && extra="$extra -A 127.0.0.1"
      [ "$d" = mgmtd ] && extra=""
      rns "$r" chroot "$ROOT" /usr/lib/frr/$d -d -N "$r" -u root -g root -P 0 $extra </dev/null >/dev/null 2>"$LAB_DIR/$r-$d.err" || { echo "$d failed on $r"; cat "$LAB_DIR/$r-$d.err"; }
      sleep 0.3
    done
  done
  sleep 1
  echo "lab up: $ROUTERS"
}

down() {
  if holder_pid >/dev/null; then kill "$(cat "$LAB_DIR/holder.pid")" 2>/dev/null || true; fi
  for r in $ROUTERS; do [ -f "$LAB_DIR/$r.nspid" ] && kill "$(cat "$LAB_DIR/$r.nspid")" 2>/dev/null || true; done
  pkill -u "$(id -u)" -f "/usr/lib/frr/(zebra|mgmtd|ospfd|bgpd)" 2>/dev/null || true
  rm -f "$LAB_DIR"/holder.pid "$LAB_DIR"/*.nspid "$LAB_DIR"/*.err
  echo "lab down"
}

status() {
  holder_pid >/dev/null || { echo "lab is down"; return 1; }
  for r in $ROUTERS; do
    echo "== $r"; rns "$r" chroot "$ROOT" vtysh -N "$r" -c "show version" 2>&1 | head -1
  done
}

run_exec() { local r="$1"; shift; rns "$r" chroot "$ROOT" vtysh -N "$r" "$@"; }

cmd="${1:-status}"; shift || true
case "$cmd" in
  fetch) fetch ;; up) up ;; down) down ;; status) status ;;
  exec) run_exec "$@" ;;
  *) echo "usage: $0 fetch|up|down|status|exec <router> <vtysh args>"; exit 2 ;;
esac
