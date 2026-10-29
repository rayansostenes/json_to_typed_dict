"""Every target must accept the records it was generated from."""

import json
import shutil
import subprocess
from pathlib import Path
from textwrap import dedent
from typing import Any

import jsonschema
import msgspec
import pydantic
import pytest

from json2type import Target, generate
from tests.records import UUIDS, alternating, events


def tricky_records() -> list[object]:
    """Nested and untagged unions, maps, formats, and keys that are hard to spell."""
    return [
        *events(),
        *(
            {"type": "queue", "operation": "enqueue" if i % 2 else "dequeue", "at": i}
            | ({"content": f"c{i}"} if i % 2 else {})
            for i in range(30)
        ),
        *alternating(
            {"type": "node", "child": {"text": "t", "lang": "en"}},
            {"type": "node", "child": {"url": "https://x.io", "alt": "a"}},
        ),
        *(
            {
                "type": "misc",
                "uuid": UUIDS[i % 2],
                "class": "c",
                "content-type": "t",
                "_private": i,
                "json": None if i % 3 else i,
                "byId": {UUIDS[0]: {"n": i}},
                "path": "/tmp/x",
                "ip": "10.0.0.1",
                "level": i % 3,
                "flags": [],
                "Misc": {"x": i},
            }
            for i in range(30)
        ),
    ]


def namespace(target: Target, records: list[object]) -> dict[str, Any]:
    source = generate(records, target=target)
    result: dict[str, Any] = {}
    exec(compile(source, "<generated>", "exec"), result)
    return result


def test_pydantic_accepts_records() -> None:
    records = tricky_records()
    adapter = pydantic.TypeAdapter[object](namespace(Target.PYDANTIC, records)["RootType"])

    for record in records:
        adapter.validate_python(record)


def test_msgspec_accepts_records() -> None:
    records = tricky_records()
    decoder = msgspec.json.Decoder(namespace(Target.MSGSPEC, records)["RootType"])

    for record in records:
        decoder.decode(json.dumps(record))


def test_json_schema_accepts_records() -> None:
    records = tricky_records()
    schema = json.loads(generate(records, target=Target.JSON_SCHEMA))
    validator: Any = jsonschema.Draft202012Validator(schema)

    for record in records:
        validator.validate(record)


ZOD_CHECK = """
import { RootType } from "./types.ts";
const records = JSON.parse(await Deno.readTextFile("records.json"));
for (const record of records) RootType.parse(record);
"""


@pytest.mark.skipif(shutil.which("deno") is None, reason="needs deno to run zod")
def test_zod_accepts_records(tmp_path: Path) -> None:
    records = tricky_records()
    (tmp_path / "deno.json").write_text('{"imports": {"zod": "npm:zod@4.1.12"}}')
    (tmp_path / "types.ts").write_text(generate(records, target=Target.ZOD))
    (tmp_path / "records.json").write_text(json.dumps(records))
    (tmp_path / "check.ts").write_text(ZOD_CHECK)

    result = subprocess.run(
        ["deno", "run", "--allow-read", "check.ts"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )

    if "error sending request" in result.stderr:
        pytest.skip("cannot download zod")
    assert result.returncode == 0, result.stderr


def code(text: str) -> str:
    return dedent(text).lstrip("\n")


CHAT: list[object] = [
    {"type": "chat", "text": f"t{i}", "from": "x"}
    if i % 2
    else {"type": "embed", "vector": [i]}
    for i in range(20)
]


def test_pydantic_output() -> None:
    assert generate(CHAT, target=Target.PYDANTIC) == code(
        """
        from typing import Annotated, Literal
        from pydantic import BaseModel
        from pydantic import Field


        class Chat(BaseModel):
            type: Literal['chat']
            text: str
            from_: Literal['x'] = Field(alias='from')

        class Embed(BaseModel):
            type: Literal['embed']
            vector: list[int]

        RootType = Annotated[Chat | Embed, Field(discriminator='type')]
        """
    )


def test_msgspec_output() -> None:
    assert generate(CHAT, target=Target.MSGSPEC) == code(
        """
        from typing import Literal
        import msgspec


        class Chat(msgspec.Struct, kw_only=True, tag_field='type', tag='chat'):
            text: str
            from_: Literal['x'] = msgspec.field(name='from')

        class Embed(msgspec.Struct, kw_only=True, tag_field='type', tag='embed'):
            vector: list[int]

        RootType = Chat | Embed
        """
    )


def test_msgspec_merges_variants_it_cannot_tell_apart() -> None:
    records = alternating({"text": "t", "lang": "en"}, {"url": "u", "alt": "a"})

    assert generate(records, target=Target.MSGSPEC).endswith(
        code(
            """
            class Root(msgspec.Struct, kw_only=True):
                text: Literal['t'] | msgspec.UnsetType = msgspec.UNSET
                lang: Literal['en'] | msgspec.UnsetType = msgspec.UNSET
                url: Literal['u'] | msgspec.UnsetType = msgspec.UNSET
                alt: Literal['a'] | msgspec.UnsetType = msgspec.UNSET

            RootType = Root
            """
        )
    )


def test_zod_output() -> None:
    assert generate(CHAT, target=Target.ZOD) == code(
        """
        import { z } from "zod";

        export const Chat = z.object({
          type: z.literal("chat"),
          text: z.string(),
          from: z.literal("x"),
        });
        export type Chat = z.infer<typeof Chat>;

        export const Embed = z.object({
          type: z.literal("embed"),
          vector: z.array(z.number().int()),
        });
        export type Embed = z.infer<typeof Embed>;

        export const RootType = z.discriminatedUnion("type", [Chat, Embed]);
        export type RootType = z.infer<typeof RootType>;
        """
    )


def test_json_schema_output() -> None:
    schema = json.loads(generate([{"id": UUIDS[0], "tags": ["a"]}, {"id": UUIDS[1]}], target=Target.JSON_SCHEMA))

    assert schema == {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {
            "id": {"type": "string", "format": "uuid"},
            "tags": {"type": "array", "items": {"const": "a"}},
        },
        "required": ["id"],
    }
