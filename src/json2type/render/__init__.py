import enum

from json2type.model import TypeDef
from json2type.render.base import Renderer
from json2type.render.python import PythonRenderer
from json2type.render.typescript import TypeScriptRenderer


class Target(enum.StrEnum):
    PYTHON = "python"
    TYPESCRIPT = "typescript"


RENDERERS: dict[Target, type[Renderer]] = {
    Target.PYTHON: PythonRenderer,
    Target.TYPESCRIPT: TypeScriptRenderer,
}


def render(
    type_def: TypeDef, target: Target = Target.PYTHON, comments: bool = False
) -> str:
    return RENDERERS[target](comments).render(type_def)
