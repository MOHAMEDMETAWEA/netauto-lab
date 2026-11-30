"""Parse hierarchical (IOS / FRR style) config text, compare it and build command lists.

A config is a list of (path, line) pairs. path is "" for top-level lines, or the
parent lines joined with " > " (for example "router bgp 65000 > address-family ipv4 unicast").
"""
import difflib

SECTIONS = ("interface", "line", "router")
SEP = " > "

_IGNORE_EXACT = {"!", "end", "exit", "exit-address-family", "exit-vrf", "exit-vnc",
                 "service integrated-vtysh-config"}
_IGNORE_PREFIXES = ("!", "%", "Configuration file[", "Building configuration", "Current configuration",
                    "frr version", "frr defaults")


def parse(text):
    """Return an ordered list of (path, line)."""
    out, stack = [], []          # stack of (indent, line)
    for raw in text.splitlines():
        s = raw.strip()
        if not s or s in _IGNORE_EXACT or s.startswith(_IGNORE_PREFIXES):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        while stack and stack[-1][0] >= indent:
            stack.pop()
        out.append((SEP.join(t for _, t in stack), s))
        stack.append((indent, s))
    return out


def keyword(line):
    """Setting name used to spot a line that a new line replaces (e.g. 'ip address')."""
    words = line.split()
    return " ".join(words[:2]) if words[0] == "ip" and len(words) > 1 else words[0]


def negate(line):
    if line.startswith("no "):
        return line[3:]
    if line.startswith("description "):
        return "no description"          # FRR and IOS accept this without the text
    return "no " + line


def missing_lines(desired, running):
    """Lines in desired that the device does not have, as (path, line)."""
    have = set(parse(running))
    return [pl for pl in parse(desired) if pl not in have]


def extra_lines(desired, running):
    """Lines on the device that the desired config does not have."""
    want = set(parse(desired))
    return [pl for pl in parse(running) if pl not in want]


def _contexts(*pair_lists):
    ctx = set()
    for pairs in pair_lists:
        for path, line in pairs:
            if path:
                parts = path.split(SEP)
                for i in range(len(parts)):
                    ctx.add(SEP.join(parts[:i + 1]))
            if line.startswith(SECTIONS):
                ctx.add(SEP.join(filter(None, [path, line])))
    return ctx


def to_commands(pairs, contexts=None):
    """Turn (path, line) pairs into a command list, entering and leaving contexts with 'exit'."""
    ctx = contexts if contexts is not None else _contexts(pairs)
    cmds, cur = [], []
    for path, line in pairs:
        want = path.split(SEP) if path else []
        common = 0
        while common < min(len(cur), len(want)) and cur[common] == want[common]:
            common += 1
        cmds += ["exit"] * (len(cur) - common)
        cmds += want[common:]
        cur = list(want)
        if line == (cur[-1] if cur else None) and SEP.join(cur) == SEP.join(filter(None, [path, line])):
            continue
        cmds.append(line)
        if SEP.join(filter(None, [path, line])) in ctx:
            cur.append(line)
    cmds += ["exit"] * len(cur)
    return cmds


def removal_commands(desired, running):
    """Commands that delete device lines absent from desired.

    Top-level plain lines first, then child lines, then whole 'router ...' sections that the
    desired config does not have. Interfaces are never deleted, only their child lines.
    """
    extras = extra_lines(desired, running)
    ctx = _contexts(parse(running))
    gone = {line for path, line in extras if not path and line.startswith("router ")}
    replaced = {(p, "description") for p, l in parse(desired) if p and l.startswith("description ")}
    top, kids, sections = [], [], []
    for path, line in extras:
        full = SEP.join(filter(None, [path, line]))
        if path.split(SEP)[0] in gone:
            continue
        if not path:
            if line in gone:
                sections.append(("", negate(line)))
            elif full in ctx:
                continue                      # interface/line header: keep, children handled
            else:
                top.append(("", negate(line)))
        elif (path, line.split()[0]) not in replaced:   # a new description overwrites the old one
            kids.append((path, negate(line)))
    return (to_commands(top, set()) + to_commands(kids, ctx) + to_commands(sections, set()))


def unified_diff(running, desired, name="device"):
    def fmt(pairs):
        return [f"{p + SEP if p else ''}{l}" for p, l in pairs]
    return "\n".join(difflib.unified_diff(
        sorted(fmt(parse(running))), sorted(fmt(parse(desired))),
        f"{name} (running)", f"{name} (desired)", lineterm="", n=0))
