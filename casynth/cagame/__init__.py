"""Runs a design PNG in the real Circuit Artist simulator through the fork's headless `ca_cli`."""

from casynth.cagame.run import CaResult, find_ca_cli, run_ca_cli

__all__ = ["CaResult", "find_ca_cli", "run_ca_cli"]
