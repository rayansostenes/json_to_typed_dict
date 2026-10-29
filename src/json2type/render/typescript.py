import json
import re
from collections.abc import Sequence

from json2type.formats import StringFormat
from json2type.model import TypeEnum
from json2type.render.base import Body, Field, Renderer

JS_IDENTIFIER = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")

PRIMITIVES = {
    TypeEnum.STRING: "string",
    TypeEnum.INT: "number",
    TypeEnum.FLOAT: "number",
    TypeEnum.BOOL: "boolean",
    TypeEnum.NONE: "null",
}

# JSON carries these as strings; aliases keep the intent visible
FORMAT_ALIASES = {
    StringFormat.UUID: "Uuid",
    StringFormat.DATETIME: "IsoDateTime",
    StringFormat.URL: "Url",
    StringFormat.PATH: "FilePath",
    StringFormat.HASH: "Hash",
}

# Global types an interface must not shadow
RESERVED_NAMES = frozenset(
    {
        "Array",
        "Boolean",
        "Date",
        "Error",
        "Function",
        "Map",
        "Number",
        "Object",
        "Omit",
        "Partial",
        "Pick",
        "Promise",
        "Readonly",
        "Record",
        "RegExp",
        "Required",
        "RootType",
        "Set",
        "String",
        "Symbol",
        *FORMAT_ALIASES.values(),
    }
)


class TypeScriptRenderer(Renderer):
    """Exported interfaces and type aliases."""

    def primitive(self, type: TypeEnum) -> str:
        return PRIMITIVES[type]

    def string_literals(self, values: Sequence[str]) -> str:
        return " | ".join(map(json.dumps, values))

    def format_type(self, fmt: StringFormat) -> str:
        return FORMAT_ALIASES[fmt]

    def map_type(self, keys: str, values: str) -> str:
        return f"Record<{keys}, {values}>"

    def array_type(self, items: str, items_are_union: bool) -> str:
        return f"({items})[]" if items_are_union else f"{items}[]"

    def union(self, items: Sequence[str]) -> str:
        return " | ".join(items)

    def never(self) -> str:
        return "never"

    def empty_object(self) -> str:
        return "Record<string, unknown>"

    def record_name(self, base: str) -> str:
        base = base or "Root"
        if base[0].isdigit():
            base = f"_{base}"
        if base in RESERVED_NAMES:
            base = f"{base}2"
        return base

    @staticmethod
    def _field(field: Field) -> str:
        key = field.key if JS_IDENTIFIER.fullmatch(field.key) else json.dumps(field.key)
        return f"{key}{'' if field.required else '?'}: {field.type};"

    def declaration(self, name: str, body: Body) -> str:
        fields = "".join(f"  {self._field(f)}\n" for f in body)
        return f"export interface {name} {{\n{fields}}}"

    def inline_record(self, body: Body, indent: str) -> str:
        fields = "".join(f"\n{indent}  {self._field(f)}" for f in body)
        return f"{{{fields}\n{indent}}}"

    def module(self, declarations: Sequence[str], root: str) -> str:
        lines = [
            f"export type {FORMAT_ALIASES[fmt]} = string;"
            for fmt in StringFormat
            if fmt in self.formats
        ]
        for declaration in declarations:
            if lines:
                lines.append("")
            lines.append(declaration)
        if lines:
            lines.append("")
        lines.append(f"export type RootType = {root};")
        return "\n".join(lines) + "\n"
