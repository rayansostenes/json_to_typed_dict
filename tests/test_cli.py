import io
import sys
from pathlib import Path

import pytest

from json2type import Options, Target
from json2type.cli import Arguments, main, parse_args

DATA = Path(__file__).parent / "test_data"


def run_cli(
    stdin: str,
    argv: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> tuple[str, str]:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin.encode())))
    assert main(argv) == 0
    captured = capsys.readouterr()
    return captured.out, captured.err


def test_readme_example(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out, _ = run_cli((DATA / "test_1.jsonl").read_text(), [], monkeypatch, capsys)

    assert out == (DATA / "test_1.py").read_text()


def test_invalid_lines_are_reported_once_and_skipped(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out, err = run_cli('{"a": 1}\nnot json\n{"a": 2}\n', [], monkeypatch, capsys)

    assert err.count("Invalid JSON on line 2: not json") == 1
    assert "    a: int\n" in out


def test_flags_map_to_options() -> None:
    args = parse_args(
        ["--max-typed-dict-keys", "32", "--literals-can-contain-spaces", "--min-split-gain", "0.25"]
    )

    assert args.options == Options(
        max_typed_dict_keys=32, literals_can_contain_spaces=True, min_split_gain=0.25
    )


def test_defaults() -> None:
    assert parse_args(["--jobs", "1"]) == Arguments(Options(), Target.PYTHON)


def test_explain_goes_to_stderr(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stdin = "".join('{"type": "a", "a": 1}\n{"type": "b", "b": 1}\n' for _ in range(5))

    out, err = run_cli(stdin, ["--explain"], monkeypatch, capsys)

    assert "pass 1 $\n  tag type\n" in err
    assert "RootType = ADict | BDict" in out


def test_comments_flag(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out, _ = run_cli('{"a": "x"}\n{"b": 1}\n', ["--comments"], monkeypatch, capsys)

    assert "    a: NotRequired[Literal['x']]  # in 50%\n" in out


def test_target_flag(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out, _ = run_cli('{"a": 1}\n', ["--target", "typescript"], monkeypatch, capsys)

    assert out == "export interface Root {\n  a: number;\n}\n\nexport type RootType = Root;\n"


def test_unknown_target_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        parse_args(["--target", "rust"])

    assert exit_info.value.code == 2
    assert "invalid Target value: 'rust'" in capsys.readouterr().err


def test_invalid_option_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        parse_args(["--min-split-gain", "1.5"])

    assert exit_info.value.code == 2
    assert "min_split_gain must be in [0, 1)" in capsys.readouterr().err
