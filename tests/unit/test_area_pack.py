"""A startup scoped to a life area (core/07 section 10).

A folder mapped to a life area resolves to the area, and the pack is the
area's: its page, the workspaces under it by name, and the documents the area
itself owns -- open goals, decisions, open plans, open tasks and recent logs.
A workspace under the area keeps its own state for a session that starts
there, and reference material is found by searching for it.
"""

from __future__ import annotations

from pathlib import PurePosixPath

import pytest

from never4ga.adapters.fakes import InMemoryMetadataIndex
from never4ga.context.assembler import StartupContextAssembler
from never4ga.context.scope import MechanicalScopeResolver, WorkspaceRegistry
from never4ga.domain.context import (
    ContextBudget,
    ContextDepth,
    ContextItem,
    ContextRequest,
    PackCategory,
)
from never4ga.domain.document import VaultPath
from never4ga.domain.identity import ConceptId
from never4ga.domain.provenance import ReasonCode
from never4ga.domain.scope import ScopeKind, ScopeRequest, WorkspaceMapping
from never4ga.ports.metadata_index import MetadataRecord

AREA = ConceptId.new()
OTHER_AREA = ConceptId.new()
COURSE = ConceptId.new()
FINISHED_COURSE = ConceptId.new()
ARCHIVED_COURSE = ConceptId.new()
GRANDCHILD = ConceptId.new()
ELSEWHERE = ConceptId.new()
STANDARD = ConceptId.new()
GOAL = ConceptId.new()
DONE_GOAL = ConceptId.new()
DECISION = ConceptId.new()
PLAN = ConceptId.new()
TASK = ConceptId.new()
OLD_LOG = ConceptId.new()
NEW_LOG = ConceptId.new()
RESOURCE = ConceptId.new()
COURSE_CONTEXT = ConceptId.new()
COURSE_DECISION = ConceptId.new()
OTHER_AREAS_GOAL = ConceptId.new()

FOLDER = PurePosixPath("/home/user/Life/Education")

_RECORDS: tuple[tuple[ConceptId, str, str, str, ConceptId | None, str | None, dict[str, str]], ...]
_RECORDS = (
    (AREA, "life_area", "Education", "20_Life/Education/area.md", None, "active", {}),
    (
        COURSE,
        "workspace",
        "Botany 201",
        "20_Life/Education/Workspaces/Botany-201/workspace.md",
        None,
        "active",
        {"parent": str(AREA), "description": "The spring course on plant structure."},
    ),
    (
        FINISHED_COURSE,
        "workspace",
        "Algebra 101",
        "20_Life/Education/Workspaces/Algebra-101/workspace.md",
        None,
        "completed",
        {"parent": str(AREA)},
    ),
    (
        ARCHIVED_COURSE,
        "workspace",
        "Latin 100",
        "90_Archive/Latin-100/workspace.md",
        None,
        "archived",
        {"parent": str(AREA)},
    ),
    (
        GRANDCHILD,
        "workspace",
        "Botany 201 Lab",
        "20_Life/Education/Workspaces/Botany-201/Workspaces/Lab/workspace.md",
        None,
        "active",
        {"parent": str(COURSE)},
    ),
    (
        ELSEWHERE,
        "workspace",
        "Studio",
        "10_Workspaces/Studio/workspace.md",
        None,
        "active",
        {},
    ),
    (STANDARD, "standard", "Conduct", "50_System/Standards/conduct.md", None, None, {}),
    (GOAL, "goal", "Finish the degree", "20_Life/Education/Goals/degree.md", AREA, "active", {}),
    (
        DONE_GOAL,
        "goal",
        "Enrol",
        "20_Life/Education/Goals/enrol.md",
        AREA,
        "achieved",
        {},
    ),
    (
        DECISION,
        "decision",
        "A course is a workspace",
        "20_Life/Education/Decisions/a-course-is-a-workspace.md",
        AREA,
        "accepted",
        {},
    ),
    (PLAN, "plan", "Year two", "20_Life/Education/Plans/year-two.md", AREA, "active", {}),
    (TASK, "task", "Order transcripts", "20_Life/Education/Tasks/transcripts.md", AREA, "open", {}),
    (
        OLD_LOG,
        "activity_log",
        "Registered for spring",
        "20_Life/Education/Logs/2031/2031-01-05_registered.md",
        AREA,
        None,
        {"occurred_at": "2031-01-05T10:00:00+00:00"},
    ),
    (
        NEW_LOG,
        "activity_log",
        "Met the advisor",
        "20_Life/Education/Logs/2031/2031-02-01_advisor.md",
        AREA,
        None,
        {"occurred_at": "2031-02-01T10:00:00+00:00"},
    ),
    (
        RESOURCE,
        "resource",
        "Degree requirements",
        "20_Life/Education/degree-requirements.md",
        AREA,
        None,
        {},
    ),
    (
        COURSE_CONTEXT,
        "context",
        "Course State",
        "20_Life/Education/Workspaces/Botany-201/Context/course-state.md",
        COURSE,
        None,
        {},
    ),
    (
        COURSE_DECISION,
        "decision",
        "Lab reports are typed",
        "20_Life/Education/Workspaces/Botany-201/Decisions/lab-reports.md",
        COURSE,
        "accepted",
        {},
    ),
    (
        OTHER_AREAS_GOAL,
        "goal",
        "Run a marathon",
        "20_Life/Health/Goals/marathon.md",
        OTHER_AREA,
        "active",
        {},
    ),
)


