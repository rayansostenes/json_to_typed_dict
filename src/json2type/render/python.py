import keyword
import typing
from collections.abc import Sequence

from json2type.formats import ALL_FORMATS, Format
from json2type.layout import TagValue
from json2type.model import TypeEnum
from json2type.render.base import Body, Field, Renderer

TYPING_NAMES = frozenset(dir(typing))

PRIMITIVES = {
    TypeEnum.STRING: "str",
    TypeEnum.INT: "int",
    TypeEnum.FLOAT: "float",
    TypeEnum.BOOL: "bool",
    TypeEnum.NONE: "None",
}


class PythonRenderer(Renderer):
    """TypedDicts; inline ones use PEP 764 through typing_extensions."""

    def __init__(self, comments: bool = False) -> None:
        super().__init__(comments)
        self.typing_names = set[str]()

    def _typing(self, name: str) -> str:
        self.typing_names.add(name)
        return name

    def primitive(self, type: TypeEnum) -> str:
        return PRIMITIVES[type]

    def literals(self, values: Sequence[TagValue]) -> str:
        return f"{self._typing('Literal')}[{', '.join(map(repr, values))}]"

    def format_type(self, fmt: Format) -> str:
        return fmt.annotation

    def map_type(self, keys: str, values: str) -> str:
        return f"dict[{keys}, {values}]"

    def array_type(self, items: str, items_are_union: bool) -> str:
        return f"list[{items}]"

    def union(self, items: Sequence[str]) -> str:
        return " | ".join(items)

    def never(self) -> str:
        return self._typing("Never")

    def empty_object(self) -> str:
        return f"dict[str, {self._typing('Any')}]"

    def record_name(self, base: str) -> str:
        base = base or "Root"
        if base[0].isdigit():
            base = f"_{base}"
        if f"{base}Dict" in TYPING_NAMES:
            base = f"{base}2"
        return f"{base}Dict"

    def _field_type(self, field: Field) -> str:
        if field.required:
            return field.type
        return f"{self._typing('NotRequired')}[{field.type}]"

    @staticmethod
    def _trailing_comment(field: Field) -> str:
        return f"  # {field.comment}" if field.comment else ""

    def declaration(self, name: str, body: Body) -> str:
        typed_dict = self._typing("TypedDict")
        if all(f.key.isidentifier() and not keyword.iskeyword(f.key) for f in body):
            lines = [f"class {name}({typed_dict}):"]
            lines.extend(
                f"    {f.key}: {self._field_type(f)}{self._trailing_comment(f)}" for f in body
            )
        else:
            lines = [f"{name} = {typed_dict}({name!r}, {{"]
            lines.extend(
                f"    {f.key!r}: {self._field_type(f)},{self._trailing_comment(f)}" for f in body
            )
            lines.append("})")
        return "\n".join(lines)

    def inline_record(self, body: Body, indent: str) -> str:
        fields = "".join(
            f"\n{indent}    {f.key!r}: {self._field_type(f)},{self._trailing_comment(f)}"
            for f in body
        )
        return f"{self._typing('TypedDict')}[{{{fields}\n{indent}}}]"

    def module(self, declarations: dict[str, str], root: str) -> str:
        lines = [*self._imports(), ""]
        lines += [
            fmt.declaration for fmt in ALL_FORMATS if fmt in self.formats and not fmt.module
        ]
        for declaration in declarations.values():
            lines += ["", declaration]
        lines += ["", f"RootType = {root}"]
        return "\n".join(lines) + "\n"

    def _imports(self) -> list[str]:
        formats = [fmt for fmt in ALL_FORMATS if fmt in self.formats]
        typing_names = set(self.typing_names)
        if any(not fmt.module for fmt in formats):
            typing_names.add("NewType")
        if self.inlined:
            # PEP 764 inline TypedDict: not in stdlib typing yet (checked on 3.15)
            typing_names.discard("TypedDict")
        lines = [
            f"import {module}"
            for module in sorted({fmt.module for fmt in formats if fmt.module})
        ]
        if typing_names:
            lines.append(f"from typing import {', '.join(sorted(typing_names))}")
        if self.inlined:
            lines.append("from typing_extensions import TypedDict")
        return lines
