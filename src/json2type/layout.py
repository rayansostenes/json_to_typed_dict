"""Discovery: decide per object path whether it is a union, a map or a record."""

import functools
import json
import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field
from types import NoneType
from typing import cast

from json2type.formats import StringFormat
from json2type.options import Options
from json2type.parallel import Workers
from json2type.paths import ROOT, VARIANT_SEGMENT, pascal_case

type TagValue = str | int | bool
type Explain = Callable[[str], None]

TAG_TYPES = (str, int, bool)
# Key of the variant segments of untagged unions, which no JSON key can clash with
UNTAGGED = "~"


@functools.cache
def looks_like_field(key: str) -> bool:
    return key.removeprefix("$").isidentifier()


@functools.cache
def key_pattern(key: str) -> str:
    """Character classes of `key`: "AL" and "TX" -> "AA", "createdAt" -> "aaaaaaaAa"."""
    return re.sub(r"[A-Z]", "A", re.sub(r"[a-z]", "a", re.sub(r"[0-9]", "9", key)))


def ensure_reiterable(records: Iterable[object]) -> None:
    if iter(records) is records:
        raise TypeError("records must be re-iterable (e.g. a list), not an iterator")


def tag_segment(key: str, value: TagValue) -> str:
    label = value if isinstance(value, str) else f"{key}_{json.dumps(value)}"
    return f"[{key}={pascal_case(label)}]"


def tag_keys(path: str) -> set[str]:
    """Keys of the tags selecting the variant at `path`."""
    own = path.rpartition("/")[2]
    return {m[1] for m in VARIANT_SEGMENT.finditer(own)} - {UNTAGGED}


def jaccard(a: Iterable[str], b: frozenset[str]) -> float:
    a = frozenset(a)
    return len(a & b) / len(a | b) if a or b else 1


def closest(obj: dict[str, object], variants: dict[str, frozenset[str]]) -> str:
    return max(variants, key=lambda label: jaccard(obj, variants[label]))


@dataclass
class Layout:
    """Structural decisions per object path, found by the discovery passes."""

    # Object path -> key whose value selects the variant
    discriminators: dict[str, str] = field(default_factory=dict[str, str])
    # Object paths whose keys are data (ids, names...) rather than fields
    maps: set[str] = field(default_factory=set[str])
    # Object path -> variant label -> keys, for objects told apart by their keys
    unions: dict[str, dict[str, frozenset[str]]] = field(
        default_factory=dict[str, dict[str, frozenset[str]]]
    )

    def object_path(self, obj: dict[str, object], path: str) -> str:
        while True:
            if (key := self.discriminators.get(path)) and type(
                value := obj.get(key)
            ) in TAG_TYPES:
                path += tag_segment(key, cast(TagValue, value))
            elif variants := self.unions.get(path):
                path += f"[{UNTAGGED}={closest(obj, variants)}]"
            else:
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


def presence_cost(keys: Counter[str], count: int) -> float:
    """Bits to tell, for every object, which of the optional keys it has."""
    cost = 0.0
    for present in keys.values():
        if 0 < (p := present / count) < 1:
            cost -= count * (p * math.log2(p) + (1 - p) * math.log2(1 - p))
    return cost


def keys_cost(keys: Iterable[str], count: int) -> float:
    """BIC-style penalty: every schema key costs, so splits must pay for themselves."""
    return sum(1 for _ in keys) * math.log2(count + 1)


