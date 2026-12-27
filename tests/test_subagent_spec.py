"""Business contract tests: the SUBAGENTS declaration is the single source of truth.

These tests exist to prove the constraints actually fire. A validation that no test
can trigger is not a constraint — it is dead code that makes the next business author
believe they are covered.
"""

from types import SimpleNamespace

import pytest

from compony_agents.subagents import spec
from compony_agents.subagents.resume import business as resume_business
from compony_agents.subagents.spec import SubagentSpec


def _sync_specs() -> list[SubagentSpec]:
    return [
        SubagentSpec(name="advisor", description="Answers policy questions.", mode="agent"),
        SubagentSpec(
            name="intake",
            description="Runs the intake DAG.",
            mode="workflow",
            graph_id="talent.intake_run",
        ),
        SubagentSpec(
            name="bulk_scan",
            description="Fans out over candidates from interpreter code.",
            mode="dynamic",
        ),
    ]


def _async_specs() -> list[SubagentSpec]:
    return [
        SubagentSpec(
            name="intake",
            description="Runs the intake DAG.",
            mode="workflow",
            background=True,
            graph_id="talent.intake_run",
            async_name="talent-async-intake",
            async_description="Run intake in the background.",
        ),
        SubagentSpec(
            name="bulk_scan",
            description="Fans out over candidates from interpreter code.",
            mode="dynamic",
            background=True,
        ),
    ]


def test_views_are_derived_from_one_declaration() -> None:
    sync_specs = _sync_specs()
    workflow = spec.workflow_map("talent", sync_specs)
    assistants = spec.async_assistants("talent", sync_specs)

    # A sync business exposes compiled graphs under its domain agent.
    assert workflow == {"talent.intake_run": "intake", "talent.bulk_scan": "bulk_scan"}
    assert assistants == []

    async_specs = _async_specs()
    workflow = spec.workflow_map("talent", async_specs)
    assistants = spec.async_assistants("talent", async_specs)

    # An async business exposes carrier-backed tasks, never duplicate sync graphs.
    assert workflow == {}
    assert [(a["name"], a["graph_id"]) for a in assistants] == [
        ("talent-async-intake", "talent.intake_run"),
        ("talent-async-bulk_scan", "talent.bulk_scan"),
    ]
    assert assistants[0]["description"] == "Run intake in the background."
    assert assistants[1]["description"] == "Fans out over candidates from interpreter code."


def test_graph_id_defaults_to_the_business_namespace() -> None:
    one = SubagentSpec(name="scorer", description="Scores candidates.")

    assert spec.graph_id_for("talent", one) == "talent.scorer"
    assert spec.async_name_for("talent", one) == "talent-async-scorer"


def test_native_async_fields_pass_through_only_when_declared() -> None:
    assistants = spec.async_assistants(
        "talent",
        [
            SubagentSpec(
                name="long",
                description="Long job.",
                background=True,
                launch_mode="fork",
                update_strategy="enqueue",
                webhook="https://hooks.test/done",
                notify_parent=False,
            ),
            SubagentSpec(name="plain", description="Plain job.", background=True),
        ],
    )

    # deepagents semantics are forwarded verbatim, not reinterpreted.
    assert assistants[0]["mode"] == "fork"
    assert assistants[0]["update_strategy"] == "enqueue"
    assert assistants[0]["webhook"] == "https://hooks.test/done"
    assert assistants[0]["notify_parent"] is False
    # An undeclared field is absent, so the native default stays in charge.
    assert not {"mode", "update_strategy", "webhook", "notify_parent"} & assistants[1].keys()