@pytest.fixture
def metadata() -> InMemoryMetadataIndex:
    index = InMemoryMetadataIndex()
    for concept_id, concept_type, title, path, owner, lifecycle, extra in _RECORDS:
        index.upsert(
            MetadataRecord(
                concept_id=concept_id,
                concept_type=concept_type,
                path=VaultPath.parse(path),
                title=title,
                workspace_id=owner,
                lifecycle=lifecycle,
                extra=extra,
            )
        )
    return index


@pytest.fixture
def pack(metadata: InMemoryMetadataIndex) -> dict[ConceptId | None, ContextItem]:
    registry = WorkspaceRegistry()
    registry.register(
        WorkspaceMapping(
            workspace_id=AREA,
            workspace_path=VaultPath.parse("20_Life/Education/area.md"),
            folder=FOLDER,
            kind=ScopeKind.LIFE_AREA,
        )
    )
    assembled = StartupContextAssembler(
        resolver=MechanicalScopeResolver(registry), metadata_index=metadata
    ).assemble(
        ContextRequest(
            scope=ScopeRequest(cwd=FOLDER / "transcripts"),
            depth=ContextDepth.STARTUP,
            budget=ContextBudget(max_items=50, max_characters=100_000),
        )
    )
    assert assembled.scope.kind is ScopeKind.LIFE_AREA
    return {item.concept_id: item for item in assembled.items}


class TestTheAreaItself:
    def test_the_area_page_leads_and_is_called_what_it_is(
        self, pack: dict[ConceptId | None, ContextItem]
    ) -> None:
        first = min(pack.values(), key=lambda item: item.priority)
        assert first.concept_id == AREA
        assert first.category == PackCategory.LIFE_AREA

    def test_the_area_page_is_required_reading(
        self, pack: dict[ConceptId | None, ContextItem]
    ) -> None:
        assert pack[AREA].required

    def test_the_area_page_says_how_the_scope_was_found(
        self, pack: dict[ConceptId | None, ContextItem]
    ) -> None:
        assert pack[AREA].reason.code == ReasonCode.WORKSPACE_REQUIRED
        assert pack[AREA].reason.detail == "folder"

    def test_vault_wide_standards_bind_an_area_session_too(
        self, pack: dict[ConceptId | None, ContextItem]
    ) -> None:
        assert pack[STANDARD].required


