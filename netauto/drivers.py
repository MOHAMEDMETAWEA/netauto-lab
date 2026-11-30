"""Device drivers. MockDriver needs no network; NetmikoDriver talks SSH."""
import os
from pathlib import Path

from . import configtools


class BaseDriver:
    def get_running_config(self):
        raise NotImplementedError

    def send_commands(self, commands):
        raise NotImplementedError

    def save(self):
        pass

    def close(self):
        pass


class MockDriver(BaseDriver):
    """An in-memory IOS-like device whose state lives in a file, so CLI runs persist.

    It understands only what this tool sends: top-level lines, "interface X"
    style sections with indented children, and "no <line>". It is a test double,
    not an IOS emulator.
    """

    BASELINE = (
        "hostname {name}\n"
        "ip domain-name old.example.net\n"
        "ntp server 10.0.0.99\n"
        "interface Loopback0\n"
        " description temp\n"
        " ip address 192.0.2.1 255.255.255.255\n"
        "line vty 0 4\n"
        " transport input telnet\n"
    )

    def __init__(self, device, state_dir=".mock"):
        self.device = device
        self.path = Path(state_dir) / f"{device.name}.cfg"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text(self.BASELINE.format(name=device.name))
        self.pairs = configtools.parse(self.path.read_text())

    def get_running_config(self):
        lines = []
        for parent, line in self.pairs:
            lines.append(line if not parent else " " + line)
        return "\n".join(lines) + "\n"

    def send_commands(self, commands):
        parent = ""
        for cmd in commands:
            stripped = cmd.strip()
            if not cmd.startswith(" ") and stripped.split()[0] in ("interface", "line", "router"):
                parent = stripped
                if ("", parent) not in self.pairs:
                    self.pairs.append(("", parent))
                continue
            if stripped.startswith("no "):
                target = stripped[3:]
                self.pairs = [pl for pl in self.pairs
                              if not (pl[0] == parent and pl[1] == target)]
                continue
            if stripped.startswith("exit"):
                parent = ""
                continue
            if not parent:
                # replace a singleton top-level setting with the same keyword(s)
                key = " ".join(stripped.split()[:2]) if stripped.startswith(("ntp server", "ip domain-name")) else stripped.split()[0]
                if stripped.startswith("ntp server"):
                    key = stripped  # several NTP servers are allowed
                if not stripped.startswith("ntp server"):
                    self.pairs = [pl for pl in self.pairs
                                  if not (pl[0] == "" and " ".join(pl[1].split()[:len(key.split())]) == key)]
            else:
                # one value per keyword inside a section (e.g. "description")
                kw = configtools.keyword(stripped)
                if kw in ("description", "transport", "ip address"):
                    self.pairs = [pl for pl in self.pairs
                                  if not (pl[0] == parent and configtools.keyword(pl[1]) == kw)]
            if (parent, stripped) not in self.pairs:
                self._insert(parent, stripped)

    def _insert(self, parent, line):
        if not parent:
            self.pairs.append(("", line))
            return
        idx = max(i for i, pl in enumerate(self.pairs) if pl == ("", parent))
        j = idx + 1
        while j < len(self.pairs) and self.pairs[j][0] == parent:
            j += 1
        self.pairs.insert(j, (parent, line))

    def save(self):
        self.path.write_text(self.get_running_config())


class NetmikoDriver(BaseDriver):
    """Real devices over SSH or telnet. Password comes from NETAUTO_PASSWORD.

    The device type is the Netmiko one (cisco_ios, cisco_ios_telnet, ...).
    A device marked read_only refuses configuration changes.
    """

    def __init__(self, device):
        from netmiko import ConnectHandler  # imported lazily so tests need no SSH
        password = os.environ.get("NETAUTO_PASSWORD")
        if password is None:
            raise RuntimeError("set NETAUTO_PASSWORD to connect with the netmiko driver")
        self.device = device
        params = dict(device_type=device.platform, host=device.host,
                      username=device.username, password=password,
                      timeout=device.timeout, auth_timeout=device.timeout,
                      banner_timeout=device.timeout)
        if device.port:
            params["port"] = device.port
        self.conn = ConnectHandler(**params)

    def get_running_config(self):
        return self.conn.send_command(self.device.config_command,
                                      read_timeout=self.device.timeout)

    def send_commands(self, commands):
        if self.device.read_only:
            raise RuntimeError(f"{self.device.name} is read_only: refusing to send configuration")
        return self.conn.send_config_set(commands)

    def save(self):
        if self.device.read_only:
            raise RuntimeError(f"{self.device.name} is read_only: refusing to save")
        self.conn.save_config()

    def close(self):
        conn = getattr(self, "conn", None)
        if conn is not None:
            conn.disconnect()


class ExecDriver(BaseDriver):
    """Talks to FRR through vtysh run by a local command.

    exec_cmd is the command prefix that ends in vtysh, for example
    "docker exec clab-netauto-r1 vtysh" (containerlab) or
    "lab/local/frr-lab.sh exec r1" (rootless namespace lab). Configuration is sent with
    one vtysh call: -c 'configure terminal' -c <cmd> ... -c end.
    """

    def __init__(self, device):
        import shlex
        if not device.exec_cmd:
            raise RuntimeError(f"{device.name}: exec driver needs exec_cmd")
        self.device = device
        self.prefix = shlex.split(device.exec_cmd.format(name=device.name))

    def _run(self, args):
        import subprocess
        r = subprocess.run(self.prefix + args, capture_output=True, text=True,
                           timeout=self.device.timeout)
        out = r.stdout or ""
        if r.returncode != 0:
            raise RuntimeError(f"{self.device.name}: vtysh failed ({r.returncode}): {((r.stderr or '') + out).strip()[-400:]}")
        # vtysh prints harmless warnings about its own config files on stderr; keep them out of the config text
        self.last_stderr = r.stderr or ""
        return out

    def get_running_config(self):
        return self._run(["-c", "show running-config"])

    def show(self, command):
        return self._run(["-c", command])

    def send_commands(self, commands):
        if self.device.read_only:
            raise RuntimeError(f"{self.device.name} is read_only: refusing to send configuration")
        args = ["-c", "configure terminal"]
        for c in commands:
            args += ["-c", c]
        args += ["-c", "end"]
        out = self._run(args)
        bad = [l for l in (out + self.last_stderr).splitlines()
               if (l.startswith("%") and "configuration file" not in l.lower()) or "Unknown command" in l]
        if bad:
            raise RuntimeError(f"{self.device.name}: device rejected config: {bad[0]}")
        return out

    def save(self):
        if self.device.read_only:
            raise RuntimeError(f"{self.device.name} is read_only: refusing to save")
        self._run(["-c", "write memory"])


def get_driver(device, state_dir=".mock"):
    if device.driver == "mock":
        return MockDriver(device, state_dir)
    if device.driver == "netmiko":
        return NetmikoDriver(device)
    if device.driver == "exec":
        return ExecDriver(device)
    raise ValueError(f"unknown driver {device.driver!r} for {device.name}")
