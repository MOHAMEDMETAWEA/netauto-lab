# netauto-lab

A small Python tool for network config automation. It renders device configs from templates, shows drift against what is running, audits against compliance rules, backs up configs and pushes only the missing lines.

It ships with a **mock device**, so everything runs and is tested offline. A **Netmiko driver** is included for real Cisco IOS-style devices over SSH.

## What it does

| Command | Purpose |
| --- | --- |
| `netauto render` | Print the desired config from a Jinja2 template plus inventory variables |
| `netauto diff` | Show running vs desired (exit code 1 if any device drifts) |
| `netauto audit` | Check running configs against regex rules in `inventory/compliance.yml` |
| `netauto backup` | Save running configs to timestamped files |
| `netauto push` | Dry run by default. `--apply` sends only the missing lines. `--prune` also removes lines not in the desired config |

Design choices:
- Dry run is the default. Nothing changes a device without `--apply`.
- Missing template variables are errors (`StrictUndefined`), not blank lines.
- Pushing twice does nothing the second time (idempotent). A test checks this.
- The SSH password is read from the `NETAUTO_PASSWORD` environment variable, never stored in files.

## Quick start (offline, no devices needed)

```bash
git clone https://github.com/MOHAMEDMETAWEA/netauto-lab.git
cd netauto-lab
pip install -e ".[dev]"
pytest -q
./demo/run_demo.sh
```

`demo/demo_output.txt` is a captured run: two mock routers start with drifted configs (telnet on vty, a stale NTP server, a wrong domain). The demo shows the diff, the failed audit, a dry run, the applied push, then a clean diff and a passing audit.

## Using real devices

Edit `inventory/devices.yml`:

```yaml
devices:
  r1:
    host: 192.0.2.11        # your device
    driver: netmiko
    username: admin
```

```bash
export NETAUTO_PASSWORD='...'
netauto diff -d r1
netauto push -d r1            # dry run first
netauto push -d r1 --apply
```

See `lab/README.md` for ways to get a free practice lab.

## Layout

```
netauto/        package: cli, inventory, render, configtools, drivers, audit
templates/      Jinja2 config templates
inventory/      devices.yml and compliance.yml
tests/          pytest suite (16 tests)
lab/            practice-lab guide and the public RouteViews lab inventory
demo/           demo script and captured output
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

## Honest limits

- **Not tested:** pushing configuration to any real device. The lab router is read-only, so `push --apply` was only proven to be refused. The mock device is the only place changes were applied.
- **Not tested:** `show running-config` on a real device (the public router does not allow it). The real run used `show version | include ...` as the "config" source via `config_command`, so it checked version facts, not a full config.
- SSH was not exercised, only telnet. The same Netmiko code path is used.
- The mock device is a test double that understands only the commands this tool sends. It is not an IOS emulator.
- The template and parser cover IOS-style `interface`, `line` and `router` sections, plus top-level lines. Other platforms and nested sections need more work.
- `--prune` does not delete whole sections or interfaces.
- The Cisco DevNet always-on sandbox was not used: Cisco now issues per-reservation credentials, which needs a DevNet account.

## Ideas for next steps

- NAPALM or Scrapli driver
- Per-platform templates and a role system (access, distribution)
- Parallel execution across many devices
- Rollback from the latest backup

## License

MIT
