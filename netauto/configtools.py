"""Parse IOS-style config text and compare it."""
import difflib

SECTIONS = ("interface", "line", "router")
_IGNORE_PREFIXES = ("!", "Building configuration", "Current configuration")


def parse(text):
    """Return an ordered list of (parent, line). parent is "" for top-level lines."""
    out, parent = [], ""
    for raw in text.splitlines():
        if not raw.strip() or raw.strip().startswith(_IGNORE_PREFIXES) or raw.strip() == "end":
            continue
        if raw.startswith(" "):
            out.append((parent, raw.strip()))
        else:
            parent = raw.strip()
            out.append(("", parent))
    return out


def missing_lines(desired, running):
    """Lines in desired that the device does not have, as a list of (parent, line)."""
    have = set(parse(running))
    return [pl for pl in parse(desired) if pl not in have]


def extra_lines(desired, running):
    """Lines on the device that the desired config does not have."""
    want = set(parse(desired))
    return [pl for pl in parse(running) if pl not in want]


def keyword(line):
    """Setting name used to spot a line that a new line replaces (e.g. 'ip address')."""
    words = line.split()
    return " ".join(words[:2]) if words[0] == "ip" and len(words) > 1 else words[0]


def to_commands(pairs):
    """Turn (parent, line) pairs into a command list suitable for send_config_set."""
    cmds, current = [], None
    for parent, line in pairs:
        if parent:
            if parent != current:
                cmds.append(parent)
                current = parent
            cmds.append(line)
        elif line.startswith(SECTIONS):
            if line != current:
                cmds.append(line)
            current = line
        else:
            cmds.append(line)
            current = None
    return cmds


def removal_commands(desired, running):
    """Commands that delete device lines absent from desired.

    Top-level removals come first (global mode). A child line is skipped when a
    desired line for the same parent uses the same keyword, because the new line
    replaces it. Sections themselves are never deleted.
    """
    want = parse(desired)
    replaced = {(p, keyword(l)) for p, l in want if p}
    cmds, children = [], []
    for parent, line in extra_lines(desired, running):
        if parent:
            if (parent, keyword(line)) not in replaced:
                children.append((parent, f"no {line}"))
        elif not line.startswith(SECTIONS):
            cmds.append(f"no {line}")
    return cmds + to_commands(children)


def unified_diff(running, desired, name="device"):
    a = [f"{p + ' | ' if p else ''}{l}" for p, l in parse(running)]
    b = [f"{p + ' | ' if p else ''}{l}" for p, l in parse(desired)]
    return "\n".join(difflib.unified_diff(
        sorted(a), sorted(b), f"{name} (running)", f"{name} (desired)", lineterm="", n=0))
