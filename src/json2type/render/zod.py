import json
from collections.abc import Sequence

from json2type.formats import Format, NumberFormat, StringFormat
from json2type.layout import TagValue
from json2type.model import TaggedUnionDef, TypeEnum
from json2type.render.base import Body, Field, Renderer, discriminator
from json2type.render.typescript import JS_IDENTIFIER, RESERVED_NAMES

PRIMITIVES = {
    TypeEnum.STRING: "z.string()",
    TypeEnum.INT: "z.number().int()",
    TypeEnum.FLOAT: "z.number()",
    TypeEnum.BOOL: "z.boolean()",
    TypeEnum.NONE: "z.null()",
}

# Zod 4 string formats
FORMATS: dict[Format, str] = {
    StringFormat.UUID: "z.guid()",
    StringFormat.DATETIME: "z.iso.datetime({ offset: true, local: true })",
    StringFormat.DATE: "z.iso.date()",
    StringFormat.URL: "z.url()",
    StringFormat.EMAIL: "z.email()",
    StringFormat.IPV4: "z.ipv4()",
    StringFormat.IPV6: "z.ipv6()",
    StringFormat.DURATION: "z.iso.duration()",
}


class ZodRenderer(Renderer):
    """Zod 4 schemas, with the inferred TypeScript type of each declared one."""

    def primitive(self, type: TypeEnum) -> str:
        return PRIMITIVES[type]

    def literals(self, values: Sequence[TagValue]) -> str:
        if len(values) == 1:
            return f"z.literal({json.dumps(values[0])})"
        return f"z.literal({json.dumps(list(values))})"

    def format_type(self, fmt: Format) -> str:
        if isinstance(fmt, NumberFormat):
            return "z.number()"
        return FORMATS.get(fmt, "z.string()")

    def map_type(self, keys: str, values: str) -> str:
        return f"z.record({keys}, {values})"

    def array_type(self, items: str, items_are_union: bool) -> str:
        return f"z.array({items})"

    def union(self, items: Sequence[str]) -> str:
        return f"z.union([{', '.join(items)}])" if len(items) > 1 else items[0]

    def tagged_union(self, union: TaggedUnionDef) -> str:
        items = self.variant_types(union)
        if (key := discriminator(union)) and len(items) > 1:
            return f"z.discriminatedUnion({json.dumps(key)}, [{', '.join(items)}])"
        return self.union(items)

    def never(self) -> str:
        return "z.never()"

    def empty_object(self) -> str:
        return "z.record(z.string(), z.unknown())"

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
        optional = "" if field.required else ".optional()"
        return f"{doc}{indent}{key}: {field.type}{optional},"

    def declaration(self, name: str, body: Body) -> str:
        return (
            f"export const {name} = {self.inline_record(body, '')};\n"
            f"export type {name} = z.infer<typeof {name}>;"
        )

    def inline_record(self, body: Body, indent: str) -> str:
        fields = "".join(f"\n{self._field(f, indent + '  ')}" for f in body)
        return f"z.object({{{fields}\n{indent}}})"

    def module(self, declarations: dict[str, str], root: str) -> str:
        lines = ['import { z } from "zod";']
        for declaration in declarations.values():
            lines += ["", declaration]
        lines += [
            "",
            f"export const RootType = {root};",
            "export type RootType = z.infer<typeof RootType>;",
        ]
        return "\n".join(lines) + "\n"
