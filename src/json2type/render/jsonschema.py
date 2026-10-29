import json
from collections.abc import Sequence

from json2type.formats import Format, NumberFormat, StringFormat
from json2type.layout import TagValue
from json2type.model import TypeEnum
from json2type.render.base import Body, Field, Renderer

DIALECT = "https://json-schema.org/draft/2020-12/schema"

PRIMITIVES = {
    TypeEnum.STRING: "string",
    TypeEnum.INT: "integer",
    TypeEnum.FLOAT: "number",
    TypeEnum.BOOL: "boolean",
    TypeEnum.NONE: "null",
}

FORMATS: dict[Format, str] = {
    StringFormat.UUID: "uuid",
    StringFormat.DATETIME: "date-time",
    StringFormat.DATE: "date",
    StringFormat.URL: "uri",
    StringFormat.EMAIL: "email",
    StringFormat.IPV4: "ipv4",
    StringFormat.IPV6: "ipv6",
    StringFormat.DURATION: "duration",
}


def dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


class JsonSchemaRenderer(Renderer):
    """JSON Schema 2020-12; declared records go to `$defs`.

    Schemas are built as compact JSON text around record placeholders, then
    pretty-printed once resolved.
    """

    def primitive(self, type: TypeEnum) -> str:
        return dumps({"type": PRIMITIVES[type]})

    def literals(self, values: Sequence[TagValue]) -> str:
        if len(values) == 1:
            return dumps({"const": values[0]})
        return dumps({"enum": list(values)})

    def format_type(self, fmt: Format) -> str:
        if isinstance(fmt, NumberFormat):
            return dumps({"type": "number", "description": fmt.annotation})
        if name := FORMATS.get(fmt):
            return dumps({"type": "string", "format": name})
        return dumps({"type": "string", "description": fmt.annotation})

    def map_type(self, keys: str, values: str) -> str:
        names = "" if keys == self.primitive(TypeEnum.STRING) else f', "propertyNames": {keys}'
        return f'{{"type": "object", "additionalProperties": {values}{names}}}'

    def array_type(self, items: str, items_are_union: bool) -> str:
        return f'{{"type": "array", "items": {items}}}'

    def union(self, items: Sequence[str]) -> str:
        return f'{{"anyOf": [{", ".join(items)}]}}'

    def never(self) -> str:
        return "false"

    def empty_object(self) -> str:
        return dumps({"type": "object"})

    def record_name(self, base: str) -> str:
        return base or "Root"

    def reference(self, name: str) -> str:
        return dumps({"$ref": f"#/$defs/{name}"})

    @staticmethod
    def _property(field: Field) -> str:
        if not field.comment:
            return field.type
        description = f'"description": {dumps(field.comment)}'
        if field.type.startswith("{") and field.type != "{}":
            return f"{{{description}, {field.type[1:]}"
        return f"{{{description}, \"allOf\": [{field.type}]}}"

    def declaration(self, name: str, body: Body) -> str:
        return self.inline_record(body, "")

    def inline_record(self, body: Body, indent: str) -> str:
        properties = ", ".join(f"{dumps(f.key)}: {self._property(f)}" for f in body)
        required = dumps([f.key for f in body if f.required])
        return (
            f'{{"type": "object", "properties": {{{properties}}}, "required": {required}}}'
        )

    def _root_used_once(self, declarations: dict[str, str], root: str) -> str | None:
        """The root record, unless other records refer to it too."""
        for name in declarations:
            if root == self.reference(name):
                ref = f'"#/$defs/{name}"'
                if not any(ref in text for text in declarations.values()):
                    return name
        return None

    def module(self, declarations: dict[str, str], root: str) -> str:
        schema: dict[str, object] = {"$schema": DIALECT}
        if (name := self._root_used_once(declarations, root)) is not None:
            root = declarations.pop(name)
        if declarations:
            schema["$defs"] = {
                name: json.loads(text) for name, text in declarations.items()
            }
        resolved = json.loads(root)
        schema |= resolved if isinstance(resolved, dict) else {"allOf": [resolved]}
        return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"
