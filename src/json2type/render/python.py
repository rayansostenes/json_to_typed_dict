import builtins
import keyword
import re
import typing
from collections.abc import Sequence

from json2type.formats import ALL_FORMATS, Format, StringFormat
from json2type.layout import TagValue
from json2type.model import (
    MapDef,
    ObjectDef,
    OneOfDef,
    TagDef,
    TaggedUnionDef,
    TypeEnum,
    merged_variants,
)
from json2type.paths import VARIANT_SEGMENT
from json2type.render.base import Body, Field, Renderer, discriminator

TYPING_NAMES = frozenset(dir(typing))
RESERVED_NAMES = TYPING_NAMES | frozenset(dir(builtins)) | {"RootType"}
ANNOTATION_BUILTINS = frozenset({"bool", "dict", "float", "int", "list", "str"})

PRIMITIVES = {
    TypeEnum.STRING: "str",
    TypeEnum.INT: "int",
    TypeEnum.FLOAT: "float",
    TypeEnum.BOOL: "bool",
    TypeEnum.NONE: "None",
}


class PythonModuleRenderer(Renderer):
    """What every Python target shares: annotations, imports and NewTypes."""

    name_suffix = ""
    reserved_names = RESERVED_NAMES

    def __init__(self, comments: bool = False) -> None:
        super().__init__(comments)
        self.typing_names = set[str]()
        self.import_lines = set[str]()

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
        if f"{base}{self.name_suffix}" in self.reserved_names:
            base = f"{base}2"
        return f"{base}{self.name_suffix}"

    @staticmethod
    def _trailing_comment(field: Field) -> str:
        return f"  # {field.comment}" if field.comment else ""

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
        lines = [
            f"import {module}"
            for module in sorted({fmt.module for fmt in formats if fmt.module})
        ]
        if typing_names:
            lines.append(f"from typing import {', '.join(sorted(typing_names))}")
        return lines + sorted(self.import_lines)


class TypedDictRenderer(PythonModuleRenderer):
    """TypedDicts; inline ones use PEP 764 through typing_extensions."""

    name_suffix = "Dict"
    reserved_names = TYPING_NAMES

    def _field_type(self, field: Field) -> str:
        if field.required:
            return field.type
        return f"{self._typing('NotRequired')}[{field.type}]"

    def declaration(self, name: str, body: Body) -> str:
        typed_dict = self._typing("TypedDict")
        if all(f.key.isidentifier() and not keyword.iskeyword(f.key) for f in body):
            lines = [f"class {name}({typed_dict}):"]
            lines.extend(
                f"    {f.key}: {self._field_type(f)}{self._trailing_comment(f)}"
                for f in body
            )
        else:
            lines = [f"{name} = {typed_dict}({name!r}, {{"]
            lines.extend(
                f"    {f.key!r}: {self._field_type(f)},{self._trailing_comment(f)}"
                for f in body
            )
            lines.append("})")
        return "\n".join(lines)

    def inline_record(self, body: Body, indent: str) -> str:
        fields = "".join(
            f"\n{indent}    {f.key!r}: {self._field_type(f)},{self._trailing_comment(f)}"
            for f in body
        )
        return f"{self._typing('TypedDict')}[{{{fields}\n{indent}}}]"

    def _imports(self) -> list[str]:
        if self.inlined:
            # PEP 764 inline TypedDict: not in stdlib typing yet (checked on 3.15)
            self.typing_names.discard("TypedDict")
            self.import_lines.add("from typing_extensions import TypedDict")
        return super()._imports()


def attribute_names(body: Body, taken: frozenset[str]) -> list[str]:
    """Attribute names for the keys: identifiers, not keywords nor `taken`,
    without leading underscores (private in pydantic), and unique."""
    names = list[str]()
    for f in body:
        name = re.sub(r"\W", "_", f.key).lstrip("_") or "field"
        if name[0].isdigit():
            name = f"field_{name}"
        if keyword.iskeyword(name) or name in taken:
            name = f"{name}_"
        while name in names:
            name = f"{name}_"
        names.append(name)
    return names


class ClassRenderer(PythonModuleRenderer):
    """Records as classes, which cannot be inlined, with renamed attributes."""

    can_inline = False
    taken_attributes = frozenset[str]()

    def never(self) -> str:
        return self._typing("Any")

    def declaration(self, name: str, body: Body) -> str:
        fields = [f for f in body if not self.is_class_tag(f)]
        lines = [f"class {name}({self.base_class(body)}):"]
        for f, attribute in zip(fields, attribute_names(tuple(fields), self._taken())):
            renamed = attribute != f.key
            lines.append(
                f"    {attribute}: {self.field_line(f, renamed)}{self._trailing_comment(f)}"
            )
        return "\n".join(lines if fields else [*lines, "    pass"])

    def _taken(self) -> frozenset[str]:
        """Names an attribute would shadow in the annotations of its class."""
        return (
            self.taken_attributes
            | self.typing_names
            | ANNOTATION_BUILTINS
            | {"msgspec", "Field", *self.names}
            | {fmt.annotation.partition(".")[0] for fmt in ALL_FORMATS}
        )

    def is_class_tag(self, field: Field) -> bool:
        return False

    def base_class(self, body: Body) -> str:
        raise NotImplementedError

    def field_line(self, field: Field, renamed: bool) -> str:
        raise NotImplementedError


