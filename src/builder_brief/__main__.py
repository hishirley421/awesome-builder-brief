"""Module entrypoint for `python3 -m builder_brief`."""

from __future__ import annotations

import sys

from builder_brief.cli import main

if __name__ == "__main__":
    sys.exit(main())
