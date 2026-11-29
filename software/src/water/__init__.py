"""Water-keeper host tools."""

from water.board import (
    BoardError,
    Status,
    bootloader,
    cancel_dispense,
    dispense,
    dispense_litres,
    enter_bootloader,
    read_status,
    set_outputs,
    status,
)

__all__ = [
    "BoardError",
    "Status",
    "bootloader",
    "cancel_dispense",
    "dispense",
    "dispense_litres",
    "enter_bootloader",
    "read_status",
    "set_outputs",
    "status",
]


def main() -> None:
    from water.main import main as automaton_main

    automaton_main()
