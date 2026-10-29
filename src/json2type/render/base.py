"""The walk shared by every target language: naming, sharing and inlining records."""

import json
import re
from abc import ABC, abstractmethod
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from json2type.formats import Format
from json2type.layout import UNTAGGED, TagValue
from json2type.model import (
    ArrayDef,
    LiteralTypeDef,
    MapDef,
    MaybeStringEnumDef,
    NeverDef,
    NumberDef,
    ObjectDef,
    OneOfDef,
    TagDef,
    TaggedUnionDef,
    TypeDef,
    TypeEnum,
)
from json2type.paths import VARIANT_SEGMENT, record_bases

# Placeholder for a record, by id, until it is named and declared or inlined
REFERENCE = re.compile(r"\x00(\d+)\x00")
MAX_SAMPLE_LENGTH = 40
# Smaller records are too generic to share a declaration across field names
MIN_SHARED_FIELDS = 2


@dataclass(frozen=True)
class Field:
    key: str
    type: str
    required: bool
    # Values of the tag field selecting this record's variant
    tag: tuple[TagValue, ...] | None = None
    # Whether this is the tag telling apart the variants of the enclosing union
    discriminator: bool = False
    comment: str | None = field(default=None, compare=False)


type Body = tuple[Field, ...]


class Renderer(ABC):
    """Spells a TypeDef in a target language.

    Records used once are inlined, when the target allows; the others, the root
    and union variants are declared by name. Identical records share a
    declaration. Names go to shallow records first, then deeper ones.
    """

    can_inline = True

    def __init__(self, comments: bool = False) -> None:
        self.comments = comments
        # Record id -> fields and the path naming it; dependencies come first
        self.bodies: list[Body] = []
        self.paths: list[str] = []
        self.ids_by_body: dict[tuple[str | None, Body], int] = {}
        self.names: list[str] = []
        self.kept = set[int]()
        self.inlined = set[int]()
        self.formats = set[Format]()

    def render(self, type_def: TypeDef) -> str:
        root = self.type_str(type_def)
        self.kept.update(map(int, REFERENCE.findall(root)))
        uses = Counter(map(int, REFERENCE.findall(root)))
        for body in self.bodies:
            for f in body:
                uses.update(map(int, REFERENCE.findall(f.type)))
        if self.can_inline:
            self.inlined = {id for id, n in uses.items() if n == 1} - self.kept
        self._assign_names()
        declarations = {
            self.names[id]: self._resolve(self.declaration(self.names[id], body))
            for id, body in enumerate(self.bodies)
            if id not in self.inlined
        }
        return self.module(declarations, self._resolve(root))

    def _assign_names(self) -> None:
        self.names = [""] * len(self.bodies)
        taken = set[str]()
        declared = (id for id in range(len(self.bodies)) if id not in self.inlined)
        for id in sorted(declared, key=lambda id: (self.paths[id].count("/"), id)):
            name = next(
                name
                for name in map(self.record_name, record_bases(self.paths[id]))
                if name not in taken
            )
            taken.add(name)
            self.names[id] = name

    def type_str(
        self, type_def: TypeDef, keep_name: bool = False, tag_key: str | None = None
    ) -> str:
        match type_def:
            case TagDef():
                return self.literals(type_def.values)
            case MaybeStringEnumDef():
                return self._string(type_def)
            case NumberDef():
                return self._number(type_def)
            case LiteralTypeDef():
                return self.primitive(type_def.type)
            case ObjectDef():
                return self._record(type_def, keep_name, tag_key)
            case MapDef():
                keys = self._map_key(type_def.keys)
                return self.map_type(keys, self.type_str(type_def.values))
            case ArrayDef():
                items = self.type_str(type_def.items)
                return self.array_type(items, is_union(type_def.items))
            case OneOfDef():
                return self.one_of(type_def)
            case TaggedUnionDef():
                return self.tagged_union(type_def)
            case NeverDef():
                return self.never()
            case _:
                raise TypeError(f"Cannot render {type_def!r}")

    def one_of(self, one_of: OneOfDef) -> str:
        none_last = sorted(one_of.items, key=lambda item: item.type == TypeEnum.NONE)
        return self.union([self.type_str(item) for item in none_last])

    def tagged_union(self, union: TaggedUnionDef) -> str:
        return self.union(self.variant_types(union))

    def variant_types(self, union: TaggedUnionDef) -> list[str]:
        key = discriminator(union)
        variants = sorted(union.variants.items())
        return [self.type_str(variant, True, key) for _, variant in variants]

    def supports(self, fmt: Format) -> bool:
        """Whether the target has a type for values of this format."""
        return True

    def _string(self, string: MaybeStringEnumDef) -> str:
        if (fmt := string.format) and self.supports(fmt):
            self.formats.add(fmt)
            return self.format_type(fmt)
        if not string.is_open:
            return self.literals(list(string.values))
        return self.primitive(TypeEnum.STRING)

    def _number(self, number: NumberDef) -> str:
        if (fmt := number.format) and self.supports(fmt):
            self.formats.add(fmt)
            return self.format_type(fmt)
        if number.is_literal:
            return self.literals(sorted(number.values))
        return self.primitive(number.type)

    def _map_key(self, keys: MaybeStringEnumDef | None) -> str:
        if keys and (fmt := keys.format) and self.supports(fmt):
            self.formats.add(fmt)
            return self.format_type(fmt)
        return self.primitive(TypeEnum.STRING)

    def _record(self, obj: ObjectDef, keep_name: bool, tag_key: str | None) -> str:
        if not obj.properties:
            return self.empty_object()
        body = tuple(
            Field(
                key,
                self.type_str(value),
                obj.keys_statistic[key] == obj.count,
                tuple(value.values) if isinstance(value, TagDef) else None,
                key == tag_key,
                self._comment(value, obj.keys_statistic[key] / obj.count),
            )
            for key, value in obj.properties.items()
        )
        return self._define(obj.name, body, keep_name)

    def _comment(self, value: TypeDef, presence: float) -> str | None:
        if not self.comments:
            return None
        notes = list[str]()
        if presence < 1:
            notes.append(f"in {percent(presence)}")
        items = value.items if isinstance(value, OneOfDef) else [value]
        for item in items:
            match item:
                case MaybeStringEnumDef(is_open=True, sample=str() as sample):
                    if len(sample) > MAX_SAMPLE_LENGTH:
                        sample = sample[:MAX_SAMPLE_LENGTH] + "…"
                    notes.append(f"e.g. {json.dumps(sample, ensure_ascii=False)}")
                case NumberDef() if not item.is_literal and item.minimum < item.maximum:
                    notes.append(f"{item.minimum:g} to {item.maximum:g}")
                case _:
                    pass
        return "; ".join(notes) or None

    def _define(self, path: str, body: Body, keep: bool) -> str:
        """Register a record, or reuse an identical one."""
        shared = len(body) >= MIN_SHARED_FIELDS
        key = (None if shared else next(record_bases(path)), body)
        if (id := self.ids_by_body.get(key)) is None:
            id = self.ids_by_body[key] = len(self.bodies)
            self.bodies.append(body)
            self.paths.append(path)
        if keep:
            self.kept.add(id)
        return f"\x00{id}\x00"

    def _resolve(self, text: str) -> str:
        lines = list[str]()
        for line in text.split("\n"):
            indent = line[: len(line) - len(line.lstrip())]
            lines.append(REFERENCE.sub(lambda m: self._reference(m[1], indent), line))
        return "\n".join(lines)

    def _reference(self, id: str, indent: str) -> str:
        if int(id) not in self.inlined:
            return self.reference(self.names[int(id)])
        return self._resolve(self.inline_record(self.bodies[int(id)], indent))

    def reference(self, name: str) -> str:
        return name

    @abstractmethod
    def primitive(self, type: TypeEnum) -> str: ...

    @abstractmethod
    def literals(self, values: Sequence[TagValue]) -> str: ...

    @abstractmethod
    def format_type(self, fmt: Format) -> str: ...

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

    def inline_record(self, body: Body, indent: str) -> str:
        raise NotImplementedError

    @abstractmethod
    def module(self, declarations: dict[str, str], root: str) -> str: ...


def is_union(type_def: TypeDef) -> bool:
    match type_def:
        case OneOfDef():
            return True
        case TaggedUnionDef():
            return len(type_def.variants) > 1
        case TagDef():
            return len(type_def.values) > 1
        case MaybeStringEnumDef():
            return not type_def.format and not type_def.is_open and len(type_def.values) > 1
        case NumberDef():
            return not type_def.format and type_def.is_literal
        case _:
            return False


def discriminator(union: TaggedUnionDef) -> str | None:
    """The key telling every variant apart, if one tag alone selects them."""
    keys = set[str]()
    for path, variant in union.variants.items():
        segments = VARIANT_SEGMENT.findall(path.removeprefix(union.name))
        if len(segments) != 1 or not isinstance(variant, ObjectDef):
            return None
        keys.add(key := segments[0][0])
        if key == UNTAGGED or not isinstance(variant.properties.get(key), TagDef):
            return None
    return keys.pop() if len(keys) == 1 else None


def percent(fraction: float) -> str:
    if 0 < fraction < 0.01:
        return "<1%"
    if 0.99 < fraction < 1:
        return ">99%"
    return f"{fraction:.0%}"
