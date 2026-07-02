"""Tests for FastAPI main application."""

import pytest
from unittest.mock import patch, MagicMock, AsyncMock
import numpy as np

from aurora_web.main import load_config


class TestLoadConfig:
    """Tests for load_config function."""

    def test_load_config_default(self):
        """load_config should return defaults when file not found."""
        config = load_config("/nonexistent/path.yaml")
        assert "server" in config
        assert "matrix" in config
        assert config["server"]["port"] == 80
        assert config["matrix"]["width"] == 32
        assert config["matrix"]["height"] == 18
        assert config["live_code_path"] == "./live_code.py"
        assert config["saved_state_path"] == "./saved_states.jsonl"

    def test_load_config_from_file(self, tmp_path):
        """load_config should load from YAML file."""
        config_file = tmp_path / "test_config.yaml"
        config_file.write_text("""
server:
  host: "127.0.0.1"
  port: 9000
matrix:
  width: 64
  height: 32
""")
        config = load_config(str(config_file))
        assert config["server"]["port"] == 9000
        assert config["matrix"]["width"] == 64
        assert config["matrix"]["height"] == 32

    def test_load_config_uses_env_path(self, tmp_path, monkeypatch):
        """AURORA_CONFIG should select the runtime config file."""
        config_file = tmp_path / "env_config.yaml"
        config_file.write_text("""
server:
  host: "127.0.0.1"
  port: 9100
matrix:
  width: 640
  height: 384
""")
        monkeypatch.setenv("AURORA_CONFIG", str(config_file))

        config = load_config()

        assert config["server"]["port"] == 9100
        assert config["matrix"]["width"] == 640
        assert config["matrix"]["height"] == 384


class TestLiveCodeDrawer:
    """Tests for the browser code panel drawer."""

    def test_code_can_import_allowed_modules(self):
        """Live code should be able to import documented math modules."""
        from aurora_web.drawers.base import DrawerContext
        from aurora_web.main import LiveCodeDrawer

        code = """
import math
import numpy as np

def draw(canvas, t, dt):
    canvas[:, :] = np.array([int(math.sqrt(81)), 2, 3], dtype=np.uint8)
"""
        drawer = LiveCodeDrawer(width=2, height=2, code=code)
        ctx = DrawerContext(width=2, height=2, frame_num=0, time=0.0, delta_time=0.016)

        result = drawer.draw(ctx)

        assert result.shape == (2, 2, 3)
        assert np.all(result == np.array([9, 2, 3], dtype=np.uint8))

    def test_code_rejects_unlisted_imports(self):
        """Live code should not get unrestricted import access."""
        from aurora_web.main import LiveCodeDrawer

        code = """
import os

def draw(canvas, t, dt):
    canvas[:, :] = 0
"""
        with pytest.raises(ImportError, match="Only these imports are available"):
            LiveCodeDrawer(width=2, height=2, code=code)


class TestCodePanelStore:
    """Tests for persisted code-panel defaults."""

    def test_load_default_uses_template_when_missing(self, tmp_path):
        """Missing saved code should fall back to the built-in pixel scanner."""
        from aurora_web.main import CodePanelStore

        store = CodePanelStore(tmp_path / "live_code.py")

        assert "def draw(canvas, t, dt):" in store.load_default()
        assert "canvas[y, x] = WHITE" in store.load_default()

    def test_save_last_run_becomes_default(self, tmp_path):
        """Saved code should become the next default code-tab value."""
        from aurora_web.main import CodePanelStore

        code = """
import math

def draw(canvas, t, dt):
    canvas[:, :] = int(math.sqrt(81))
"""
        store = CodePanelStore(tmp_path / "state" / "live_code.py")

        store.save_last_run(code)

        assert store.load_default() == code

    def test_empty_saved_code_uses_template(self, tmp_path):
        """An empty saved file should not blank the code editor."""
        from aurora_web.main import CodePanelStore

        path = tmp_path / "live_code.py"
        path.write_text("")
        store = CodePanelStore(path)

        assert store.load_default() == CodePanelStore.DEFAULT_CODE