class TestTheWorkspacesUnderIt:
    def test_each_workspace_under_the_area_is_named(
        self, pack: dict[ConceptId | None, ContextItem]
    ) -> None:
        assert pack[COURSE].category == PackCategory.CHILD
        assert pack[FINISHED_COURSE].category == PackCategory.CHILD

    def test_a_workspace_is_named_and_not_carried(
        self, pack: dict[ConceptId | None, ContextItem]
    ) -> None:
        # Its state is its own session's: starting in the workspace delivers it.
        assert pack[COURSE].body is None
        assert not pack[COURSE].required
        assert COURSE_CONTEXT not in pack
        assert COURSE_DECISION not in pack

    def test_a_workspace_carries_its_description_and_lifecycle(
        self, pack: dict[ConceptId | None, ContextItem]
    ) -> None:
        assert pack[COURSE].description == "active: The spring course on plant structure."
        assert pack[FINISHED_COURSE].description == "completed"

    def test_live_workspaces_come_before_finished_ones(
        self, pack: dict[ConceptId | None, ContextItem]
    ) -> None:
        assert pack[COURSE].priority < pack[FINISHED_COURSE].priority

    def test_the_workspaces_follow_the_area_page_and_precede_the_standards(
        self, pack: dict[ConceptId | None, ContextItem]
    ) -> None:
        assert pack[AREA].priority < pack[COURSE].priority < pack[STANDARD].priority

    def test_only_the_area_s_own_children_are_named(
        self, pack: dict[ConceptId | None, ContextItem]
    ) -> None:
        assert GRANDCHILD not in pack
        assert ELSEWHERE not in pack

    def test_an_archived_workspace_is_not_named(
        self, pack: dict[ConceptId | None, ContextItem]
    ) -> None:
        assert ARCHIVED_COURSE not in pack


class TestTheAreaSOwnDocuments:
    def test_open_work_and_rulings_are_carried(
        self, pack: dict[ConceptId | None, ContextItem]
    ) -> None:
        assert pack[GOAL].category == PackCategory.GOAL
        assert pack[DECISION].category == PackCategory.DECISION
        assert pack[DECISION].binding
        assert pack[PLAN].category == PackCategory.PLAN
        assert pack[TASK].category == PackCategory.TASK

    def test_finished_work_is_not(self, pack: dict[ConceptId | None, ContextItem]) -> None:
        assert DONE_GOAL not in pack

    def test_the_newest_log_is_the_handoff(self, pack: dict[ConceptId | None, ContextItem]) -> None:
        assert pack[NEW_LOG].required
        assert not pack[OLD_LOG].required

    def test_reference_material_is_not_carried(
        self, pack: dict[ConceptId | None, ContextItem]
    ) -> None:
        assert RESOURCE not in pack

    def test_another_area_s_documents_stay_out(
        self, pack: dict[ConceptId | None, ContextItem]
    ) -> None:
        assert OTHER_AREAS_GOAL not in pack


class TestAWorkspacePackIsUnchanged:
    def test_a_workspace_does_not_list_its_children(self, metadata: InMemoryMetadataIndex) -> None:
        registry = WorkspaceRegistry()
        registry.register(
            WorkspaceMapping(
                workspace_id=COURSE,
                workspace_path=VaultPath.parse(
                    "20_Life/Education/Workspaces/Botany-201/workspace.md"
                ),
                repository_root=PurePosixPath("/home/user/Life/Education/botany-201"),
                parent_id=AREA,
            )
        )
        assembled = StartupContextAssembler(
            resolver=MechanicalScopeResolver(registry), metadata_index=metadata
        ).assemble(
            ContextRequest(
                scope=ScopeRequest(cwd=PurePosixPath("/home/user/Life/Education/botany-201")),
                depth=ContextDepth.STARTUP,
                budget=ContextBudget(max_items=50, max_characters=100_000),
            )
        )
        categories = {item.concept_id: item.category for item in assembled.items}
        assert categories[COURSE] == PackCategory.WORKSPACE
        assert categories[AREA] == PackCategory.PARENT
        assert GRANDCHILD not in categories
