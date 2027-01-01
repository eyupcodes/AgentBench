"""Allow ``python -m agentbench`` as an alternative to the ``agentbench`` script."""

from agentbench.cli import app

app(prog_name="agentbench")
