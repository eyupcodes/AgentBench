"""``python -m agentbench`` runs the same CLI as the ``agentbench`` script."""

import runpy

import pytest

from agentbench import __version__


def test_python_dash_m_runs_cli(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["agentbench", "--version"])

    with pytest.raises(SystemExit) as excinfo:
        runpy.run_module("agentbench", run_name="__main__")

    assert excinfo.value.code == 0
    assert __version__ in capsys.readouterr().out
