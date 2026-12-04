# netauto-lab

A network-automation platform in Python, built and tested against **emulated FRR 10.4.5 routers (network namespaces on one machine)**, not mocks.

It renders device configs from templates, pushes them to routers, detects drift, audits compliance, keeps change history with rollback, validates the network after a change (OSPF, BGP, routes), and exposes all of that through a REST API, a small web dashboard and Prometheus metrics. A GitOps workflow shows a dry-run diff on pull requests and applies on merge.

![topology](docs/img/topology.png)

The lab: three FRR routers in a triangle, OSPF area 0 on every link, iBGP AS 65000 full mesh over loopbacks. The demo video (`demo/platform-run-replay.mp4`, a replay of captured output) starts with this diagram, then shows the live routers' interfaces, then the configuration, validation, drift and rollback.

![dashboard with drift on r3](docs/img/dashboard-drift.png)

## What is in it

| Piece | What it does | Where |
| --- | --- | --- |
| Config engine | Jinja2 templates, hierarchical parser (interface, router bgp > address-family), diff, minimal push, prune | `netauto/configtools.py`, `templates/` |
| Drivers | `exec` (FRR via vtysh), `netmiko` (SSH/telnet to IOS-style gear), `mock` (offline tests) | `netauto/drivers.py` |
| Real lab | 3 FRR 10.4.5 routers, OSPF + iBGP, two ways to run: rootless Linux namespaces, or containerlab | `lab/local/frr-lab.sh`, `lab/frr/` |
| Validation | OSPF neighbors Full, BGP Established, peer loopbacks routed | `netauto/validate.py` |
| History | SQLite: snapshots, changes (diff, commands, status), compliance runs; rollback restores the pre-change snapshot | `netauto/store.py`, `netauto/service.py` |
| API + dashboard | FastAPI: `/devices`, `/drift`, `/compliance`, `/push` (dry run unless `apply: true`), `/changes`, `/rollback`, `/validate`, `/metrics` | `netauto/api.py`, `netauto/web/index.html` |
| Monitoring | Prometheus config, alert rules, Grafana dashboard JSON | `monitoring/` |
| CI/CD | Lint + tests; network workflow with dry-run diff on PR and apply + validate on merge | `.github/workflows/` |
| CLI | `render diff audit backup push validate` | `netauto/cli.py` |

Design choices: dry run is the default everywhere. Missing template variables are errors. Pushing twice does nothing the second time (tested against the real routers). Write endpoints need `X-API-Key` when `NETAUTO_API_KEY` is set. Device passwords come from `NETAUTO_PASSWORD`, never from files.

## Run it

```bash
pip install -r requirements.txt && pip install -e .
pytest -q                                   # unit tests, no lab needed

# Emulated FRR lab, no Docker or root needed (needs unprivileged user namespaces)
lab/local/frr-lab.sh up                     # downloads the FRR image rootfs from quay.io on first run
export NETAUTO_INVENTORY=inventory/frr-local.yml NETAUTO_RULES=inventory/compliance-frr.yml
netauto diff -i $NETAUTO_INVENTORY          # real drift on empty routers
netauto push -i $NETAUTO_INVENTORY --apply --prune
netauto validate -i $NETAUTO_INVENTORY --wait 60
uvicorn netauto.api:app --port 8099         # dashboard on http://127.0.0.1:8099/
NETAUTO_LAB=1 pytest -q -m lab              # integration tests against the real routers
demo/platform_demo.sh                       # the full scenario below (takes ~90 s)

# Or with containerlab (needs Docker and root)
sudo containerlab deploy -t lab/frr/topology.clab.yml
NETAUTO_INVENTORY=inventory/frr-clab.yml netauto diff
```

## The demo scenario (real run)

`demo/platform_session.txt` is the captured output of `demo/platform_demo.sh` on the three FRR routers:

1. Fresh routers drift from the desired state. Dry run sends nothing.
2. Apply through the API: 32 commands per router, recorded as changes 1 to 3.
3. Validation passes: 2/2 OSPF neighbors Full and 2/2 BGP sessions Established on every router, all loopbacks routed.
4. Someone edits r2 by hand (OSPF hello interval and a description). The API reports the drift.
5. After the dead timer, validation fails on r1 and r2 (OSPF adjacency lost). This is the post-change check doing its job.
6. Apply the desired state to r2 with prune. The adjacency recovers and validation passes.
7. Roll back that change (restores the broken snapshot), then re-apply. History shows all six changes.

