from textwrap import dedent

from json2type import Options, generate


def run(
    records: list[object], options: Options = Options(), comments: bool = False
) -> str:
    """Generate the source and check that it runs."""
    source = generate(records, options, comments=comments)
    exec(compile(source, "<generated>", "exec"), {})
    return source


def code(text: str) -> str:
    return dedent(text).lstrip("\n")


def test_record() -> None:
    assert run([{"a": 1, "b": "x"}, {"a": 2.5}]) == code(
        """
        from typing import Literal, NotRequired, TypedDict


        class RootDict(TypedDict):
            a: float
            b: NotRequired[Literal['x']]

        RootType = RootDict
        """
    )


def test_string_formats_import_their_types() -> None:
    records: list[object] = [
        {
            "id": "1eb82428-961f-4f9a-8f3d-00dab617a111",
            "at": "2025-09-09T01:59:18Z",
            "url": "https://x.io",
            "fileHash": "d41d8cd98f00b204e9800998ecf8427e",
        }
    ]

    assert run(records) == code(
        """
        import datetime
        import uuid
        from typing import NewType, TypedDict

        UrlStr = NewType('UrlStr', str)
        HashStr = NewType('HashStr', str)

        class RootDict(TypedDict):
            id: uuid.UUID
            at: datetime.datetime
            url: UrlStr
            fileHash: HashStr

        RootType = RootDict
        """
    )


def test_literal_options() -> None:
    records: list[object] = [{"title": "Hello world"}]

    assert "title: str\n" in run(records)
    assert "title: Literal['Hello world']\n" in run(
        records, Options(literals_can_contain_spaces=True)
    )


def test_typed_dict_used_once_is_inlined() -> None:
    assert run([{"user": {"name": "a"}}]) == code(
        """
        from typing import Literal
        from typing_extensions import TypedDict


        class RootDict(TypedDict):
            user: TypedDict[{
                'name': Literal['a'],
            }]

        RootType = RootDict
        """
    )


def test_tagged_union_shares_identical_fields() -> None:
    records: list[object] = [
        {"type": "chat", "text": f"t{i}", "usage": {"tokens": i}}
        if i % 2
        else {"type": "embed", "vector": [i], "usage": {"tokens": i}}
        for i in range(40)
    ]

    assert run(records) == code(
        """
        from typing import Literal, TypedDict


        class UsageDict(TypedDict):
            tokens: int

        class ChatDict(TypedDict):
            type: Literal['chat']
            text: str
            usage: UsageDict

        class EmbedDict(TypedDict):
            type: Literal['embed']
            vector: list[int]
            usage: UsageDict

        RootType = ChatDict | EmbedDict
        """
    )


def test_maps() -> None:
    assert run([{"models": {"claude-opus-5-5": 1}}, {"models": {}}]) == code(
        """
        from typing import TypedDict


        class RootDict(TypedDict):
            models: dict[str, int]

        RootType = RootDict
        """
    )


def test_keys_that_are_not_identifiers_use_functional_syntax() -> None:
    assert run([{"$schema": "https://x.io/schema", "from": 1}]) == code(
        """
        from typing import NewType, TypedDict

        UrlStr = NewType('UrlStr', str)

        RootDict = TypedDict('RootDict', {
            '$schema': UrlStr,
            'from': int,
        })

        RootType = RootDict
        """
    )


def test_class_names_avoid_typing_names() -> None:
    # A `typed` field shared by two variants would be named TypedDict
    records: list[object] = [
        {"type": "a" if i % 2 else "b", "a" if i % 2 else "b": i, "typed": {"n": i}}
        for i in range(40)
    ]

    source = run(records)

    assert "class Typed2Dict(TypedDict):\n    n: int\n" in source
    assert source.count("    typed: Typed2Dict\n") == 2


def test_union_puts_none_last() -> None:
    assert "    n: int | Literal['a'] | None\n" in run([{"n": None}, {"n": 1}, {"n": "a"}])


def test_new_formats_import_their_types() -> None:
    records: list[object] = [
        {"day": "2026-09-01", "ip": "10.0.0.1", "version": "1.2.3", "createdAt": 1761782400}
    ]

    assert run(records) == code(
        """
        import datetime
        import ipaddress
        from typing import NewType, TypedDict

        SemVerStr = NewType('SemVerStr', str)
        EpochSeconds = NewType('EpochSeconds', float)

        class RootDict(TypedDict):
            day: datetime.date
            ip: ipaddress.IPv4Address
            version: SemVerStr
            createdAt: EpochSeconds

        RootType = RootDict
        """
    )


def test_int_literals_are_sorted() -> None:
    assert "    level: Literal[1, 2, 3]\n" in run([{"level": 3 - i % 3} for i in range(30)])


def test_untagged_union() -> None:
    records: list[object] = [
        {"text": f"t{i}", "lang": "en"} if i % 2 else {"url": f"u{i}", "alt": "a"}
        for i in range(20)
    ]

    assert run(records).endswith("RootType = TextDict | UrlDict\n")


def test_identical_records_share_a_declaration_across_fields() -> None:
    point = {"x": 1, "y": 2}

    source = run([{"start": point, "end": point}])

    assert "class StartDict(TypedDict):\n    x: int\n    y: int\n" in source
    assert "    start: StartDict\n    end: StartDict\n" in source


def test_names_are_short_and_singular_for_items() -> None:
    entry = {"tokens": 1, "cost": 1.5}

    source = run([{"message": {"entries": [entry], "archived": [entry]}}])

    assert "class EntryDict(TypedDict):" in source
    assert "        'entries': list[EntryDict],\n" in source


def test_root_variants_get_the_short_names_first() -> None:
    # The nested `mode` records would otherwise take ModeDict from the root variant
    records: list[object] = [
        {"type": "mode", "on": i}
        if i % 2
        else {"type": "user", "mode": {"x": i, "y": i}, "previous": {"x": i, "y": i}}
        for i in range(20)
    ]

    source = run(records)

    assert source.endswith("RootType = ModeDict | UserDict\n")
    assert "    mode: UserModeDict\n    previous: UserModeDict\n" in source


def test_comments() -> None:
    records: list[object] = [{"name": "Ada Lovelace", "age": 36}, {"name": "Alan Turing", "age": 41, "nick": 1}]

    source = run(records, comments=True)

    assert "    name: str  # e.g. \"Ada Lovelace\"\n" in source
    assert "    age: int  # 36 to 41\n" in source
    assert "    nick: NotRequired[int]  # in 50%\n" in source
