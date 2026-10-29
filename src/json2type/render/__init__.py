import enum

from json2type.model import TypeDef
from json2type.render.base import Renderer
from json2type.render.jsonschema import JsonSchemaRenderer
from json2type.render.python import MsgspecRenderer, PydanticRenderer, TypedDictRenderer
from json2type.render.typescript import TypeScriptRenderer
from json2type.render.zod import ZodRenderer


class Target(enum.StrEnum):
    PYTHON = "python"
    PYDANTIC = "pydantic"
    MSGSPEC = "msgspec"
    TYPESCRIPT = "typescript"
    ZOD = "zod"
    JSON_SCHEMA = "json-schema"


RENDERERS: dict[Target, type[Renderer]] = {
    Target.PYTHON: TypedDictRenderer,
    Target.PYDANTIC: PydanticRenderer,
    Target.MSGSPEC: MsgspecRenderer,
    Target.TYPESCRIPT: TypeScriptRenderer,
    Target.ZOD: ZodRenderer,
    Target.JSON_SCHEMA: JsonSchemaRenderer,
}


def render(
    type_def: TypeDef, target: Target = Target.PYTHON, comments: bool = False
) -> str:
    return RENDERERS[target](comments).render(type_def)
