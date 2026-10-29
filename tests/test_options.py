import pytest

from json2type import Options


@pytest.mark.parametrize(
    ("value", "expected"),
    [("free", True), ("x" * 64, True), ("x" * 65, False), ("Hello world", False)],
)
def test_is_literal_like(value: str, expected: bool) -> None:
    assert Options().is_literal_like(value) is expected


def test_literals_can_contain_spaces() -> None:
    assert Options(literals_can_contain_spaces=True).is_literal_like("Hello world")


@pytest.mark.parametrize("gain", [-0.1, 1, 1.5])
def test_min_split_gain_must_be_a_fraction(gain: float) -> None:
    with pytest.raises(ValueError, match="min_split_gain"):
        Options(min_split_gain=gain)