PYDANTIC_ATTRIBUTES = frozenset(
    {
        "construct", "copy", "dict", "from_orm", "json", "parse_file", "parse_obj",
        "parse_raw", "schema", "schema_json", "update_forward_refs", "validate",
    }
)


class PydanticRenderer(ClassRenderer):
    """Pydantic models; single-level tags become discriminated unions."""

    reserved_names = RESERVED_NAMES | {"BaseModel", "Field"}
    taken_attributes = PYDANTIC_ATTRIBUTES

    def base_class(self, body: Body) -> str:
        self.import_lines.add("from pydantic import BaseModel")
        return "BaseModel"

    def field_line(self, field: Field, renamed: bool) -> str:
        if field.required:
            if not renamed:
                return field.type
            return f"{field.type} = {self._field(alias=repr(field.key))}"
        type_ = field.type if field.type.endswith("None") else f"{field.type} | None"
        if not renamed:
            return f"{type_} = None"
        return f"{type_} = {self._field(default='None', alias=repr(field.key))}"

    def _field(self, **arguments: str) -> str:
        self.import_lines.add("from pydantic import Field")
        return f"Field({', '.join(f'{k}={v}' for k, v in arguments.items())})"

    def tagged_union(self, union: TaggedUnionDef) -> str:
        items = self.variant_types(union)
        key = discriminator(union)
        if key is None or len(items) < 2 or not tag_values_are(union, key, str):
            return self.union(items)
        (attribute,) = attribute_names((Field(key, "", True),), self._taken())
        discriminated = self._field(discriminator=repr(attribute))
        return f"{self._typing('Annotated')}[{self.union(items)}, {discriminated}]"


def tag_values_are(union: TaggedUnionDef, key: str, *types: type) -> bool:
    """Whether every variant has one value for its tag, of one of `types`."""
    return all(
        isinstance(variant, ObjectDef)
        and isinstance(tag := variant.properties.get(key), TagDef)
        and len(tag.values) == 1
        and type(tag.values[0]) in types
        for variant in union.variants.values()
    )


# msgspec decodes neither; they stay plain strings
MSGSPEC_UNSUPPORTED = {StringFormat.PATH, StringFormat.IPV4, StringFormat.IPV6}


class MsgspecRenderer(ClassRenderer):
    """msgspec Structs. Unions may hold one dict-like type at most, unless all
    are Structs tagged by the same field: other unions of records become one
    Struct, or a plain dict.
    """

    def supports(self, fmt: Format) -> bool:
        return fmt not in MSGSPEC_UNSUPPORTED

    def is_class_tag(self, field: Field) -> bool:
        return field.discriminator

    def base_class(self, body: Body) -> str:
        self.import_lines.add("import msgspec")
        arguments = ["msgspec.Struct", "kw_only=True"]
        for f in body:
            if self.is_class_tag(f) and f.tag:
                arguments += [f"tag_field={f.key!r}", f"tag={f.tag[0]!r}"]
        return ", ".join(arguments)

    def field_line(self, field: Field, renamed: bool) -> str:
        if field.required:
            if not renamed:
                return field.type
            return f"{field.type} = msgspec.field(name={field.key!r})"
        type_ = f"{field.type} | msgspec.UnsetType"
        if not renamed:
            return f"{type_} = msgspec.UNSET"
        return f"{type_} = msgspec.field(default=msgspec.UNSET, name={field.key!r})"

    def tagged_union(self, union: TaggedUnionDef) -> str:
        key = discriminator(union)
        if key is not None and tag_values_are(union, key, str, int):
            return self.union(self.variant_types(union))
        if (grouped := group_by_first_tag(union)) is not None:
            key = discriminator(grouped)
            if key is not None and tag_values_are(grouped, key, str, int):
                return self.union(self.variant_types(grouped))
        merged = merged_variants(union, union.name)
        if len(merged) == 1:
            return self.type_str(merged[0], keep_name=True)
        return self.empty_object()

    def one_of(self, one_of: OneOfDef) -> str:
        dict_like = (ObjectDef, MapDef, TaggedUnionDef)
        if sum(isinstance(item, dict_like) for item in one_of.items) < 2:
            return super().one_of(one_of)
        items = [item for item in one_of.items if not isinstance(item, dict_like)]
        return self.union([*(self.type_str(item) for item in items), self.empty_object()])


def group_by_first_tag(union: TaggedUnionDef) -> TaggedUnionDef | None:
    """Merge the variants of nested tags into one per value of the first tag."""
    groups = dict[str, None]()
    for path in union.variants:
        first = VARIANT_SEGMENT.search(path, len(union.name))
        if first is None or first.start() != len(union.name):
            return None
        groups[path[: first.end()]] = None
    variants = dict[str, MapDef | ObjectDef]()
    for group in groups:
        merged = merged_variants(union, group)
        if len(merged) != 1 or not isinstance(merged[0], ObjectDef | MapDef):
            return None
        variants[group] = merged[0]
    return TaggedUnionDef(name=union.name, variants=variants)
