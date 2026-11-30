#!/usr/bin/env bash
# Real run against the public RouteViews Cisco IOS XE router (read-only looking glass).
export NETAUTO_PASSWORD=rviews
A="-i lab/routeviews/devices.yml -t templates"
D="-i lab/routeviews/devices_drift.yml -t templates"
run() { echo; echo "\$ $*"; "$@"; echo "[exit code $?]"; }
echo "# netauto-lab vs route-views.routeviews.org (public, anonymous, read-only Cisco IOS XE)"
run netauto render $A
run netauto diff $A
run netauto audit $A -r lab/routeviews/compliance.yml
run netauto backup $A -o backups
run cat backups/route-views-*.cfg
run netauto diff $D
run netauto push $D
run netauto push $D --apply
