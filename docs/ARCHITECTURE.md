# Architecture

```
 templates + inventory (git)           GitHub Actions
          |                      PR: lint, tests, dry-run diff on lab
          v                      main: apply, validate, integration tests
   render (Jinja2) ---------+
                            v
   running config <--- driver (exec/vtysh | netmiko | mock) ---> routers (FRR)
          |                            ^
          v                            |
   configtools: parse -> diff -> commands (+ prune)      validate: OSPF, BGP, routes
          |
          v
   service: drift, compliance, push, rollback  <---> SQLite store (snapshots, changes, compliance)
          |
          v
   FastAPI  --->  dashboard (web/index.html)   --->  /metrics  --->  Prometheus  --->  Grafana
```

## How a change flows

1. Edit a template or inventory variable in git.
2. A pull request runs lint and unit tests, and (network workflow) deploys the containerlab FRR topology and posts the dry-run diff to the job summary.
3. On merge to main the workflow applies the change with `--prune`, runs `netauto validate --wait 90`, checks for remaining drift and runs the `lab` integration tests.
4. The API does the same on demand: `POST /devices/{name}/push` is a dry run unless `apply` is true. Applied changes store the before and after snapshots. `POST /changes/{id}/rollback` pushes the before snapshot back.

## Config engine

`parse()` turns indented config into `(path, line)` pairs, where the path is the chain of parent lines, e.g. `router bgp 65000 > address-family ipv4 unicast`. `!`, `exit` and `exit-address-family` are ignored. `to_commands()` enters and leaves contexts with `exit`. `removal_commands()` negates extra lines, removes whole `router` sections that are not desired, and does not negate a `description` that a new one overwrites. FRR rejects `no description <text>`, so the bare `no description` is sent. That was found by running the demo on the real routers.

## Transports

The exec driver runs `<exec_cmd> -c 'configure terminal' -c ... -c end` as one vtysh call and fails on any `%` or `Unknown command` line from the router. `exec_cmd` is `lab/local/frr-lab.sh exec {name}` for the namespace lab and `docker exec clab-netauto-{name} vtysh` for containerlab.

## Rootless lab

`lab/local/frr-lab.sh` pulls the FRR 10.4.5 image layers from quay.io (anonymous token), unpacks them without Docker, creates a user + mount namespace, one network + UTS namespace per router, veth pairs between them, and starts zebra, mgmtd, ospfd and bgpd per router in a chroot with separate path spaces (`-N`). It needs unprivileged user namespaces and about 150 MB of RAM for three routers.
