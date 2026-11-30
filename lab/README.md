# Practice lab

The tool's tests use a mock device. To try the Netmiko driver you need a device that speaks SSH. Free options:

1. **Cisco DevNet Sandbox** (https://devnetsandbox.cisco.com). Reservable and always-on labs with public SSH. Check each sandbox page for the current host and credentials.
2. **GNS3 or EVE-NG Community** running a Cisco IOSv or CSR image you are licensed to use. Give the router a management interface on a host-only network, enable SSH (below), and put its IP in `inventory/devices.yml`.
3. **Containerlab** with a vendor image you can pull. Netmiko supports many platforms, so set `platform:` in the inventory to the matching Netmiko device type.

## Minimal IOS bootstrap (so SSH works)

```
hostname r1
ip domain-name lab.example.net
crypto key generate rsa modulus 2048
username admin privilege 15 secret CHANGE_ME
ip ssh version 2
line vty 0 4
 login local
 transport input ssh
interface GigabitEthernet0/0
 ip address 192.0.2.11 255.255.255.0
 no shutdown
```

## Suggested exercise

1. `netauto backup -d r1` before any change.
2. `netauto diff -d r1` and read the drift.
3. `netauto push -d r1` (dry run), then `--apply`.
4. `netauto audit -d r1` should pass.
5. Break something by hand, run `diff` again and see it flagged.

## Public lab that was actually used

`lab/routeviews/` targets the public, anonymous, read-only RouteViews Cisco IOS XE router. Run it with:

```bash
NETAUTO_PASSWORD=rviews netauto diff -i lab/routeviews/devices.yml -t templates
NETAUTO_PASSWORD=rviews netauto audit -i lab/routeviews/devices.yml -t templates -r lab/routeviews/compliance.yml
```

Be polite: RouteViews rate-limits telnet logins. Never try to push to it; the inventory marks it `read_only`.

Status: the RouteViews run was done end to end (see the main README). The GNS3/EVE-NG/containerlab and DevNet steps above have not been run by the author.
