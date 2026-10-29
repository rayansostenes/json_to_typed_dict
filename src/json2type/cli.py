import argparse
import dataclasses
import os
import sys
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from typing import cast

from json2type.jsonl import JsonlFile
from json2type.layout import discover_layout
from json2type.model import build_types
from json2type.options import Options
from json2type.parallel import Workers
from json2type.render import Target, render


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="json2type",
        description="Infer type definitions from JSONL read on stdin.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--target",
        type=Target,
        choices=list(Target),
        default=Target.PYTHON,
        help="language of the generated types",
    )
    parser.add_argument(
        "--comments",
        action="store_true",
        help="annotate fields with how often they appear and sample values",
    )
    parser.add_argument(
        "--explain",
        action="store_true",
        help="print the discovery decisions and their scores to stderr",
    )
    parser.add_argument(
        "--discovery-sample",
        type=int,
        default=0,
        metavar="LINES",
        help="find unions and maps in this many lines, evenly spread (0: all); "
        "types are still built from every line",
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=os.cpu_count() or 1,
        metavar="N",
        help="processes reading the input, for inputs of a few thousand lines",
    )
    for option in dataclasses.fields(Options):
        convert = cast(Callable[[str], object], type(option.default))
        flag = f"--{option.name.replace('_', '-')}"
        if isinstance(option.default, bool):
            parser.add_argument(
                flag,
                action=argparse.BooleanOptionalAction,
                default=option.default,
                help=option.metadata["help"],
            )
        else:
            parser.add_argument(
                flag,
                type=convert,
                default=option.default,
                metavar=type(option.default).__name__.upper(),
                help=option.metadata["help"],
            )
    return parser


@dataclasses.dataclass(frozen=True)
class Arguments:
    options: Options
    target: Target = Target.PYTHON
    comments: bool = False
    explain: bool = False
    discovery_sample: int = 0
    jobs: int = 1


def parse_args(argv: list[str] | None = None) -> Arguments:
    parser = build_parser()
    args = vars(parser.parse_args(argv))
    extra = {
        field.name: args.pop(field.name)
        for field in dataclasses.fields(Arguments)
        if field.name != "options"
    }
    try:
        return Arguments(Options(**args), **extra)
    except ValueError as error:
        parser.error(str(error))


def print_to_stderr(line: str) -> None:
    print(line, file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    with (
        JsonlFile(sys.stdin.buffer, sys.stderr) as records,
        ProcessPoolExecutor(args.jobs) as executor,
    ):
        workers = Workers(executor, args.jobs) if args.jobs > 1 else None
        layout = discover_layout(
            records.sampled(args.discovery_sample),
            args.options,
            print_to_stderr if args.explain else None,
            workers,
        )
        type_def = build_types(records, layout, args.options, workers)
    sys.stdout.write(render(type_def, args.target, args.comments))
    return 0
