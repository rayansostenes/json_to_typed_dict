"""Discovery: decide per object path whether it is a tagged union, a map or a record."""

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from types import NoneType
from typing import cast

from json2type.formats import StringFormat
from json2type.options import Options
from json2type.paths import ROOT, pascal_case


def looks_like_field(key: str) -> bool:
    return key.removeprefix("$").isidentifier()


def ensure_reiterable(records: Iterable[object]) -> None:
    if iter(records) is records:
        raise TypeError("records must be re-iterable (e.g. a list), not an iterator")


@dataclass
class Layout:
    """Structural decisions per object path, found by the discovery passes."""

    # Object path -> key whose value selects the variant
    discriminators: dict[str, str] = field(default_factory=dict[str, str])
    # Object paths whose keys are data (ids, names...) rather than fields
    maps: set[str] = field(default_factory=set[str])

    def object_path(self, obj: dict[str, object], path: str) -> str:
        while (key := self.discriminators.get(path)) and isinstance(
            value := obj.get(key), str
        ):
            path = f"{path}[{key}={pascal_case(value)}]"
        return path

    def child_path(self, path: str, key: str) -> str:
        return f"{path}/*" if path in self.maps else f"{path}/{key}"


KIND_BY_TYPE: dict[type, str] = {
    str: "str",
    int: "number",
    float: "number",
    bool: "bool",
    NoneType: "none",
    dict: "object",
    list: "array",
}


@dataclass
class Shape:
    """Shape statistics of the objects seen at one path, nested objects included."""

    options: Options = field(repr=False)
    count: int = 0
    keys: Counter[str] = field(default_factory=Counter[str])
    kinds: defaultdict[str, set[str]] = field(
        default_factory=lambda: defaultdict[str, set[str]](set)
    )
    has_data_keys: bool = False
    depth: int = 0
    # Nested object shapes by key ("key/*" for objects inside arrays)
    children: dict[str, Shape] = field(default_factory=lambda: dict[str, Shape]())

    @property
    def is_map_like(self) -> bool:
        # Not the key count: objects pooled across a tag's variants look wide
        # until the tag splits them, which is what nested shapes help find
        return self.has_data_keys

    def add(self, obj: dict[str, object]) -> None:
        if self.depth > 0 and self.is_map_like:
            return
        self.count += 1
        self.keys.update(obj.keys())
        self.has_data_keys = self.has_data_keys or not all(map(looks_like_field, obj))
        for key, value in obj.items():
            self.kinds[key].add(KIND_BY_TYPE[type(value)])
        if self.depth > 0 and self.is_map_like:
            # Maps say nothing about the shape; stop paying memory for their keys
            self.keys.clear()
            self.kinds.clear()
            self.children.clear()
            return
        if self.depth < self.options.max_shape_depth:
            self._add_children(obj)

    def _add_children(self, obj: dict[str, object]) -> None:
        for key, value in obj.items():
            match value:
                case dict():
                    self._child(key).add(cast(dict[str, object], value))
                case list():
                    for item in cast(list[object], value):
                        if isinstance(item, dict):
                            self._child(f"{key}/*").add(cast(dict[str, object], item))
                case _:
                    pass

    def _child(self, key: str) -> Shape:
        if key not in self.children:
            self.children[key] = Shape(options=self.options, depth=self.depth + 1)
        return self.children[key]

    def _shape_children(self) -> Iterator[Shape]:
        return (child for child in self.children.values() if not child.is_map_like)

    def data_cost(self) -> float:
        """Disorder of the shape: optional keys and keys with mixed value kinds."""
        cost = 0.0
        for key, present in self.keys.items():
            p = present / self.count
            if p < 1:
                cost -= self.count * (p * math.log2(p) + (1 - p) * math.log2(1 - p))
            if len(self.kinds[key]) > 1:
                cost += present
        return cost + sum(child.data_cost() for child in self._shape_children())

    def model_cost(self) -> float:
        """BIC-style penalty: every schema key costs, so splits must pay for themselves."""
        own = len(self.keys) * math.log2(self.count + 1)
        return own + sum(child.model_cost() for child in self._shape_children())