def test_dynamic_mode_is_what_needs_the_interpreter() -> None:
    assert spec.needs_interpreter(_sync_specs()) is True
    assert spec.needs_interpreter([SubagentSpec("x", "x", mode="workflow")]) is False


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        (SubagentSpec(name="dup", description="a", graph_id="shared"), "must be namespaced"),
        (SubagentSpec(name="", description="a"), "empty name"),
        (SubagentSpec(name="x", description="  "), "empty description"),
        (SubagentSpec(name="x", description="a", mode="pipeline"), "unknown mode"),  # type: ignore[arg-type]
    ],
)
def test_validate_specs_rejects_broken_declarations(bad: SubagentSpec, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        spec.validate_specs("talent", [bad])


def test_validate_specs_rejects_collisions_within_a_business() -> None:
    duplicated_name = [
        SubagentSpec(name="a", description="one"),
        SubagentSpec(name="a", description="two"),
    ]
    with pytest.raises(ValueError, match="declared twice"):
        spec.validate_specs("talent", duplicated_name)

    duplicated_graph = [
        SubagentSpec(name="a", description="one", graph_id="talent.same"),
        SubagentSpec(name="b", description="two", graph_id="talent.same"),
    ]
    with pytest.raises(ValueError, match="graph_id"):
        spec.validate_specs("talent", duplicated_graph)

    duplicated_async = [
        SubagentSpec(name="a", description="one", background=True, async_name="talent-async-x"),
        SubagentSpec(name="b", description="two", background=True, async_name="talent-async-x"),
    ]
    with pytest.raises(ValueError, match="async name"):
        spec.validate_specs("talent", duplicated_async)


def test_validate_specs_rejects_mixed_sync_and_async_registration() -> None:
    with pytest.raises(ValueError, match="mixes synchronous and asynchronous"):
        spec.validate_specs(
            "talent",
            [
                SubagentSpec(name="sync", description="Sync task."),
                SubagentSpec(name="async", description="Async task.", background=True),
            ],
        )


def test_validate_specs_forces_namespacing_across_businesses() -> None:
    # Two businesses both declaring a bare "parse" would silently share one assistant id.
    with pytest.raises(ValueError, match="must be namespaced as 'talent\\.<workflow>'"):
        spec.validate_specs("talent", [SubagentSpec(name="a", description="x", graph_id="parse")])


def _module(specs: list[SubagentSpec] | None = None, **attrs: object) -> SimpleNamespace:
    base = {"NAME": "talent", "SUBAGENTS": _sync_specs() if specs is None else specs}
    base.update(attrs)
    return SimpleNamespace(**base)  # type: ignore[arg-type]


def test_validate_sync_graphs_reports_both_directions_of_drift() -> None:
    module = _module()
    ok = {"intake", "bulk_scan"}
    spec.validate_sync_graphs(module, ok)  # no raise

    with pytest.raises(RuntimeError, match="declared but not provided: bulk_scan"):
        spec.validate_sync_graphs(module, {"intake"})

    with pytest.raises(RuntimeError, match="provided but not declared: mystery"):
        spec.validate_sync_graphs(module, {*ok, "mystery"})


def test_validate_task_handlers_keeps_the_carrier_honest() -> None:
    module = _module(_async_specs())
    handlers = {"talent.intake_run": object(), "talent.bulk_scan": object()}
    spec.validate_task_handlers(module, handlers)  # no raise

    # A declared background run with no handler = "Unknown assistant" at first use.
    with pytest.raises(RuntimeError, match="declared but not provided: talent.bulk_scan"):
        spec.validate_task_handlers(module, {"talent.intake_run": object()})

    # A handler nobody declared is unreachable and squats an assistant id.
    with pytest.raises(RuntimeError, match="provided but not declared: talent.ghost"):
        spec.validate_task_handlers(
            module,
            {**handlers, "talent.ghost": object()},  # type: ignore[dict-item]
        )


def test_stubs_without_a_declaration_are_left_alone() -> None:
    # A business that predates SUBAGENTS (or a test stub) must not fail assembly.
    legacy = SimpleNamespace(NAME="talent")
    spec.validate_sync_graphs(legacy, {"anything"})
    spec.validate_task_handlers(legacy, {"talent.anything": object()})
    assert spec.specs_of(legacy) == []


def test_resume_declares_and_derives_instead_of_hand_keeping_two_tables() -> None:
    specs = spec.specs_of(resume_business)
    assert [entry.name for entry in specs] == ["resume_parser", "resume_batch_parser"]
    assert all(entry.background for entry in specs)

    # The module constants are views of SUBAGENTS, so they cannot drift from it.
    assert resume_business.WORKFLOW_SUBAGENTS == {}
    assert resume_business.WORKFLOW_SUBAGENTS == spec.workflow_map("resume", specs)
    assert resume_business.ASYNC_ASSISTANTS == spec.async_assistants("resume", specs)
    assert {a["graph_id"] for a in resume_business.ASYNC_ASSISTANTS} == {
        "resume.pdf_parse",
        "resume.batch_parse",
    }
    spec.validate_specs("resume", specs)


def test_resume_sync_graphs_match_their_declaration(build_model: object) -> None:
    # Real assertion on real builders: the declaration and the compiled subagents
    # must agree, or the supervisor advertises a delegation target that is not there.
    built = resume_business.workflow_subagents(build_model)  # type: ignore[arg-type]

    spec.validate_sync_graphs(resume_business, {item["name"] for item in built})
    assert built == []
    assert spec.graph_subagent_names("resume", spec.specs_of(resume_business)) == set()


def test_resume_task_handlers_serve_exactly_the_background_declaration(
    build_model: object,
) -> None:
    handlers = resume_business.task_handlers(build_model, None)  # type: ignore[arg-type]

    # A rename in tasks.py breaks here, not on a user's async run.
    spec.validate_task_handlers(resume_business, handlers)
    assert set(handlers) == spec.background_graph_ids("resume", spec.specs_of(resume_business))
