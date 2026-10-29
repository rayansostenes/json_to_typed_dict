# JSON to TypedDict

Converts a stream of json data into TypedDict definitions

## Installation

```bash
$ uv tool install git+<repo-url>   # or `uv tool install .` from a checkout
```

Add the `fast` extra (`'json-to-typed-dict[fast] @ git+<repo-url>'`) to parse
with orjson.

## Usage

```bash
$ cat example.jsonl | json2type
```

Targets (`--target`):

| Target        | Output                                              |
| ------------- | --------------------------------------------------- |
| `python`      | TypedDicts (default)                                |
| `pydantic`    | Pydantic models, discriminated unions               |
| `msgspec`     | msgspec Structs, tagged unions                      |
| `typescript`  | TypeScript interfaces                               |
| `zod`         | Zod 4 schemas with their inferred types             |
| `json-schema` | JSON Schema 2020-12                                 |

- `--comments` annotates fields with how often they appear, sample strings
  and number ranges.
- `--explain` prints why each path became a tagged union, an untagged union
  or a map, with the scores of the candidates.
- `--jobs N` reads big inputs with N processes (default: one per CPU).
- `--discovery-sample LINES` finds unions and maps in a sample only: faster,
  but small groups of records may split differently.

See `json2type --help` for the inference options. Requires Python 3.14+.

## Development

```bash
$ uv sync          # create .venv with the dev tools
$ uv run pytest
$ uv run pyright
```

Running the example above and assuming the following jsonl file:

```json
[{"limit": 0, "price": 0, "value": "", "excess": "No", "coverage": "do", "retention": 0, "bundled_with": "mpl"}]
[{"limit": 0, "price": 0, "value": "", "excess": "Yes", "coverage": "epli", "retention": 0, "bundled_with": "crm"}]
[{"limit": 0, "price": 0, "value": "", "excess": "Yes", "coverage": "fiduciary", "retention": 0, "bundled_with": "epli"}]
[{"limit": 100000, "price": 2000, "value": "", "excess": "No", "coverage": "do", "retention": 2000000, "bundled_with": "Other"}]
[]
[]
```

The following output will be generated:

```python
import typing as t

class RootDict(t.TypedDict):
    limit: int
    price: int
    value: t.Literal['']
    excess: t.Literal['No', 'Yes']
    coverage: t.Literal['do', 'fiduciary', 'epli']
    retention: int
    bundled_with: t.Literal['Other', 'epli', 'crm', 'mpl']

RootType = list[RootDict]
```
