"""KiCad IPC API integration for JLCImport 2.0."""

from .board_service import place_footprint_interactive
from .connection import KiCadIPCConnection, get_ipc_connection
from .schematic_service import inject_symbol_to_schematic

__all__ = [
    "KiCadIPCConnection",
    "get_ipc_connection",
    "place_footprint_interactive",
    "inject_symbol_to_schematic",
]
