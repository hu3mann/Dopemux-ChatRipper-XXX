"""Offline tests for the shipped constrained MCP loader."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from chatx.constrained_dynamic_loader import ConstrainedDynamicLoader


@pytest.fixture
def configured_loader(tmp_path: Path) -> ConstrainedDynamicLoader:
    config = tmp_path / "registry.json"
    servers = [
        {
            "name": name,
            "command": "unused",
            "args": [],
            "env": {},
            "patterns": patterns,
            "transport": "stdio",
        }
        for name, patterns in [
            ("fixture-files", ["files", "read"]),
            ("fixture-search", ["search"]),
        ]
    ]
    config.write_text(json.dumps({"servers": servers}))
    return ConstrainedDynamicLoader(config_path=config, enable_logging=False)


def test_registry_maps_exact_and_prefix_patterns_without_activation(
    configured_loader: ConstrainedDynamicLoader,
) -> None:
    assert configured_loader.get_servers_for_pattern("files") == ["fixture-files"]
    assert configured_loader.get_servers_for_pattern("fil") == ["fixture-files"]
    assert configured_loader.get_servers_for_pattern("search") == ["fixture-search"]
    assert configured_loader.get_servers_for_pattern("unknown") == []
    assert configured_loader.get_active_servers() == {}


def test_unapproved_server_is_rejected_before_connecting(
    configured_loader: ConstrainedDynamicLoader, monkeypatch: pytest.MonkeyPatch
) -> None:
    connect = Mock()
    monkeypatch.setattr(configured_loader, "_create_sse_session", connect)

    assert configured_loader.activate_server("unapproved") is False

    connect.assert_not_called()
    assert configured_loader.get_active_servers() == {}
    assert configured_loader.get_stats()["failed_activations"] == 1


def test_stdio_activation_is_reused_and_can_be_deactivated(
    configured_loader: ConstrainedDynamicLoader, monkeypatch: pytest.MonkeyPatch
) -> None:
    connect = Mock()
    monkeypatch.setattr(configured_loader, "_create_sse_session", connect)

    assert configured_loader.activate_server("fixture-files") is True
    assert configured_loader.activate_server("fixture-files") is True

    known_server = configured_loader.get_active_servers()["fixture-files"]
    assert known_server["request_count"] == 2
    assert known_server["config"]["transport"] == "stdio"
    connect.assert_not_called()
    assert configured_loader.get_stats()["successful_activations"] == 2

    configured_loader.deactivate_server("fixture-files")
    assert configured_loader.get_active_servers() == {}
