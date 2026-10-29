"""Infer Python type definitions from a stream of JSON records."""

from collections.abc import Iterable

from json2type.layout import Layout, discover_layout
from json2type.model import TypeDef, build_types
from json2type.options import Options
from json2type.render import Target, render

__all__ = [
    "Layout",
    "Options",
    "Target",
    "TypeDef",
    "build_types",
    "discover_layout",
    "generate",
    "render",
]


def generate(
    records: Iterable[object],
    options: Options = Options(),
    target: Target = Target.PYTHON,
    comments: bool = False,
) -> str:
    """Source code typing `records`, which must be re-iterable (e.g. a list)."""
    layout = discover_layout(records, options)
    return render(build_types(records, layout, options), target, comments)
