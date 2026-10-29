import io
import json
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor

import pytest

from json2type import Target, build_types, discover_layout, render
from json2type.jsonl import OFFSET_INTERVAL, JsonlFile
from json2type.parallel import Workers
from tests.test_render_targets import tricky_records


class Parts:
    """Records that split into `size`-record parts."""

    def __init__(self, records: list[object], size: int) -> None:
        self.records = records
        self.size = size

    def __iter__(self) -> Iterator[object]:
        return iter(self.records)

    def partitions(self, count: int) -> Sequence[list[object]]:
        return [self.records[i : i + self.size] for i in range(0, len(self.records), self.size)]


@pytest.mark.parametrize("size", [1, 7, 50])
def test_parts_give_the_same_result_as_the_whole(size: int) -> None:
    records = tricky_records()
    with ThreadPoolExecutor(4) as executor:
        workers = Workers(executor, 4)
        layout = discover_layout(Parts(records, size), workers=workers)
        type_def = build_types(Parts(records, size), layout, workers=workers)

    assert layout == discover_layout(records)
    for target in Target:
        assert render(type_def, target) == render(build_types(records, layout), target)


def jsonl(lines: list[str]) -> JsonlFile:
    return JsonlFile(io.BytesIO("".join(f"{line}\n" for line in lines).encode()), io.StringIO())


def test_partitions_hold_every_line_once_in_order() -> None:
    lines = [json.dumps({"n": i}) for i in range(5 * OFFSET_INTERVAL + 3)]
    with jsonl(lines) as records:
        parts = records.partitions(3)

        assert len(parts) == 2  # at least two offset intervals each
        assert [r for part in parts for r in part] == [{"n": i} for i in range(len(lines))]
        assert list(records) == [{"n": i} for i in range(len(lines))]


def test_sample_spreads_evenly() -> None:
    with jsonl([str(i) for i in range(100)]) as records:
        assert list(records.sampled(4)) == [24, 49, 74, 99]
        assert len(list(records.sampled(1000))) == 100


def test_invalid_lines_are_reported_while_spooling_and_skipped() -> None:
    errors = io.StringIO()
    with JsonlFile(io.BytesIO(b'{"a": 1}\nnope\n\n{"a": 2}\n'), errors) as records:
        assert list(records) == [{"a": 1}, {"a": 2}]
        assert list(records) == [{"a": 1}, {"a": 2}]
    assert errors.getvalue() == "Invalid JSON on line 2: nope\n"


def test_numbers_orjson_cannot_read_are_read() -> None:
    with jsonl(['{"big": 123456789012345678901234567890}']) as records:
        assert list(records) == [{"big": 123456789012345678901234567890}]
