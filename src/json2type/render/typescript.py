import json
import re
from collections.abc import Sequence

from json2type.formats import ALL_FORMATS, Format, NumberFormat, StringFormat
from json2type.layout import TagValue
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
FORMAT_ALIASES: dict[Format, str] = {
    StringFormat.UUID: "Uuid",
    StringFormat.DATETIME: "IsoDateTime",
    StringFormat.DATE: "IsoDate",
    StringFormat.URL: "Url",
    StringFormat.EMAIL: "Email",
    StringFormat.IPV4: "IPv4Address",
    StringFormat.IPV6: "IPv6Address",
    StringFormat.PATH: "FilePath",
    StringFormat.HASH: "Hash",
    StringFormat.SEMVER: "SemVer",
    StringFormat.DURATION: "IsoDuration",
    StringFormat.NUMERIC: "NumericString",
    NumberFormat.EPOCH_SECONDS: "EpochSeconds",
    NumberFormat.EPOCH_MILLIS: "EpochMillis",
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

    def literals(self, values: Sequence[TagValue]) -> str:
        return " | ".join(map(json.dumps, values))

    def format_type(self, fmt: Format) -> str:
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
    def _field(field: Field, indent: str) -> str:
        key = field.key if JS_IDENTIFIER.fullmatch(field.key) else json.dumps(field.key)
        doc = f"{indent}/** {field.comment} */\n" if field.comment else ""
        return f"{doc}{indent}{key}{'' if field.required else '?'}: {field.type};"

    def declaration(self, name: str, body: Body) -> str:
        fields = "".join(f"{self._field(f, '  ')}\n" for f in body)
        return f"export interface {name} {{\n{fields}}}"

    def inline_record(self, body: Body, indent: str) -> str:
        fields = "".join(f"\n{self._field(f, indent + '  ')}" for f in body)
        return f"{{{fields}\n{indent}}}"

    def module(self, declarations: dict[str, str], root: str) -> str:
        lines = [
            f"export type {FORMAT_ALIASES[fmt]} = "
            f"{'number' if isinstance(fmt, NumberFormat) else 'string'};"
            for fmt in ALL_FORMATS
            if fmt in self.formats
        ]
        for declaration in declarations.values():
            if lines:
                lines.append("")
            lines.append(declaration)
        if lines:
            lines.append("")
        lines.append(f"export type RootType = {root};")
        return "\n".join(lines) + "\n"