@dataclass
class Shape:
    """Shape statistics of the objects seen at one path, nested objects included."""

    options: Options = field(repr=False)
    count: int = 0
    keys: Counter[str] = field(default_factory=Counter[str])
    kinds: defaultdict[str, set[str]] = field(
        default_factory=lambda: defaultdict[str, set[str]](set)
    )
    # Keys that are not identifiers: a map, whose keys say nothing about the shape
    has_data_keys: bool = False
    depth: int = 0
    # Nested object shapes by key ("key/*" for objects inside arrays)
    children: dict[str, Shape] = field(default_factory=lambda: dict[str, Shape]())
    # Own scalar fields -> first value, and those whose value changed since
    scalars: dict[str, object] = field(default_factory=dict[str, object])
    varying: set[str] = field(default_factory=set[str])

    def add(self, obj: dict[str, object]) -> None:
        if self.depth > 0 and self.has_data_keys:
            return
        if self.depth == 0:
            self._add_scalars(obj)
        self.count += 1
        self.keys.update(obj.keys())
        self.has_data_keys = self.has_data_keys or not all(map(looks_like_field, obj))
        for key, value in obj.items():
            self.kinds[key].add(KIND_BY_TYPE[type(value)])
        if self.depth > 0 and self.has_data_keys:
            # Stop paying memory for the keys of a map
            self.keys.clear()
            self.kinds.clear()
            self.children.clear()
            return
        if self.depth < self.options.max_shape_depth:
            self._add_children(obj)

    def merge(self, other: Shape) -> None:
        """Add the objects `other` saw, as if seen after these."""
        if self.depth > 0 and (self.has_data_keys or other.has_data_keys):
            self.has_data_keys = True
            self.keys.clear()
            self.kinds.clear()
            self.children.clear()
            return
        self.count += other.count
        self.keys.update(other.keys)
        self.has_data_keys = self.has_data_keys or other.has_data_keys
        for key, kinds in other.kinds.items():
            self.kinds[key] |= kinds
        for key, child in other.children.items():
            if key in self.children:
                self.children[key].merge(child)
            else:
                self.children[key] = child
        self.varying |= other.varying
        for key, value in other.scalars.items():
            if self.scalars.setdefault(key, value) != value:
                self.varying.add(key)

    def uniform_keys(self, min_keys: int) -> str | None:
        """Why the keys look like values of one kind (state codes, language
        codes...), each with values of one kind, as in a map; None if not."""
        if len(self.keys) < min_keys:
            return None
        patterns = {key_pattern(key) for key in self.keys}
        kinds = set[str]().union(*self.kinds.values())
        if len(patterns) > 1 or len(kinds) > 1:
            return None
        present = sum(self.keys.values()) / (len(self.keys) * self.count)
        return (
            f"{len(self.keys)} keys like {patterns.pop()!r}, all {kinds.pop()}, "
            f"{present:.0%} present"
        )

    def _add_scalars(self, obj: dict[str, object]) -> None:
        for key, value in obj.items():
            if isinstance(value, (str, int, float, bool)):
                if self.scalars.setdefault(key, value) != value:
                    self.varying.add(key)

    def is_copy_of_one_object(self, tag: str) -> bool:
        """Whether the objects repeat one set of scalars, besides the tag: the
        tag then names a thing (a tool, a user) rather than a kind of thing.
        """
        own = self.scalars.keys() - {tag}
        return self.count > 1 and bool(own) and not (own & self.varying)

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
        return (
            child
            for child in self.children.values()
            if not child.has_data_keys
            and not child.uniform_keys(self.options.min_uniform_map_keys)
        )

    def data_cost(self) -> float:
        """Disorder of the shape: optional keys and keys with mixed value kinds."""
        mixed = sum(
            present for key, present in self.keys.items() if len(self.kinds[key]) > 1
        )
        return (
            presence_cost(self.keys, self.count)
            + mixed
            + sum(child.data_cost() for child in self._shape_children())
        )

    def model_cost(self) -> float:
        own = keys_cost(self.keys, self.count)
        return own + sum(child.model_cost() for child in self._shape_children())


@dataclass(frozen=True)
class Split:
    """A candidate way to split the objects at a path, and how it scored."""

    name: str
    variants: int
    data_cost: float
    cost: float
    rejection: str | None

    def describe(self, baseline: Split) -> str:
        gain = 1 - self.data_cost / baseline.data_cost if baseline.data_cost else 0
        return (
            f"{self.name} ({self.variants} variants): disorder "
            f"{baseline.data_cost:.0f} -> {self.data_cost:.0f} ({gain:.0%} explained), "
            f"cost {baseline.cost:.0f} -> {self.cost:.0f}"
            + (f"; rejected: {self.rejection}" if self.rejection else "")
        )


