import shutil
import subprocess
from pathlib import Path
from textwrap import dedent

import pytest

from json2type import Layout, Options, Target, build_types, generate, render
from tests.records import UUIDS, events


def run(records: list[object], options: Options = Options()) -> str:
    return generate(records, options, Target.TYPESCRIPT)


def code(text: str) -> str:
    return dedent(text).lstrip("\n")


def test_record() -> None:
    assert run([{"a": 1, "b": "x", "c": None}, {"a": 2.5, "c": True}]) == code(
        """
        export interface Root {
          a: number;
          b?: "x";
          c: boolean | null;
        }

        export type RootType = Root;
        """
    )


def test_string_formats_become_aliases() -> None:
    records: list[object] = [{"id": UUIDS[0], "at": "2025-09-09T01:59:18Z", "url": "https://x.io"}]

    assert run(records) == code(
        """
        export type Uuid = string;
        export type IsoDateTime = string;
        export type Url = string;

        export interface Root {
          id: Uuid;
          at: IsoDateTime;
          url: Url;
        }

        export type RootType = Root;
        """
    )


def test_inline_records_maps_and_arrays() -> None:
    records: list[object] = [
        {"user": {"name": "a"}, "byId": {UUIDS[0]: [1]}, "tags": ["a", "b"], "none": []}
    ]

    assert run(records) == code(
        """
        export type Uuid = string;

        export interface Root {
          user: {
            name: "a";
          };
          byId: Record<Uuid, number[]>;
          tags: ("a" | "b")[];
          none: never[];
        }

        export type RootType = Root;
        """
    )


def test_keys_that_are_not_identifiers_are_quoted() -> None:
    # Discovery would make this object a map; an empty layout keeps it a record
    type_def = build_types([{"$schema": "s", "content-type": "t", "from": 1}], Layout())

    assert render(type_def, Target.TYPESCRIPT) == code(
        """
        export interface Root {
          $schema: "s";
          "content-type": "t";
          from: number;
        }

        export type RootType = Root;
        """
    )


def test_tagged_union() -> None:
    output = run(list(events()))

    assert output.endswith(
        "export type RootType = FileRendered | InvoicePaid | UserSignedUp;\n"
    )
    assert '  event_type: "invoice_paid";\n' in output


def test_names_avoid_global_types() -> None:
    records: list[object] = [
        {"type": "a" if i % 2 else "b", "a" if i % 2 else "b": i, "date": {"n": i}}
        for i in range(40)
    ]

    output = run(records)

    assert "export interface Date2 {\n  n: number;\n}" in output
    assert output.count("  date: Date2;\n") == 2


@pytest.mark.skipif(shutil.which("deno") is None, reason="needs deno to type-check")
def test_output_type_checks(tmp_path: Path) -> None:
    records: list[object] = [
        *events(),
        {"id": 0, "event_type": "x", "payload": {"byId": {UUIDS[0]: {"k-1": [None]}}}},
    ]
    source = tmp_path / "types.ts"
    source.write_text(run(records))

    result = subprocess.run(
        ["deno", "check", source.name], cwd=tmp_path, capture_output=True, text=True
    )

    assert result.returncode == 0, result.stderr
