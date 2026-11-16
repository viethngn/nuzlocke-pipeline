from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pipeline.rom.identify import identify, known_rom_id


def cmd_identify(args: argparse.Namespace) -> int:
    info = identify(Path(args.rom))
    print(f"sha1:      {info.sha1}")
    print(f"size:      {info.size}")
    print(f"title:     {info.title}")
    print(f"code:      {info.game_code}")
    print(f"base:      {info.base_guess}")
    print(f"rom_id:    {known_rom_id(info.sha1) or 'unknown'}")
    return 0


def cmd_discover(args: argparse.Namespace) -> int:
    from pipeline.rom.discover import PENDING_M2, discover

    prof = discover(args.rom_id, layout=args.layout, ask=lambda q: input(q + " > "))
    print(f"wrote profile with {len(prof.symbols)} symbols; deferred: {', '.join(PENDING_M2)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nuz")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("identify", help="identify a ROM by SHA1 and header")
    p.add_argument("rom")
    p.set_defaults(func=cmd_identify)

    p = sub.add_parser("discover", help="guided live RAM discovery; writes the ROM profile")
    p.add_argument("rom_id")
    p.add_argument("--layout", default="expansion", choices=["vanilla", "expansion"])
    p.set_defaults(func=cmd_discover)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