@dataclass
class ShapeStats:
    options: Options = field(repr=False)
    shape: Shape = field(init=False)
    # Candidate discriminator key -> value -> shape of the objects with that value.
    # Candidates are string, int or bool keys present in every object, always with
    # the same type, and with few distinct values that look like kinds of things.
    candidates: dict[str, dict[TagValue, Shape]] | None = None
    candidate_types: dict[str, type] = field(default_factory=dict[str, type])
    # Key sets seen, in first-seen key order; None past max_untagged_signatures
    signatures: dict[frozenset[str], tuple[str, ...]] | None = field(
        default_factory=dict[frozenset[str], tuple[str, ...]]
    )
    signature_counts: Counter[frozenset[str]] = field(
        default_factory=Counter[frozenset[str]]
    )

    def __post_init__(self) -> None:
        self.shape = Shape(options=self.options)

    def add(self, obj: dict[str, object]) -> None:
        self.shape.add(obj)
        self._add_signature(obj)
        if self.candidates is None:
            self.candidates = {k: {} for k, v in obj.items() if type(v) in TAG_TYPES}
            self.candidate_types = {k: type(obj[k]) for k in self.candidates}
        for key in list(self.candidates):
            value = obj.get(key)
            variants = self.candidates[key]
            if type(value) is not self.candidate_types[key] or (
                value not in variants
                and not self._is_tag_value(key, cast(TagValue, value), variants)
            ):
                del self.candidates[key]
                continue
            variants.setdefault(cast(TagValue, value), Shape(options=self.options)).add(
                obj
            )

    def merge(self, other: ShapeStats) -> None:
        """Add the objects `other` saw, as if seen after these."""
        self.shape.merge(other.shape)
        self._merge_candidates(other)
        if self.signatures is None or other.signatures is None:
            self.signatures = None
            self.signature_counts.clear()
            return
        for signature, ordered in other.signatures.items():
            self.signatures.setdefault(signature, ordered)
        self.signature_counts.update(other.signature_counts)
        if len(self.signatures) > self.options.max_untagged_signatures:
            self.signatures = None
            self.signature_counts.clear()

    def _merge_candidates(self, other: ShapeStats) -> None:
        if other.candidates is None:
            return
        if self.candidates is None:
            self.candidates = other.candidates
            self.candidate_types = other.candidate_types
            return
        for key in list(self.candidates):
            if (
                key not in other.candidates
                or other.candidate_types[key] is not self.candidate_types[key]
            ):
                del self.candidates[key]
                continue
            variants = self.candidates[key]
            for value, shape in other.candidates[key].items():
                if value in variants:
                    variants[value].merge(shape)
                else:
                    variants[value] = shape
            limit = (
                self.options.max_literal_values
                if self.candidate_types[key] is int
                else self.options.max_variants
            )
            if len(variants) > limit and self.candidate_types[key] is not bool:
                del self.candidates[key]

    def _add_signature(self, obj: dict[str, object]) -> None:
        if self.signatures is None:
            return
        signature = frozenset(obj)
        if signature not in self.signatures:
            if len(self.signatures) >= self.options.max_untagged_signatures:
                self.signatures = None
                self.signature_counts.clear()
                return
            self.signatures[signature] = tuple(obj)
        self.signature_counts[signature] += 1

    def _is_tag_value(
        self, key: str, value: TagValue, variants: dict[TagValue, Shape]
    ) -> bool:
        # Values identifying things rather than kinds of things are not tags:
        # formatted ones (ids, dates, paths...) and ones without letters (zip
        # codes, numbers, dates in other formats). Ints are counted below, like
        # int Literals.
        match value:
            case bool():
                return True
            case int():
                return len(variants) < self.options.max_literal_values
            case str():
                return (
                    len(variants) < self.options.max_variants
                    and self.options.is_literal_like(value)
                    and any(char.isalpha() for char in value)
                    and not StringFormat.matching([value], key)
                )

    def baseline(self, own_keys: bool = False) -> Split:
        if own_keys:
            return Split("no split", 1, *self._own_costs([self._pooled()]), None)
        data_cost = self.shape.data_cost()
        return Split("no split", 1, data_cost, data_cost + self.shape.model_cost(), None)

    def tag_splits(self, own_keys: bool = False) -> list[Split]:
        """Score the tag candidates on nested shapes, or on own keys only."""
        baseline = self.baseline(own_keys)
        splits = list[Split]()
        for key, variants in (self.candidates or {}).items():
            if len(variants) < 2:
                continue
            if self.candidate_types[key] is int and not self.options.is_enum_like(
                cast(dict[int, Shape], variants).keys()
            ):
                continue
            if own_keys:
                groups = [(shape.keys, shape.count) for shape in variants.values()]
                data_cost, cost = self._own_costs(groups)
            else:
                data_cost = sum(shape.data_cost() for shape in variants.values())
                cost = data_cost + sum(s.model_cost() for s in variants.values())
            rejection = self._tag_rejection(key, variants, data_cost) or self._rejection(
                baseline, data_cost, cost, self._min_count(key, len(variants))
            )
            splits.append(Split(f"tag {key}", len(variants), data_cost, cost, rejection))
        return splits

    def _rejection(
        self, baseline: Split, data_cost: float, cost: float, min_count: int
    ) -> str | None:
        if self.shape.count < min_count:
            return f"{self.shape.count} objects < {min_count}"
        if data_cost >= baseline.data_cost * (1 - self.options.min_split_gain):
            return f"explains less than {self.options.min_split_gain:.0%}"
        if cost >= baseline.cost:
            return "costs more than it saves"
        return None

    def _tag_rejection(
        self, key: str, variants: dict[TagValue, Shape], data_cost: float
    ) -> str | None:
        """Reject tags naming things whose nested objects differ, like tool
        definitions: each name repeats one object, and explains mostly nested
        disorder rather than the object's own keys.
        """
        own_baseline = self.baseline(own_keys=True).data_cost
        own_gain = own_baseline - self._own_costs(
            [(shape.keys, shape.count) for shape in variants.values()]
        )[0]
        if own_gain >= (self.baseline().data_cost - data_cost) / 2:
            return None
        copies = sum(shape.is_copy_of_one_object(key) for shape in variants.values())
        if copies > len(variants) / 2:
            return f"{copies} variants repeat one object each: names, not kinds"
        return None

    def _min_count(self, key: str | None, variants: int) -> int:
        min_count = self.options.min_samples_per_variant * variants
        if key and self.candidate_types[key] is int:
            return max(min_count, self.options.min_int_literal_repeats * variants)
        return min_count

    @staticmethod
    def best(splits: list[Split]) -> str | None:
        accepted = [split for split in splits if not split.rejection]
        best = min(accepted, key=lambda s: (s.cost, s.variants, s.name), default=None)
        return best.name.removeprefix("tag ") if best else None

    def discriminator(self) -> str | None:
        """The best tag on nested shapes, else on own keys like untagged unions:
        nested disorder (e.g. per-tool inputs) can hide a tag's own-key gain.
        """
        return self.best(self.tag_splits()) or self.best(self.tag_splits(own_keys=True))

    def untagged_union(
        self,
    ) -> tuple[dict[str, frozenset[str]] | None, tuple[Split, Split] | None]:
        """Variants told apart by keys each of them alone has, labelled by one.

        Returns the variants if accepted, and the split with its baseline (both
        on own keys only) if one was scored.
        """
        if not self.signatures or len(self.signatures) < 2:
            return None, None
        clusters = self._clusters()
        if len(clusters) < 2:
            return None, None
        labels = dict[str, frozenset[str]]()
        for keys, _, _ in clusters:
            others = frozenset[str]().union(
                *(other for other, _, _ in clusters if other is not keys)
            )
            label = next((key for key in keys if key not in others), None)
            if label is None:
                return None, None
            labels[pascal_case(label)] = frozenset(keys)
        baseline = self.baseline(own_keys=True)
        data_cost, cost = self._own_costs([(c, n) for _, c, n in clusters])
        rejection = self._rejection(
            baseline, data_cost, cost, self._min_count(None, len(clusters))
        )
        split = Split(
            f"untagged union {', '.join(labels)}",
            len(clusters),
            data_cost,
            cost,
            rejection,
        )
        return (None if rejection else labels), (split, baseline)

    def _pooled(self) -> tuple[Counter[str], int]:
        keys = Counter[str]()
        for signature, count in self.signature_counts.items():
            keys.update(dict.fromkeys(signature, count))
        return keys, self.signature_counts.total()

    @staticmethod
    def _own_costs(groups: list[tuple[Counter[str], int]]) -> tuple[float, float]:
        data_cost = sum(presence_cost(keys, count) for keys, count in groups)
        return data_cost, data_cost + sum(keys_cost(k, n) for k, n in groups)

    def _clusters(self) -> list[tuple[list[str], Counter[str], int]]:
        """Greedily group key sets with at least half their keys in common."""
        assert self.signatures is not None
        clusters = list[tuple[list[str], Counter[str], int]]()
        for signature, count in self.signature_counts.most_common():
            ordered = self.signatures[signature]
            best = max(
                clusters,
                key=lambda c: jaccard(signature, frozenset(c[0])),
                default=None,
            )
            if best is None or jaccard(signature, frozenset(best[0])) < 0.5:
                presence = Counter(dict.fromkeys(ordered, count))
                clusters.append((list(ordered), presence, count))
                continue
            index = clusters.index(best)
            keys, presence, total = best
            presence.update(dict.fromkeys(ordered, count))
            keys += [key for key in ordered if key not in keys]
            clusters[index] = (keys, presence, total + count)
        return clusters


