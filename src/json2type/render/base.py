"""The walk shared by every target language: naming, sharing and inlining records."""

import itertools
import re
from abc import ABC, abstractmethod
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from json2type.formats import StringFormat
from json2type.model import (
    ArrayDef,
    LiteralTypeDef,
    MapDef,
    MaybeStringEnumDef,
    NeverDef,
    ObjectDef,
    OneOfDef,
    TaggedUnionDef,
    TypeDef,
    TypeEnum,
)
from json2type.paths import VARIANT_SEGMENT, pascal_case

# Placeholder for a record until we know whether it is declared or inlined
REFERENCE = re.compile(r"\x00(\w+)\x00")


@dataclass(frozen=True)
class Field:
    key: str
    type: str
    required: bool


type Body = tuple[Field, ...]


class Renderer(ABC):
    """Spells a TypeDef in a target language.

    Records used once are inlined; the others, the root and tagged union variants
    are declared by name. Identical records at the same field share a declaration.
    """

    def __init__(self) -> None:
        # Record name -> fields, in declaration order
        self.bodies: dict[str, Body] = {}
        self.kept = set[str]()
        self.inlined = set[str]()
        self.formats = set[StringFormat]()

    def render(self, type_def: TypeDef) -> str:
        root = self.type_str(type_def)
        self.kept.update(REFERENCE.findall(root))
        uses = Counter(REFERENCE.findall(root))
        for body in self.bodies.values():
            for field in body:
                uses.update(REFERENCE.findall(field.type))
        self.inlined = {name for name, count in uses.items() if count == 1} - self.kept
        declarations = [
            self._resolve(self.declaration(name, body))
            for name, body in self.bodies.items()
            if name not in self.inlined
        ]
        return self.module(declarations, self._resolve(root))

    def type_str(self, type_def: TypeDef, keep_name: bool = False) -> str:
        match type_def:
            case MaybeStringEnumDef():
                return self._string(type_def)
            case LiteralTypeDef():
                return self.primitive(type_def.type)
            case ObjectDef():
                return self._record(type_def, keep_name)
            case MapDef():
                keys = self._map_key(type_def.keys)
                return self.map_type(keys, self.type_str(type_def.values))
            case ArrayDef():
                items = self.type_str(type_def.items)
                return self.array_type(items, is_union(type_def.items))
            case OneOfDef():
                none_last = sorted(
                    type_def.items, key=lambda item: item.type == TypeEnum.NONE
                )
                return self.union([self.type_str(item) for item in none_last])
            case TaggedUnionDef():
                variants = sorted(type_def.variants.items())
                return self.union(
                    [self.type_str(variant, keep_name=True) for _, variant in variants]
                )
            case NeverDef():
                return self.never()
            case _:
                raise TypeError(f"Cannot render {type_def!r}")

    def _string(self, string: MaybeStringEnumDef) -> str:
        if fmt := string.format:
            self.formats.add(fmt)
            return self.format_type(fmt)
        if not string.is_open:
            return self.string_literals(list(string.values))
        return self.primitive(TypeEnum.STRING)

    def _map_key(self, keys: MaybeStringEnumDef | None) -> str:
        if keys and (fmt := keys.format):
            self.formats.add(fmt)
            return self.format_type(fmt)
        return self.primitive(TypeEnum.STRING)

    def _record(self, obj: ObjectDef, keep_name: bool) -> str:
        if not obj.properties:
            return self.empty_object()
        not_required = obj.not_required_keys
        body = tuple(
            Field(key, self.type_str(value), key not in not_required)
            for key, value in obj.properties.items()
        )
        return self._define(obj.name, body, keep_name)

    def _define(self, path: str, body: Body, keep: bool) -> str:
        """Register a record, preferring a name without the ancestors' variants."""
        path = path.removeprefix("$")
        head, sep, own = path.rpartition("/")
        plain = pascal_case(
            VARIANT_SEGMENT.sub("", head) + sep + VARIANT_SEGMENT.sub(r"/\1", own)
        )
        scoped = pascal_case(VARIANT_SEGMENT.sub(r"/\1", path))
        bases = itertools.chain(
            [plain, scoped], (f"{scoped}{i}" for i in itertools.count(2))
        )
        for name in map(self.record_name, bases):
            self.bodies.setdefault(name, body)
            if self.bodies[name] == body:
                if keep:
                    self.kept.add(name)
                return f"\x00{name}\x00"
        raise AssertionError("unreachable")

    def _resolve(self, text: str) -> str:
        lines = list[str]()
        for line in text.split("\n"):
            indent = line[: len(line) - len(line.lstrip())]
            lines.append(REFERENCE.sub(lambda m: self._reference(m[1], indent), line))
        return "\n".join(lines)

    def _reference(self, name: str, indent: str) -> str:
        if name not in self.inlined:
            return name
        return self._resolve(self.inline_record(self.bodies[name], indent))

    @abstractmethod
    def primitive(self, type: TypeEnum) -> str: ...

    @abstractmethod
    def string_literals(self, values: Sequence[str]) -> str: ...

    @abstractmethod
    def format_type(self, fmt: StringFormat) -> str: ...

    @abstractmethod
    def map_type(self, keys: str, values: str) -> str: ...

    @abstractmethod
    def array_type(self, items: str, items_are_union: bool) -> str: ...

    @abstractmethod
    def union(self, items: Sequence[str]) -> str: ...

    @abstractmethod
    def never(self) -> str: ...

    @abstractmethod
    def empty_object(self) -> str: ...

    @abstractmethod
    def record_name(self, base: str) -> str:
        """Declaration name for a PascalCase base, which may be empty (the root)."""

    @abstractmethod
    def declaration(self, name: str, body: Body) -> str: ...

    @abstractmethod
    def inline_record(self, body: Body, indent: str) -> str: ...

    @abstractmethod
    def module(self, declarations: Sequence[str], root: str) -> str: ...


def is_union(type_def: TypeDef) -> bool:
    match type_def:
        case OneOfDef():
            return True
        case TaggedUnionDef():
            return len(type_def.variants) > 1
        case MaybeStringEnumDef():
            return not type_def.format and not type_def.is_open and len(type_def.values) > 1
        case _:
            return False
