from pathlib import Path
from types import SimpleNamespace

import pytest

from compony_agents.agents import mcp as mcp_client
from compony_agents.agents.mcp import load_mcp_tools


@pytest.mark.asyncio
async def test_load_mcp_tools_returns_empty_for_no_servers(tmp_path) -> None:
    config_path = tmp_path / "servers.toml"
    config_path.write_text("[servers]\n", encoding="utf-8")

    assert await load_mcp_tools(config_path) == []


@pytest.mark.asyncio
async def test_load_mcp_tools_uses_packaged_config_by_default(tmp_path, monkeypatch) -> None:
    config_path = tmp_path / "servers.toml"
    config_path.write_text("[servers]\n", encoding="utf-8")
    monkeypatch.setattr(
        mcp_client,
        "get_settings",
        lambda: SimpleNamespace(mcp_config_path=config_path),
    )

    assert await load_mcp_tools() == []


def test_mcp_server_config_uses_settings_default_for_resume_url(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = tmp_path / "servers.toml"
    config_path.write_text(
        "[servers.resume]\n"
        'transport = "streamable_http"\n'
        'url = "${RESUME_MCP_URL}"\n'
        "\n"
        "[servers.resume.headers]\n"
        'x-litellm-api-key = "Bearer ${LITELLM_MASTER_KEY}"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        mcp_client,
        "get_settings",
        lambda: SimpleNamespace(
            mcp_config_path=config_path,
            resume_mcp_url="http://resume-mcp.test/mcp",
            litellm_master_key="test-key",
        ),
    )

    config = mcp_client.load_mcp_server_config("resume")
    assert config["url"] == "http://resume-mcp.test/mcp"
    assert config["headers"] == {"x-litellm-api-key": "Bearer test-key"}
