"""Scope types (core/07 Stage A).

Value objects only. The registry and resolver that produce a
:class:`ResolvedScope` are services and live in ``never4ga.context.scope``.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from pathlib import PurePath

from never4ga.domain.document import VaultPath
from never4ga.domain.identity import ConceptId
from never4ga.domain.provenance import AcquisitionReason

__all__ = ["ResolvedScope", "ScopeKind", "ScopeRequest", "WorkspaceMapping"]


class ScopeKind(enum.StrEnum):
    """What a scope is: a workspace, or a life area.

    A life area is a scope and never a workspace (core/01 section 7, core/02
    section 16.3). The values are the concept types of the two manifests, so
    the kind can be checked against the document a mapping names.
    """

    WORKSPACE = "workspace"
    LIFE_AREA = "life_area"


@dataclass(frozen=True, slots=True)
class ScopeRequest:
    """Deterministic inputs a caller can offer. All are optional."""

    cwd: PurePath | None = None
    repository_root: PurePath | None = None
    workspace_id: ConceptId | None = None


@dataclass(frozen=True, slots=True)
class WorkspaceMapping:
    """One registry entry: a scope, where it lives, and its place on this machine.

    The repository root and the folder are machine-local; the UUID is portable
    (core/05 section 9).

    The scope is a workspace unless ``kind`` says it is a life area, and the
    two fields named for a workspace then hold the area's id and the path of
    its `area.md`.
    """

    workspace_id: ConceptId
    workspace_path: VaultPath
    repository_root: PurePath | None = None
    parent_id: ConceptId | None = None
    #: A directory that is no repository and stands for the scope (core/04
    #: section 13): one holding several repositories, or documents kept
    #: outside Git. A field of its own rather than a second meaning for
    #: ``repository_root``, so that everything written into a repository, and
    #: everything read from one, never mistakes a plain folder for it.
    folder: PurePath | None = None
    kind: ScopeKind = ScopeKind.WORKSPACE
    #: Whether this repository's agent contract is part of what it *ships*.
    #:
    #: details/agent-instruction-layering.md section 8. The default is False,
    #: which means the repository gets a generated, gitignored pointer like
    #: every other. True means it authors and tracks its own `AGENTS.md`, and
    #: Never4gA writes no pointer into it at all.
    #:
    #: It is a field here rather than a name in the sync engine on purpose: a
    #: special case in the registry is a row, and a special case in the engine
    #: is a branch that grows a second one.
    ships_agent_contract: bool = False

    def __post_init__(self) -> None:
        if self.repository_root is not None and self.folder is not None:
            raise ValueError(
                "a mapping names a repository or a plain folder, never both: "
                f"{self.repository_root} and {self.folder}"
            )


@dataclass(frozen=True, slots=True)
class ResolvedScope:
    """The mechanically determined scope for a context request.

    ``workspace_id`` and ``workspace_path`` name a life area and its `area.md`
    when ``kind`` says so.
    """

    workspace_id: ConceptId
    workspace_path: VaultPath
    reason: AcquisitionReason
    parent_chain: tuple[ConceptId, ...] = ()
    repository_root: PurePath | None = None
    #: The mapped plain folder the scope resolved through, when it was one.
    folder: PurePath | None = None
    kind: ScopeKind = ScopeKind.WORKSPACE