![prometheus](docs/img/prometheus-graph.png)

## What was tested, exactly

| Area | Status |
| --- | --- |
| Config engine, store, API, auth, dry-run default, rollback (mock device) | 27 unit tests, pass, run in CI |
| Push, idempotency, drift repair, convergence on 3 emulated FRR 10.4.5 routers (network namespaces on one machine, rootless lab) | 3 integration tests, run here, pass (30 passed in total with the lab up) |
| Full demo scenario incl. OSPF failure and recovery, rollback | run here, output in `demo/platform_session.txt` |
| FastAPI service and dashboard against the real lab | run here, screenshots in `docs/img/` |
| Prometheus scraping `/metrics` | Prometheus 2.55.1 binary run here, target `up`, drift 0 to 1 seen in its query API |
| Netmiko against a real Cisco IOS XE router, read-only | run earlier, see below |
| Containerlab topology and `network.yml` workflow on a GitHub runner | run 3 passed (deploy lab, dry-run diff, apply, validate, `pytest -m lab`): https://github.com/MOHAMEDMETAWEA/netauto-lab/actions/runs/46427712888 . The first two runs failed and were fixed (containerlab install, vtysh warnings in the config text). Not run here locally (no Docker) |
| Grafana dashboard and `docker-compose.yml` | **not run** (no Docker here). The JSON is written for the metrics above but was never loaded into Grafana |
| Netmiko `push --apply` to a real Cisco device | **not tested** |
| More than 3 routers, BGP policy, multi-vendor | **not tested**, templates are FRR-only |

## Honest limits

- The rootless lab is 3 FRR routers in Linux network namespaces on one machine. That is real FRR code and a real config path (vtysh), but no real links, no hardware, no scale.
- Rollback restores the last snapshot taken before a change. It is not transactional: if a push fails halfway, the device can be in between, and the change is recorded as `failed`.
- The parser handles the FRR/IOS indentation style used here. It is not a full grammar for every vendor feature.
- No user accounts: the API has one shared key for writes, and reads are open. Do not expose it to the internet as is.
- Sessions to routers are local exec (vtysh) or Netmiko. No NETCONF, gNMI or NAPALM.
- `--prune` on FRR deletes whole `router ...` sections that are not desired and child lines that are not desired. It never deletes interfaces.
- Validation checks are specific to this OSPF + iBGP design.

## Layout

```
netauto/        engine, drivers, store, service, validate, api, web/
templates/      ios_base.j2, frr_base.j2, routeviews_facts.j2
inventory/      devices.yml (mock), frr-local.yml, frr-clab.yml, compliance*.yml
lab/            local/ (rootless FRR lab), frr/ (containerlab), routeviews/ (public Cisco router), README
monitoring/     prometheus.yml, alerts.yml, grafana/, docker-compose.yml
demo/           platform_demo.sh + platform_session.txt, offline mock demo, RouteViews session
docs/           ARCHITECTURE.md, screenshots
tests/          unit tests and lab integration tests
```

## Tested against a real Cisco device (read-only)

On 2026-11-30 the tool was run against `route-views.routeviews.org`, a public Cisco IOS XE router (ASR1000) operated by the University of Oregon RouteViews project. It allows anonymous read-only logins (see https://www.routeviews.org/aaa.html). Inventory, rules and the exact session are in `lab/routeviews/`, `demo/lab_session.sh` and `demo/lab_session_output.txt`. A screen recording of the session is `demo/lab-run.mp4` (a replay of the captured terminal output with its real timing).

What ran for real over telnet through Netmiko (`cisco_ios_telnet`):
- `render`, `diff` (in sync, and a deliberately wrong expected version shows drift), `audit` (3 rules pass), `backup` (file written)
- `push` dry run (prints the command, sends nothing)
- `push --apply` is **refused** by the `read_only: true` guard before anything is sent

What this found and fixed:
- A parser bug: lines starting with `end` (such as `endpoint...`) were dropped, not just the final `end`. Now fixed, with a regression test.
- Backup files had no trailing newline.
- The Netmiko driver could not do telnet, custom ports or timeouts, and had no way to protect shared devices. Added `port`, `timeout`, `config_command` and `read_only` inventory fields.
- Errors from Netmiko (timeouts, auth) printed a traceback. They now print one line and exit 2.

## License

MIT