class TestSavedStateStore:
    """Tests for user-scoped saved app states."""

    def test_save_and_list_filters_by_user_and_tab(self, tmp_path):
        """Saved state rows should be filtered by both user and tab."""
        from aurora_web.main import SavedStateStore

        store = SavedStateStore(tmp_path / "saved_states.jsonl")
        greg_paint = store.save(
            "Greg",
            "paint",
            "Sketch",
            {"pixels": [1, 2, 3]},
            {"randomize_seed": 42},
        )
        store.save("Kaia", "paint", "Kaia Sketch", {"pixels": [4, 5, 6]})
        store.save("Greg", "code", "Code One", {"code": "def draw(canvas, t, dt): pass"})

        items = store.list("Greg", "paint")

        assert items == [greg_paint]
        assert items[0]["user"] == "Greg"
        assert items[0]["tab"] == "paint"
        assert items[0]["name"] == "Sketch"
        assert items[0]["metadata"]["randomize_seed"] == 42
        assert items[0]["datetime"].endswith("Z")
        assert items[0]["v"] == 1

    def test_list_returns_newest_first(self, tmp_path):
        """Most recent saves should appear first in the UI list."""
        from aurora_web.main import SavedStateStore

        store = SavedStateStore(tmp_path / "saved_states.jsonl")
        first = store.save("Guest", "pattern", "First", {"drawer": "AlienBlob"})
        second = store.save("Guest", "pattern", "Second", {"drawer": "Bzr"})

        assert store.list("Guest", "pattern") == [second, first]

    def test_delete_removes_one_saved_state(self, tmp_path):
        """Deleting a saved state should remove only the matching row."""
        from aurora_web.main import SavedStateStore

        store = SavedStateStore(tmp_path / "saved_states.jsonl")
        first = store.save("Guest", "pattern", "First", {"drawer": "AlienBlob"})
        second = store.save("Guest", "pattern", "Second", {"drawer": "Bzr"})

        assert store.delete(first["id"]) is True
        assert store.list("Guest", "pattern") == [second]
        assert store.delete(first["id"]) is False

    def test_rejects_unknown_user_or_tab(self, tmp_path):
        """The store should only accept known users and tabs."""
        from aurora_web.main import SavedStateStore

        store = SavedStateStore(tmp_path / "saved_states.jsonl")

        with pytest.raises(ValueError, match="Unknown user"):
            store.save("Someone", "paint", "Bad", {})
        with pytest.raises(ValueError, match="Unknown tab"):
            store.save("Greg", "other", "Bad", {})

    def test_rejects_blank_name(self, tmp_path):
        """Saved state rows should require a user-visible name."""
        from aurora_web.main import SavedStateStore

        store = SavedStateStore(tmp_path / "saved_states.jsonl")

        with pytest.raises(ValueError, match="Save name is required"):
            store.save("Greg", "paint", " ", {})

    def test_rejects_oversized_record(self, tmp_path, monkeypatch):
        """Oversized rows should not be appended to disk."""
        from aurora_web.main import SavedStateStore

        store = SavedStateStore(tmp_path / "saved_states.jsonl")
        monkeypatch.setattr(SavedStateStore, "MAX_RECORD_BYTES", 10)

        with pytest.raises(ValueError, match="too large"):
            store.save("Greg", "code", "Big", {"code": "x" * 100})

        assert not store.path.exists()

    def test_save_and_list_route_handlers_use_store(self, tmp_path, monkeypatch):
        """The save/list API handlers should write and return JSONL records."""
        import asyncio
        import aurora_web.main as main_module
        from aurora_web.main import SavedStateStore

        store = SavedStateStore(tmp_path / "saved_states.jsonl")
        monkeypatch.setattr(main_module, "saved_state_store", store)

        saved = asyncio.run(main_module.save_state({
            "user": "Greg",
            "tab": "code",
            "name": "Code Save",
            "metadata": {"randomize_seed": 42},
            "payload": {"code": "def draw(canvas, t, dt): pass"},
        }))
        listed = asyncio.run(main_module.list_saved_states("Greg", "code"))
        deleted = asyncio.run(main_module.delete_saved_state(saved["item"]["id"]))
        listed_after_delete = asyncio.run(main_module.list_saved_states("Greg", "code"))

        assert listed["items"] == [saved["item"]]
        assert listed["items"][0]["metadata"]["randomize_seed"] == 42
        assert deleted == {"deleted": True}
        assert listed_after_delete["items"] == []


