"""The package ships a PEP 561 marker so type checkers use its annotations."""

from importlib.resources import files


def test_py_typed_marker_ships_with_the_package() -> None:
    assert files("agentbench").joinpath("py.typed").is_file()