@dataclass
class ShapeStats:
    options: Options = field(repr=False)
    shape: Shape = field(init=False)
    # Candidate discriminator key -> value -> shape of the objects with that value.
    # Candidates are string keys present in every object, with few distinct values
    # short enough to be rendered as a Literal.
    candidates: dict[str, dict[str, Shape]] | None = None

    def __post_init__(self) -> None:
        self.shape = Shape(options=self.options)

    def add(self, obj: dict[str, object]) -> None:
        self.shape.add(obj)
        if self.candidates is None:
            self.candidates = {k: {} for k, v in obj.items() if isinstance(v, str)}
        for key in list(self.candidates):
            value = obj.get(key)
            variants = self.candidates[key]
            if not isinstance(value, str) or (
                value not in variants and not self._is_tag_value(key, value, variants)
            ):
                del self.candidates[key]
                continue
            variants.setdefault(value, Shape(options=self.options)).add(obj)

    def _is_tag_value(self, key: str, value: str, variants: dict[str, Shape]) -> bool:
        # Values identifying things rather than kinds of things are not tags:
        # formatted ones (ids, dates, paths...) and ones without letters (zip
        # codes, numbers, dates in other formats)
        return (
            len(variants) < self.options.max_variants
            and self.options.is_literal_like(value)
            and any(char.isalpha() for char in value)
            and not StringFormat.matching([value], key)
        )

    def discriminator(self) -> str | None:
        max_data_cost = self.shape.data_cost() * (1 - self.options.min_split_gain)
        max_cost = self.shape.data_cost() + self.shape.model_cost()
        best: tuple[float, int, str] | None = None
        for key, variants in (self.candidates or {}).items():
            min_count = self.options.min_samples_per_variant * len(variants)
            if len(variants) < 2 or self.shape.count < min_count:
                continue
            data_cost = sum(shape.data_cost() for shape in variants.values())
            cost = data_cost + sum(shape.model_cost() for shape in variants.values())
            score = (cost, len(variants), key)
            if (
                data_cost < max_data_cost
                and cost < max_cost
                and (best is None or score < best)
            ):
                best = score
        return best[2] if best else None


def collect_stats(
    records: Iterable[object], layout: Layout, options: Options
) -> dict[str, ShapeStats]:
    stats = defaultdict[str, ShapeStats](lambda: ShapeStats(options=options))

    def walk(obj: object, path: str) -> None:
        match obj:
            case dict():
                obj = cast(dict[str, object], obj)
                path = layout.object_path(obj, path)
                stats[path].add(obj)
                for key, value in obj.items():
                    walk(value, layout.child_path(path, key))
            case list():
                for value in cast(list[object], obj):
                    walk(value, f"{path}/*")
            case _:
                pass

    for record in records:
        walk(record, ROOT)
    return stats


def discover_layout(records: Iterable[object], options: Options = Options()) -> Layout:
    """Find tags and maps; `records` is read once per pass, so must be re-iterable."""
    ensure_reiterable(records)
    layout = Layout()
    for _ in range(options.max_discovery_passes):
        maps = set[str]()
        discriminators: dict[str, str] = {}
        for path, s in collect_stats(records, layout, options).items():
            if path in layout.maps or path in layout.discriminators:
                continue
            if s.shape.has_data_keys:
                maps.add(path)
            elif key := s.discriminator():
                discriminators[path] = key
            # Checked after tag splitting: a stream's root holds every variant's keys
            elif len(s.shape.keys) > options.max_typed_dict_keys:
                maps.add(path)
        # Paths below a new split are seen again, per variant, in the next pass
        maps = {path for path in maps if not is_below(path, discriminators)}
        discriminators = {
            path: key
            for path, key in discriminators.items()
            if not is_below(path, discriminators)
        }
        if not maps and not discriminators:
            break
        layout.maps |= maps
        layout.discriminators |= discriminators
    return layout


def is_below(path: str, ancestors: Iterable[str]) -> bool:
    return any(
        path != ancestor and path.startswith((f"{ancestor}/", f"{ancestor}["))
        for ancestor in ancestors
    )
