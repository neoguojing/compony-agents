from pathlib import Path

import pytest

from compony_agents.agents.registry import discover_agents, load_agent


def test_discover_agents_includes_subagents_and_skills(tmp_path: Path) -> None:
    domain = tmp_path / "billing"
    (domain / "subagents" / "refunds").mkdir(parents=True)
    (domain / "skills" / "invoice_review").mkdir(parents=True)
    (domain / "agent.md").write_text("Billing instructions", encoding="utf-8")
    (domain / "subagents" / "refunds" / "agent.md").write_text("Refund help", encoding="utf-8")
    (domain / "skills" / "invoice_review" / "SKILL.md").write_text("Review invoices")

    [agent] = discover_agents(tmp_path)

    assert agent.domain == "billing"
    assert agent.instructions == "Billing instructions"
    assert agent.subagents == ("refunds",)
    assert agent.skills == ("invoice_review",)
    assert load_agent(tmp_path, "billing") == agent


def test_discover_agents_returns_empty_for_missing_directory(tmp_path: Path) -> None:
    assert discover_agents(tmp_path / "missing") == []


def test_load_agent_raises_for_unknown_domain(tmp_path: Path) -> None:
    with pytest.raises(LookupError, match="unknown"):
        load_agent(tmp_path, "unknown")
