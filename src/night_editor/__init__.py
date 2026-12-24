"""Night Editor: an MCP server that works on your video channel and asks you before every change."""

import sys

__version__ = "0.2.0"

# Parts of libraries that have a known hole and that nothing here needs. They cannot be loaded any more, not even by
# another library in the same program: an `import` of them fails. This stands here because it has to come first.
WALLED_OFF = (
    "PIL.ImageMath",  # CVE-2026-137940: a crafted picture can crash the program (Pillow up to 13.0.0)
    "PIL._imagingmath",  # the same, where it is really calculated
)
for _name in WALLED_OFF:
    sys.modules[_name] = None  # type: ignore[assignment]  # Python's own way to say "there is no such module"
