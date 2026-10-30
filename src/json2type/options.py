import re
from collections.abc import Collection
from dataclasses import dataclass, field

WHITESPACE = re.compile(r"\s")


@dataclass(frozen=True, kw_only=True)
class Options:
    max_literal_values: int = field(
        default=9, metadata={"help": "most distinct values a string can have as a Literal"}
    )
    max_literal_length: int = field(
        default=64, metadata={"help": "longest string allowed in a Literal or as a tag"}
    )
    literals_can_contain_spaces: bool = field(
        default=False,
        metadata={"help": "allow strings with whitespace in Literals and as tags"},
    )
    max_variants: int = field(
        default=128, metadata={"help": "most variants a tagged union can have"}
    )
    min_samples_per_variant: int = field(
        default=2,
        metadata={"help": "records a tagged union needs per variant, on average"},
    )
    max_untagged_signatures: int = field(
        default=256,
        metadata={"help": "most distinct key sets to cluster into an untagged union"},
    )
    min_int_literal_repeats: int = field(
        default=10,
        metadata={"help": "times each int must repeat, on average, to be a Literal"},
    )
    max_typed_dict_keys: int = field(
        default=64,
        metadata={"help": "objects with more keys (after tag splitting) become dict[str, ...]"},
    )
    min_uniform_map_keys: int = field(
        default=8,
        metadata={"help": "keys alike, with values alike, that make an object a map"},
    )
    min_split_gain: float = field(
        default=0.5,
        metadata={"help": "fraction of the shape disorder a tag must explain (0-1)"},
    )
    max_discovery_passes: int = field(
        default=10, metadata={"help": "passes over the input to find tags and maps"}
    )
    max_shape_depth: int = field(
        default=3,
        metadata={"help": "nesting depth that counts towards a shape when scoring tags"},
    )

    def __post_init__(self) -> None:
        if not 0 <= self.min_split_gain < 1:
            raise ValueError("min_split_gain must be in [0, 1)")

    def is_enum_like(self, values: Collection[int]) -> bool:
        """Whether ints look like codes or versions: few and close together."""
        return (
            len(values) <= self.max_literal_values
            and max(values) - min(values) < 2 * len(values)
        )

    def is_literal_like(self, value: str) -> bool:
        """Whether a string can appear in a Literal, and so serve as a tag."""
        if len(value) > self.max_literal_length:
            return False
        return self.literals_can_contain_spaces or not WHITESPACE.search(value)
