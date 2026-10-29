"""JSONL spooled to a file, read whole, sampled, or in chunks by other processes."""

import copy
import json
import os
import re
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from typing import IO, Self, TextIO

# orjson reads ints beyond 64 bits as floats
LONG_NUMBER = re.compile(rb"\d{19}")

try:
    import orjson

    def parse(line: bytes) -> object:
        if LONG_NUMBER.search(line):
            return json.loads(line)
        try:
            return orjson.loads(line)
        except orjson.JSONDecodeError:
            # NaN, Infinity...: the stdlib reads more than orjson
            return json.loads(line)

except ImportError:  # pragma: no cover - depends on the environment

    def parse(line: bytes) -> object:
        return json.loads(line)


# Line offsets are kept for every this many lines: where chunks may start
OFFSET_INTERVAL = 1024
MIN_LINES_PER_CHUNK = 2 * OFFSET_INTERVAL


@dataclass(frozen=True)
class Sample:
    """`size` lines evenly spread over `total`."""

    size: int
    total: int

    def __contains__(self, number: int) -> bool:
        return (number * self.size) // self.total != ((number - 1) * self.size) // self.total


@dataclass(frozen=True)
class JsonlChunk:
    """Records of lines [first_line, ...) between two offsets; picklable."""

    path: str
    start: int
    end: int
    first_line: int
    sample: Sample | None = None

    def __iter__(self) -> Iterator[object]:
        with open(self.path, "rb") as file:
            file.seek(self.start)
            offset = self.start
            for number, line in enumerate(file, start=self.first_line):
                if offset >= self.end:
                    return
                offset += len(line)
                if self.sample is None or number in self.sample:
                    try:
                        yield parse(line)
                    except ValueError:
                        pass  # Reported when spooled


class JsonlFile:
    """Re-iterable records of JSONL read once from `source`; invalid lines are
    reported to `errors` while spooling, then skipped."""

    def __init__(self, source: IO[bytes], errors: TextIO) -> None:
        self.spool = tempfile.NamedTemporaryFile("wb", suffix=".jsonl", delete=False)
        self.offsets = [0]
        self.lines = 0
        self.size = 0
        self.sample: Sample | None = None
        with self.spool:
            for line in source:
                self.lines += 1
                self.size += len(line)
                self.spool.write(line)
                if self.lines % OFFSET_INTERVAL == 0:
                    self.offsets.append(self.size)
                if line.strip():
                    try:
                        parse(line)
                    except ValueError:
                        text = line.decode(errors="replace").rstrip()
                        print(f"Invalid JSON on line {self.lines}: {text}", file=errors)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        os.unlink(self.spool.name)

    def __len__(self) -> int:
        return self.lines

    def __iter__(self) -> Iterator[object]:
        return iter(self._chunk(0, len(self.offsets)))

    def sampled(self, size: int) -> JsonlFile:
        """A view of `size` lines evenly spread over the file (all if fewer)."""
        view = copy.copy(self)
        view.sample = Sample(size, self.lines) if 0 < size < self.lines else None
        return view

    def partitions(self, count: int) -> list[JsonlChunk]:
        """Up to `count` chunks of whole lines, of at least a few thousand lines."""
        count = max(1, min(count, self.lines // MIN_LINES_PER_CHUNK))
        bounds = [len(self.offsets) * i // count for i in range(count + 1)]
        return [self._chunk(a, b) for a, b in zip(bounds, bounds[1:])]

    def _chunk(self, first: int, last: int) -> JsonlChunk:
        """Lines from offset index `first` up to, excluding, offset index `last`."""
        end = self.offsets[last] if last < len(self.offsets) else self.size
        return JsonlChunk(
            self.spool.name,
            self.offsets[first],
            end,
            first * OFFSET_INTERVAL + 1,
            self.sample,
        )

