"""Entry point shared by the Windows console and desktop executables."""

import os
from pathlib import Path
import sys


def main() -> int:
    # A GUI process does not inherit console streams. The workbench still logs
    # requests and some of the CLI/library tools write diagnostic messages.
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if stream is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
        elif not stream.isatty():
            stream.reconfigure(encoding="utf-8")

    args = sys.argv[1:]
    if args == ["--version"]:
        version = Path(__file__).with_name("mcmodup-version.txt").read_text(encoding="ascii").strip()
        print(f"MCModUp {version}")
        return 0
    if not args:
        from mcmodup.desktop import launch

        return launch()
    from mcmodup.__main__ import main as cli

    return cli(args)


if __name__ == "__main__":
    raise SystemExit(main())
