"""Command-line entry point for rlaif."""

from __future__ import annotations

import argparse

from rlaif import __version__
from rlaif.installer import CLIENTS


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rlaif",
        description="Reinforcement learning from AI feedback (MCP server).",
    )
    parser.add_argument("--version", action="version", version=f"rlaif {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    sub.add_parser("serve", help="start the MCP server over stdio")

    inst = sub.add_parser(
        "install",
        help="register rlaif in supported MCP client configs (omit CLIENT to auto-detect)",
    )
    inst.add_argument(
        "client",
        nargs="?",
        choices=list(CLIENTS),
        default=None,
        help="MCP client to install into (omit to auto-detect)",
    )
    inst.add_argument(
        "--dev-path",
        metavar="PATH",
        default=None,
        help="install a `uv run --directory PATH` entry for a source checkout",
    )
    inst.add_argument(
        "--dry-run",
        action="store_true",
        help="print the resulting config without writing",
    )
    inst.add_argument(
        "--force",
        action="store_true",
        help="overwrite an existing differing rlaif entry",
    )

    uninst = sub.add_parser(
        "uninstall",
        help="remove rlaif from supported MCP client configs (omit CLIENT to auto-detect)",
    )
    uninst.add_argument(
        "client",
        nargs="?",
        choices=list(CLIENTS),
        default=None,
        help="MCP client to remove rlaif from (omit to auto-detect)",
    )
    uninst.add_argument(
        "--dry-run",
        action="store_true",
        help="print the resulting config without writing",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        return 0

    if args.command == "serve":
        from rlaif.server import main as serve_main

        return serve_main()

    if args.command == "install":
        from rlaif.installer import install, install_detected

        if args.client is None:
            return install_detected(dev_path=args.dev_path, dry_run=args.dry_run, force=args.force)
        return install(args.client, dev_path=args.dev_path, dry_run=args.dry_run, force=args.force)

    if args.command == "uninstall":
        from rlaif.installer import uninstall, uninstall_detected

        if args.client is None:
            return uninstall_detected(dry_run=args.dry_run)
        return uninstall(args.client, dry_run=args.dry_run)

    parser.error(f"unknown command: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