class TestFastAPIEndpoints:
    """Tests for FastAPI REST endpoints.

    These tests mock the global state to avoid needing actual hardware.
    """

    @pytest.fixture
    def mock_globals(self):
        """Mock global state for testing."""
        from aurora_web.core.drawer_manager import DrawerManager
        from aurora_web.drawers.off import OffDrawer

        manager = DrawerManager(32, 18)
        manager.register_drawer(OffDrawer(32, 18))
        manager.set_active_drawer("Off")

        return {
            "config": {
                "matrix": {"width": 32, "height": 18, "fps": 40},
                "server": {"host": "0.0.0.0", "port": 80}
            },
            "drawer_manager": manager,
        }

    @pytest.fixture
    def client(self, mock_globals):
        """Create test client with mocked globals."""
        from fastapi.testclient import TestClient
        import aurora_web.main as main_module

        # Patch global state
        with patch.object(main_module, 'config', mock_globals["config"]), \
             patch.object(main_module, 'drawer_manager', mock_globals["drawer_manager"]), \
             patch.object(main_module, 'serial_manager', None):

            # Create client without lifespan to avoid hardware init
            from fastapi import FastAPI
            from fastapi.staticfiles import StaticFiles
            from pathlib import Path

            test_app = FastAPI()

            # Register routes manually for testing
            @test_app.get("/api/config")
            async def get_config():
                return {
                    "width": mock_globals["config"]["matrix"]["width"],
                    "height": mock_globals["config"]["matrix"]["height"],
                }

            @test_app.get("/api/drawers")
            async def get_drawers():
                return {"drawers": mock_globals["drawer_manager"].get_drawer_list()}

            @test_app.get("/api/status")
            async def get_status():
                return mock_globals["drawer_manager"].get_status()

            yield TestClient(test_app)

    def test_get_config(self, client):
        """GET /api/config should return matrix dimensions."""
        response = client.get("/api/config")
        assert response.status_code == 200
        data = response.json()
        assert data["width"] == 32
        assert data["height"] == 18

    def test_get_drawers(self, client):
        """GET /api/drawers should return drawer list."""
        response = client.get("/api/drawers")
        assert response.status_code == 200
        data = response.json()
        assert "drawers" in data
        assert len(data["drawers"]) == 1
        assert data["drawers"][0]["name"] == "Off"

    def test_get_status(self, client):
        """GET /api/status should return current status."""
        response = client.get("/api/status")
        assert response.status_code == 200
        data = response.json()
        assert "mode" in data
        assert "active_drawer" in data
        assert "drawers" in data


class TestPaintWebSocketState:
    """Tests for preserving paint state across browser reconnects."""

    def test_initial_config_includes_existing_paint_frame(self):
        """A reconnecting paint client should hydrate from the server frame."""
        from aurora_web.core.drawer_manager import DrawerManager
        from aurora_web.main import InitialWebSocketConfigBuilder

        frame = np.zeros((18, 32, 3), dtype=np.uint8)
        frame[4, 5] = [10, 20, 30]
        manager = DrawerManager(32, 18)
        manager.set_mode("paint")

        init_msg = InitialWebSocketConfigBuilder.build(
            {"width": 32, "height": 18},
            manager,
            frame,
        )

        assert init_msg["type"] == "config"
        assert init_msg["mode"] == "paint"
        assert init_msg["paint_frame"][((4 * 32) + 5) * 3:((4 * 32) + 5) * 3 + 3] == [10, 20, 30]


class TestBroadcast:
    """Tests for WebSocket broadcast helper."""

    def test_broadcast_sends_to_clients(self):
        """broadcast should send message to all connected clients."""
        import asyncio
        from aurora_web.main import broadcast, connected_clients

        async def run_test():
            # Create mock WebSocket clients
            ws1 = AsyncMock()
            ws2 = AsyncMock()
            connected_clients.clear()
            connected_clients.add(ws1)
            connected_clients.add(ws2)

            await broadcast('{"type": "test"}')

            ws1.send_text.assert_called_once_with('{"type": "test"}')
            ws2.send_text.assert_called_once_with('{"type": "test"}')

            connected_clients.clear()

        asyncio.run(run_test())

    def test_broadcast_removes_disconnected(self):
        """broadcast should remove clients that fail to send."""
        import asyncio
        from aurora_web.main import broadcast, connected_clients

        async def run_test():
            # Create mock clients - one fails
            ws_good = AsyncMock()
            ws_bad = AsyncMock()
            ws_bad.send_text.side_effect = Exception("Connection closed")

            connected_clients.clear()
            connected_clients.add(ws_good)
            connected_clients.add(ws_bad)

            await broadcast('{"type": "test"}')

            # Good client should remain, bad client should be removed
            assert ws_good in connected_clients
            assert ws_bad not in connected_clients

            connected_clients.clear()

        asyncio.run(run_test())
