#!/usr/bin/env bash
# Offline demo against the mock devices. Run from the repo root.
set -u
rm -rf .mock backups
echo '$ netauto diff';                      netauto diff
echo; echo '$ netauto audit';               netauto audit
echo; echo '$ netauto push -d r1   (dry run)'; netauto push -d r1
echo; echo '$ netauto push --apply --prune'; netauto push --apply --prune
echo; echo '$ netauto diff';                netauto diff
echo; echo '$ netauto audit';               netauto audit
echo; echo '$ netauto backup';              netauto backup
