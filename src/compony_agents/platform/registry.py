"""Allowlisted business-module manifests and deployment selection."""

import tomllib
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

WORKFLOW_MODULES = {
    "resume.pdf_parse": "resume",
    "resume.batch_parse": "resume",
}
WORKFLOW_SUBAGENT_MODULES = {
    "resume.pdf_parse": "resume",
    "resume.batch_parse": "resume",
}
WORKFLOW_SUBAGENTS = {
    "resume.pdf_parse": "resume_parser",
    "resume.batch_parse": "resume_batch_parser",
}


class ModuleManifest(BaseModel):
    """Deployable business-module metadata; executable factories remain allowlisted in code."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    version: str = Field(min_length=1)
    description: str = Field(min_length=1)
    enabled: bool = True
    agent_domain: str | None = None
    memory_enabled: bool = True
    workflows: list[str] = Field(default_factory=list)
    background_workflows: list[str] = Field(default_factory=list)
    mcp_tools: dict[str, list[str]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_mcp_tools(self) -> Self:
        if any(not names for names in self.mcp_tools.values()):
            raise ValueError("MCP server allowlists must include at least one tool.")
        if any(not name for names in self.mcp_tools.values() for name in names):
            raise ValueError("MCP tool names must not be empty.")
        return self


def discover_modules(
    root: Path | str,
    enabled_modules: str = "*",
) -> list[ModuleManifest]:
    """Load enabled module manifests, applying an optional deployment allowlist."""
    module_root = Path(root)
    if not module_root.exists():
        return []
    if not module_root.is_dir():
        raise NotADirectoryError(f"Module configuration path is not a directory: {module_root}")

    discovered: dict[str, ModuleManifest] = {}
    for manifest_path in sorted(module_root.glob("*/module.toml")):
        manifest_data = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
        manifest = ModuleManifest.model_validate(manifest_data)
        if manifest.id != manifest_path.parent.name:
            raise ValueError(
                f"Module id {manifest.id!r} must match its directory {manifest_path.parent.name!r}."
            )
        if manifest.id in discovered:
            raise ValueError(f"Duplicate module id: {manifest.id}")
        discovered[manifest.id] = manifest

    requested = {name.strip() for name in enabled_modules.split(",") if name.strip()}
    if not requested or "*" in requested:
        selected = [module for module in discovered.values() if module.enabled]
        _validate_module_workflows(selected)
        return selected

    unknown_modules = requested - discovered.keys()
    if unknown_modules:
        raise LookupError(f"Unknown module(s): {', '.join(sorted(unknown_modules))}")
    disabled_modules = {name for name in requested if not discovered[name].enabled}
    if disabled_modules:
        raise ValueError(f"Module(s) are disabled: {', '.join(sorted(disabled_modules))}")
    selected = [discovered[name] for name in sorted(requested)]
    _validate_module_workflows(selected)
    return selected


def _validate_module_workflows(modules: list[ModuleManifest]) -> None:
    for module in modules:
        for workflow_id in module.workflows:
            registered_module = WORKFLOW_SUBAGENT_MODULES.get(workflow_id)
            if registered_module is None:
                raise LookupError(
                    f"Workflow {workflow_id!r} has no registered domain workflow subagent."
                )
            if registered_module != module.id:
                raise ValueError(
                    f"Workflow {workflow_id!r} is registered for module "
                    f"{registered_module!r}, not {module.id!r}."
                )
        for workflow_id in module.background_workflows:
            registered_module = WORKFLOW_MODULES.get(workflow_id)
            if registered_module is None:
                raise LookupError(
                    f"Background workflow {workflow_id!r} in module {module.id!r} "
                    "has no registered worker."
                )
            if registered_module != module.id:
                raise ValueError(
                    f"Workflow {workflow_id!r} is registered for module "
                    f"{registered_module!r}, not {module.id!r}."
                )