def collect_stats(
    records: Iterable[object],
    layout: Layout,
    options: Options,
    changed: Collection[str] | None = None,
) -> dict[str, ShapeStats]:
    """Stats per object path; only for paths at or below `changed` if given."""
    stats = defaultdict[str, ShapeStats](lambda: ShapeStats(options=options))

    def walk(obj: object, path: str, active: bool) -> None:
        match obj:
            case dict():
                obj = cast(dict[str, object], obj)
                path = layout.object_path(obj, path)
                active = active or is_at_or_below(path, cast(Collection[str], changed))
                if active:
                    stats[path].add(obj)
                for key, value in obj.items():
                    walk(value, layout.child_path(path, key), active)
            case list():
                for value in cast(list[object], obj):
                    walk(value, f"{path}/*", active)
            case _:
                pass

    for record in records:
        walk(record, ROOT, changed is None)
    return dict(stats)


def collect_all_stats(
    records: Iterable[object],
    layout: Layout,
    options: Options,
    changed: Collection[str] | None,
    workers: Workers | None,
) -> dict[str, ShapeStats]:
    """collect_stats, by parts in `workers` when the records split."""
    collect = functools.partial(
        collect_stats, layout=layout, options=options, changed=changed
    )
    parts = workers.map(collect, records) if workers else None
    if parts is None:
        return collect(records)
    stats, *rest = parts
    for part in rest:
        for path, s in part.items():
            if path in stats:
                stats[path].merge(s)
            else:
                stats[path] = s
    return stats


