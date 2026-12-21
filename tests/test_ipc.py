"""Unit tests for KiCad IPC communication and services."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from kicad_jlcimport.ipc.board_service import place_footprint_interactive
from kicad_jlcimport.ipc.connection import KiCadIPCConnection, get_ipc_connection
from kicad_jlcimport.ipc.schematic_service import inject_symbol_to_schematic


class TestIPCConnection:
    def test_singleton(self):
        c1 = get_ipc_connection()
        c2 = get_ipc_connection()
        assert c1 is c2

    def test_library_availability(self):
        conn = KiCadIPCConnection()
        # Should be a boolean reflecting kipy status
        assert isinstance(conn.is_library_available, bool)

    def test_connect_failure_handled(self):
        conn = KiCadIPCConnection(socket_path="invalid_path_socket")
        success, msg = conn.connect()
        assert success is False
        assert conn.is_connected is False

    def test_listener_notification(self):
        conn = KiCadIPCConnection(socket_path="invalid_path_socket")
        events = []

        def listener(ok, m):
            events.append((ok, m))

        conn.add_listener(listener)
        conn.connect()
        assert len(events) >= 1
        assert events[0][0] is False
        conn.remove_listener(listener)


class TestBoardService:
    def test_place_footprint_not_connected(self, monkeypatch):
        mock_conn = MagicMock()
        mock_conn.is_connected = False
        mock_conn.is_library_available = True
        mock_conn.get_open_board.return_value = None
        monkeypatch.setattr("kicad_jlcimport.ipc.board_service.get_ipc_connection", lambda: mock_conn)

        ok, msg = place_footprint_interactive("JLCImport", "SOIC-8")
        assert ok is False
        assert "未检测到" in msg

    def test_place_footprint_success(self, monkeypatch):
        mock_conn = MagicMock()
        mock_conn.is_connected = True
        mock_conn.is_library_available = True
        mock_board = MagicMock()
        mock_id = SimpleNamespace(value="fp-12345")
        created_fp = SimpleNamespace(id=mock_id)
        mock_board.create_items.return_value = [created_fp]
        mock_conn.get_open_board.return_value = mock_board
        monkeypatch.setattr("kicad_jlcimport.ipc.board_service.get_ipc_connection", lambda: mock_conn)

        ok, msg = place_footprint_interactive("JLCImport", "SOIC-8")
        assert ok is True
        assert "光标" in msg
        mock_board.interactive_move.assert_called_once_with(mock_id)


class TestSchematicService:
    def test_inject_symbol_not_connected(self, monkeypatch):
        mock_conn = MagicMock()
        mock_conn.is_connected = False
        monkeypatch.setattr("kicad_jlcimport.ipc.schematic_service.get_ipc_connection", lambda: mock_conn)

        ok, msg = inject_symbol_to_schematic("JLCImport", "CH340C")
        assert ok is True
        assert "CH340C" in msg

    def test_inject_symbol_connected_action(self, monkeypatch):
        mock_conn = MagicMock()
        mock_conn.is_connected = True
        monkeypatch.setattr("kicad_jlcimport.ipc.schematic_service.get_ipc_connection", lambda: mock_conn)

        ok, msg = inject_symbol_to_schematic("JLCImport", "CH340C", reference="U1", value="CH340C")
        assert ok is True
        assert "CH340C" in msg
        mock_conn.run_action.assert_called_once_with("eeschema.EditorControl.placeSymbol")

    def test_inject_symbol_library_unavailable(self, monkeypatch):
        mock_conn = MagicMock()
        mock_conn.is_connected = False
        mock_conn.is_library_available = False
        monkeypatch.setattr("kicad_jlcimport.ipc.schematic_service.get_ipc_connection", lambda: mock_conn)
        ok, msg = inject_symbol_to_schematic("JLCImport", "CH340C")
        assert ok is True
        assert "剪贴板" in msg

    def test_place_footprint_library_unavailable(self, monkeypatch):
        import sys

        mock_conn = MagicMock()
        mock_conn.is_connected = False
        mock_conn.is_library_available = False
        monkeypatch.setattr("kicad_jlcimport.ipc.board_service.get_ipc_connection", lambda: mock_conn)
        monkeypatch.setitem(sys.modules, "pcbnew", None)
        ok, msg = place_footprint_interactive("JLCImport", "SOIC-8")
        assert ok is False
        assert "未安装" in msg

    def test_ipc_connection_methods(self):
        conn = KiCadIPCConnection(socket_path="mock_sock")
        assert conn.get_open_board() is None
        assert conn.get_open_schematic() is None
        assert conn.run_action("test.action") is False

        mock_kicad = MagicMock()
        mock_kicad.get_board.return_value = "board_obj"
        mock_kicad.get_schematic.return_value = "sch_obj"
        conn._kicad = mock_kicad
        conn._connected = True

        assert conn.get_open_board() == "board_obj"
        assert conn.get_open_schematic() == "sch_obj"
        assert conn.run_action("test.action") is True
        mock_kicad.run_action.assert_called_once_with("test.action")

        conn.disconnect()
        assert conn.is_connected is False
