import argparse
import dataclasses
import json
import shutil
import sys
import tempfile
from collections.abc import Callable, Iterable, Iterator
from typing import IO, TextIO, cast

from json2type.layout import discover_layout
from json2type.model import build_types
from json2type.options import Options
from json2type.render import Target, render

PROGRESS_INTERVAL = 1000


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


def parse_args(argv: list[str] | None = None) -> Arguments:
    parser = build_parser()
    args = vars(parser.parse_args(argv))
    extra = {name: args.pop(name) for name in ("target", "comments", "explain")}
    try:
        return Arguments(Options(**args), **extra)
    except ValueError as error:
        parser.error(str(error))


class JsonlFile:
    """Re-iterable records of a JSONL file; invalid lines are reported once."""

    def __init__(self, file: IO[str], errors: TextIO) -> None:
        self.file = file
        self.errors = errors
        self.reported = set[int]()

    def __iter__(self) -> Iterator[object]:
        self.file.seek(0)
        for number, line in enumerate(self.file, start=1):
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                if number not in self.reported:
                    self.reported.add(number)
                    print(f"Invalid JSON on line {number}: {line}", file=self.errors)


def with_progress(records: Iterable[object], errors: TextIO) -> Iterator[object]:
    for i, record in enumerate(records, start=1):
        if i % PROGRESS_INTERVAL == 0:
            print("Processing line:", i, file=errors, end="\r")
        yield record


def print_to_stderr(line: str) -> None:
    print(line, file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    with tempfile.TemporaryFile("w+") as spool:
        shutil.copyfileobj(sys.stdin, spool)
        records = JsonlFile(spool, sys.stderr)
        layout = discover_layout(
            records, args.options, print_to_stderr if args.explain else None
        )
        type_def = build_types(with_progress(records, sys.stderr), layout, args.options)
    sys.stdout.write(render(type_def, args.target, args.comments))
    return 0
