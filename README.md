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
tests/          pytest suite (13 tests)
lab/            how to build a practice lab
demo/           demo script and captured output
```

## Honest limits

- The mock device is a test double that understands only the commands this tool sends. It is not an IOS emulator.
- The Netmiko driver has unit-test coverage only for its password check. It has not been run against a real device in this repo's CI. Try it in a lab first (see `lab/README.md`).
- The template and parser cover IOS-style `interface`, `line` and `router` sections, plus top-level lines. Other platforms and nested sections need more work.
- `--prune` does not delete whole sections or interfaces.

## Ideas for next steps

- NAPALM or Scrapli driver
- Per-platform templates and a role system (access, distribution)
- Parallel execution across many devices
- Rollback from the latest backup

## License

MIT
