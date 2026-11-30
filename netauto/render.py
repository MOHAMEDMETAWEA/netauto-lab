"""Render the desired config for a device from a Jinja2 template."""
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined


def render_config(device, template_dir="templates", template="ios_base.j2"):
    env = Environment(
        loader=FileSystemLoader(str(Path(template_dir))),
        undefined=StrictUndefined,   # a missing variable is an error, not a blank line
        trim_blocks=True,
        lstrip_blocks=True,
    )
    text = env.get_template(template).render(name=device.name, **device.vars)
    return "\n".join(l.rstrip() for l in text.splitlines() if l.strip()) + "\n"
