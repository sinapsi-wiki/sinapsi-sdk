"""Command line: write AGENTS.md or the skills of a space to disk.

    python -m sinapsi agents-md --space my-team            # writes ./AGENTS.md
    python -m sinapsi skills --space my-team --dir .claude/skills

The token comes from SINAPSI_TOKEN, as for the client.
"""
from __future__ import annotations

import argparse
import sys

from . import Sinapsi
from .errors import SinapsiError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m sinapsi", description="Download AGENTS.md or skills from a Sinapsi space.")
    sub = parser.add_subparsers(dest="command", required=True)
    a = sub.add_parser("agents-md", help="write AGENTS.md from a page of the space")
    a.add_argument("--space", required=True)
    a.add_argument("--page", default="agents")
    a.add_argument("--out", default="AGENTS.md")
    s = sub.add_parser("skills", help="write every skill of the space into a folder")
    s.add_argument("--space", required=True)
    s.add_argument("--dir", required=True, help="for example .claude/skills")
    args = parser.parse_args(argv)
    try:
        with Sinapsi(space=args.space) as client:
            if args.command == "agents-md":
                print(client.pull_agents_md(args.out, page=args.page))
            else:
                for path in client.pull_skills(args.dir):
                    print(path)
    except SinapsiError as exc:
        print(f"sinapsi: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