def discover_layout(
    records: Iterable[object],
    options: Options = Options(),
    explain: Explain | None = None,
    workers: Workers | None = None,
) -> Layout:
    """Find tags, unions and maps; `records` is read once per pass, so must be
    re-iterable. `explain` receives a line per decision and rejected candidate.

    After the first pass, only paths below the previous pass's decisions are
    looked at again: the others see the same objects, so decide the same.
    """
    ensure_reiterable(records)
    layout = Layout()
    changed: list[str] | None = None
    for number in range(1, options.max_discovery_passes + 1):
        found = Layout()
        notes = dict[str, list[str]]()
        stats = collect_all_stats(records, layout, options, changed, workers)
        for path, s in stats.items():
            if path in layout.maps or path in layout.discriminators or path in layout.unions:
                continue
            notes[path] = decide(path, s, options, found)
        # Paths below a new split are seen again, per variant, in the next pass.
        # Paths below a new map are gone: its values are pooled under `/*`
        splits = [*found.discriminators, *found.unions, *found.maps]
        found.maps = {p for p in found.maps if not is_below(p, splits)}
        found.discriminators = {
            p: k for p, k in found.discriminators.items() if not is_below(p, splits)
        }
        found.unions = {p: u for p, u in found.unions.items() if not is_below(p, splits)}
        if explain:
            for path, lines in notes.items():
                if lines and not is_below(path, splits):
                    explain(f"pass {number} {path}")
                    for line in lines:
                        explain(f"  {line}")
        if found == Layout():
            break
        layout.maps |= found.maps
        layout.discriminators |= found.discriminators
        layout.unions |= found.unions
        changed = [*found.maps, *found.discriminators, *found.unions]
    return layout


def decide(path: str, s: ShapeStats, options: Options, found: Layout) -> list[str]:
    """Record in `found` what the objects at `path` are; return the reasons."""
    if s.shape.has_data_keys:
        found.maps.add(path)
        return ["map: keys are not identifiers"]
    baseline, own_baseline = s.baseline(), s.baseline(own_keys=True)
    notes = [split.describe(baseline) for split in s.tag_splits()]
    if not s.best(s.tag_splits()):
        notes += [
            f"{split.describe(own_baseline)} (own keys)"
            for split in s.tag_splits(own_keys=True)
        ]
    if key := s.discriminator():
        found.discriminators[path] = key
        return [f"tag {key}", *notes]
    labels, union = s.untagged_union()
    if union:
        split, own_baseline = union
        notes.append(f"{split.describe(own_baseline)} (own keys)")
    if labels:
        found.unions[path] = labels
        return [f"untagged union {', '.join(labels)}", *notes]
    if reason := s.shape.uniform_keys(options.min_uniform_map_keys):
        found.maps.add(path)
        return [f"map: {reason}", *notes]
    # Checked after splitting: a stream's root holds every variant's keys
    if len(s.shape.keys) > options.max_typed_dict_keys:
        found.maps.add(path)
        return [f"map: {len(s.shape.keys)} keys > {options.max_typed_dict_keys}", *notes]
    return notes


def is_at_or_below(path: str, ancestors: Iterable[str]) -> bool:
    return any(
        path == ancestor or path.startswith((f"{ancestor}/", f"{ancestor}["))
        for ancestor in ancestors
    )


def is_below(path: str, ancestors: Iterable[str]) -> bool:
    return any(
        path != ancestor and path.startswith((f"{ancestor}/", f"{ancestor}["))
        for ancestor in ancestors
    )
