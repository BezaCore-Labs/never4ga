"""A plain folder maps to a workspace or a life area (core/04 sections 12 and 13).

A directory that is no repository can stand for a workspace: one holding
several repositories, or documents kept outside Git. A working directory in no
repository resolves to the longest mapped folder above it. A repository inside
a mapped folder is still a repository: it resolves through its own mapping, and
is never handed the folder's workspace for sitting there.
"""

from __future__ import annotations

from pathlib import PurePath

import pytest

from never4ga.adapters.fakes import (
    FakeRepositoryLocator,
    InMemoryDocumentStore,
    InMemoryWorkspaceMappingStore,
)
from never4ga.context.scope import MechanicalScopeResolver, WorkspaceRegistry
from never4ga.domain.document import StoredDocument, VaultPath
from never4ga.domain.identity import ConceptId
from never4ga.domain.scope import ScopeKind, ScopeRequest, WorkspaceMapping
from never4ga.errors import FolderMappingError, ScopeResolutionError
from never4ga.services.workspaces import WorkspaceService

STUDIO = ConceptId.new()
PRODUCT = ConceptId.new()
GARDEN = ConceptId.new()

STUDIO_PATH = VaultPath.parse("10_Workspaces/Studio/workspace.md")
PRODUCT_PATH = VaultPath.parse("10_Workspaces/Studio/Workspaces/Product/workspace.md")
GARDEN_PATH = VaultPath.parse("20_Life/Garden/area.md")

STUDIO_FOLDER = PurePath("/home/user/Projects/Studio")
PRODUCT_REPO = STUDIO_FOLDER / "product"
STRAY_REPO = STUDIO_FOLDER / "someone-elses-clone"
GARDEN_FOLDER = PurePath("/home/user/Life/Garden")


def folder_mapping(
    scope: ConceptId = STUDIO,
    path: VaultPath = STUDIO_PATH,
    folder: PurePath = STUDIO_FOLDER,
    kind: ScopeKind = ScopeKind.WORKSPACE,
) -> WorkspaceMapping:
    return WorkspaceMapping(workspace_id=scope, workspace_path=path, folder=folder, kind=kind)


PRODUCT_MAPPING = WorkspaceMapping(
    workspace_id=PRODUCT,
    workspace_path=PRODUCT_PATH,
    repository_root=PRODUCT_REPO,
    parent_id=STUDIO,
)


class TestAMapping:
    def test_a_mapping_names_a_repository_or_a_folder_and_never_both(self) -> None:
        with pytest.raises(ValueError, match="both"):
            WorkspaceMapping(
                workspace_id=STUDIO,
                workspace_path=STUDIO_PATH,
                repository_root=PRODUCT_REPO,
                folder=STUDIO_FOLDER,
            )


class TestTheRegistry:
    @pytest.fixture
    def registry(self) -> WorkspaceRegistry:
        registry = WorkspaceRegistry()
        registry.register(folder_mapping())
        registry.register(PRODUCT_MAPPING)
        return registry

    def test_a_folder_is_not_a_repository_root(self, registry: WorkspaceRegistry) -> None:
        # `resolve_path` answers for repositories. A folder mapping reaching it
        # would hand every repository under the folder the folder's workspace.
        assert registry.resolve_path(STRAY_REPO) is None

    def test_a_path_inside_a_mapped_folder_finds_it(self, registry: WorkspaceRegistry) -> None:
        found = registry.resolve_folder(STUDIO_FOLDER / "notes" / "2031")
        assert found is not None
        assert found.workspace_id == STUDIO

    def test_the_longest_mapped_folder_wins(self, registry: WorkspaceRegistry) -> None:
        registry.register(
            folder_mapping(GARDEN, GARDEN_PATH, STUDIO_FOLDER / "Garden", ScopeKind.LIFE_AREA)
        )
        found = registry.resolve_folder(STUDIO_FOLDER / "Garden" / "beds")
        assert found is not None
        assert found.workspace_id == GARDEN

    def test_a_path_outside_every_folder_finds_nothing(self, registry: WorkspaceRegistry) -> None:
        assert registry.resolve_folder(PurePath("/home/user/Downloads")) is None

    def test_a_workspace_may_have_a_folder_and_a_repository(self) -> None:
        registry = WorkspaceRegistry()
        registry.register(folder_mapping(PRODUCT, PRODUCT_PATH, STUDIO_FOLDER / "Product"))
        registry.register(PRODUCT_MAPPING)
        assert registry.resolve_path(PRODUCT_REPO) is not None
        assert registry.resolve_folder(STUDIO_FOLDER / "Product") is not None

    def test_registering_the_same_folder_again_replaces_its_entry(self) -> None:
        registry = WorkspaceRegistry()
        registry.register(folder_mapping())
        registry.register(folder_mapping())
        registry.register(folder_mapping(folder=PurePath("/home/user/Documents/Studio")))
        found = registry.resolve_folder(STUDIO_FOLDER)
        assert found is not None
        assert registry.resolve_folder(PurePath("/home/user/Documents/Studio/x")) is not None


class TestTheMechanicalResolver:
    @pytest.fixture
    def resolver(self) -> MechanicalScopeResolver:
        registry = WorkspaceRegistry()
        registry.register(folder_mapping())
        registry.register(PRODUCT_MAPPING)
        registry.register(folder_mapping(GARDEN, GARDEN_PATH, GARDEN_FOLDER, ScopeKind.LIFE_AREA))
        return MechanicalScopeResolver(registry)

    def test_a_cwd_inside_a_mapped_folder_resolves_its_workspace(
        self, resolver: MechanicalScopeResolver
    ) -> None:
        scope = resolver.resolve(ScopeRequest(cwd=STUDIO_FOLDER / "notes"))
        assert scope.workspace_id == STUDIO
        assert scope.reason.detail == "folder"
        assert scope.folder == STUDIO_FOLDER
        assert scope.repository_root is None

    def test_a_repository_mapping_outranks_the_folder_around_it(
        self, resolver: MechanicalScopeResolver
    ) -> None:
        scope = resolver.resolve(ScopeRequest(cwd=PRODUCT_REPO / "src"))
        assert scope.workspace_id == PRODUCT
        assert scope.folder is None

    def test_an_explicit_repository_root_never_resolves_through_a_folder(
        self, resolver: MechanicalScopeResolver
    ) -> None:
        with pytest.raises(ScopeResolutionError):
            resolver.resolve(ScopeRequest(repository_root=STRAY_REPO))

    def test_a_folder_mapped_to_a_life_area_resolves_as_one(
        self, resolver: MechanicalScopeResolver
    ) -> None:
        scope = resolver.resolve(ScopeRequest(cwd=GARDEN_FOLDER / "seed-orders"))
        assert scope.workspace_id == GARDEN
        assert scope.kind is ScopeKind.LIFE_AREA

    def test_a_workspace_scope_says_so(self, resolver: MechanicalScopeResolver) -> None:
        assert resolver.resolve(ScopeRequest(cwd=STUDIO_FOLDER)).kind is ScopeKind.WORKSPACE

    def test_a_life_area_resolves_by_its_id(self, resolver: MechanicalScopeResolver) -> None:
        scope = resolver.resolve(ScopeRequest(workspace_id=GARDEN))
        assert scope.kind is ScopeKind.LIFE_AREA
        assert scope.folder == GARDEN_FOLDER


def _manifest(concept_id: ConceptId, path: VaultPath, concept_type: str) -> StoredDocument:
    return StoredDocument(
        concept_id=concept_id,
        path=path,
        frontmatter={"id": str(concept_id), "type": concept_type, "title": "T"},
        body="",
    )


@pytest.fixture
def locator() -> FakeRepositoryLocator:
    return FakeRepositoryLocator(roots=[PRODUCT_REPO, STRAY_REPO], hidden=[PurePath("/tmp/gone")])


@pytest.fixture
def store() -> InMemoryWorkspaceMappingStore:
    return InMemoryWorkspaceMappingStore([folder_mapping(), PRODUCT_MAPPING])


@pytest.fixture
def service(
    store: InMemoryWorkspaceMappingStore, locator: FakeRepositoryLocator
) -> WorkspaceService:
    return WorkspaceService(store, locator)


class TestResolvingFromAPlainFolder:
    def test_a_cwd_in_no_repository_resolves_the_folder_above_it(
        self, service: WorkspaceService
    ) -> None:
        scope = service.resolve(ScopeRequest(cwd=STUDIO_FOLDER / "notes")).scope
        assert scope.workspace_id == STUDIO
        assert scope.folder == STUDIO_FOLDER

    def test_the_folder_itself_resolves(self, service: WorkspaceService) -> None:
        assert service.resolve(ScopeRequest(cwd=STUDIO_FOLDER)).scope.workspace_id == STUDIO

    def test_a_mapped_repository_inside_the_folder_resolves_to_itself(
        self, service: WorkspaceService
    ) -> None:
        scope = service.resolve(ScopeRequest(cwd=PRODUCT_REPO / "src")).scope
        assert scope.workspace_id == PRODUCT
        assert scope.repository_root == PRODUCT_REPO

    def test_an_unmapped_repository_inside_the_folder_is_not_given_its_workspace(
        self, service: WorkspaceService
    ) -> None:
        with pytest.raises(ScopeResolutionError) as refusal:
            service.resolve(ScopeRequest(cwd=STRAY_REPO / "src"))
        # The refusal says what is around it, so nobody wonders why the folder
        # resolved a moment ago and this does not.
        assert str(STUDIO_FOLDER) in str(refusal.value)
        assert str(STUDIO_PATH) in str(refusal.value)

    def test_a_folder_outside_every_mapping_is_not_guessed(self, service: WorkspaceService) -> None:
        with pytest.raises(ScopeResolutionError):
            service.resolve(ScopeRequest(cwd=PurePath("/home/user/Downloads")))

    def test_a_folder_mapped_from_another_vault_does_not_resolve(
        self, store: InMemoryWorkspaceMappingStore, locator: FakeRepositoryLocator
    ) -> None:
        service = WorkspaceService(store, locator, documents=InMemoryDocumentStore())
        with pytest.raises(ScopeResolutionError, match="does not hold"):
            service.resolve(ScopeRequest(cwd=STUDIO_FOLDER))


class TestMappingAFolder:
    def test_a_plain_folder_is_recorded(
        self, service: WorkspaceService, store: InMemoryWorkspaceMappingStore
    ) -> None:
        store.save([])
        mapping = service.map_folder(scope_id=STUDIO, scope_path=STUDIO_PATH, folder=STUDIO_FOLDER)
        assert mapping.folder == STUDIO_FOLDER
        assert mapping.repository_root is None
        assert tuple(store.load()) == (mapping,)

    def test_a_folder_inside_a_repository_is_refused(self, service: WorkspaceService) -> None:
        # Resolution inside a repository goes by the repository, so a folder
        # mapped there would never be consulted.
        with pytest.raises(FolderMappingError, match="repository"):
            service.map_folder(
                scope_id=STUDIO, scope_path=STUDIO_PATH, folder=PRODUCT_REPO / "docs"
            )

    def test_a_folder_that_is_not_there_is_refused(self, service: WorkspaceService) -> None:
        with pytest.raises(FolderMappingError, match="does not exist"):
            service.map_folder(
                scope_id=STUDIO, scope_path=STUDIO_PATH, folder=PurePath("/tmp/gone/Studio")
            )

    def test_mapping_the_same_folder_again_is_a_correction(
        self, service: WorkspaceService, store: InMemoryWorkspaceMappingStore
    ) -> None:
        service.map_folder(scope_id=PRODUCT, scope_path=PRODUCT_PATH, folder=STUDIO_FOLDER)
        folders = [m for m in store.load() if m.folder == STUDIO_FOLDER]
        assert [m.workspace_id for m in folders] == [PRODUCT]

    def test_a_folder_does_not_displace_the_workspaces_repository(
        self, service: WorkspaceService, store: InMemoryWorkspaceMappingStore
    ) -> None:
        service.map_folder(
            scope_id=PRODUCT, scope_path=PRODUCT_PATH, folder=STUDIO_FOLDER / "Product"
        )
        assert PRODUCT_MAPPING in store.load()

    def test_a_second_folder_for_one_workspace_is_a_second_entry(
        self, service: WorkspaceService, store: InMemoryWorkspaceMappingStore
    ) -> None:
        service.map_folder(
            scope_id=STUDIO, scope_path=STUDIO_PATH, folder=PurePath("/home/user/Documents/Studio")
        )
        assert len([m for m in store.load() if m.workspace_id == STUDIO]) == 2

    def test_a_life_area_takes_a_folder(
        self, service: WorkspaceService, store: InMemoryWorkspaceMappingStore
    ) -> None:
        service.map_folder(
            scope_id=GARDEN,
            scope_path=GARDEN_PATH,
            folder=GARDEN_FOLDER,
            kind=ScopeKind.LIFE_AREA,
        )
        scope = service.resolve(ScopeRequest(cwd=GARDEN_FOLDER / "beds")).scope
        assert scope.workspace_id == GARDEN
        assert scope.kind is ScopeKind.LIFE_AREA

    def test_a_mapped_folder_resolves_only_while_the_vault_holds_what_it_names(
        self, store: InMemoryWorkspaceMappingStore, locator: FakeRepositoryLocator
    ) -> None:
        documents = InMemoryDocumentStore()
        documents.put(_manifest(GARDEN, GARDEN_PATH, "life_area"))
        service = WorkspaceService(store, locator, documents=documents)
        service.map_folder(
            scope_id=GARDEN,
            scope_path=GARDEN_PATH,
            folder=GARDEN_FOLDER,
            kind=ScopeKind.LIFE_AREA,
        )
        assert service.resolve(ScopeRequest(cwd=GARDEN_FOLDER)).scope.workspace_id == GARDEN


class TestForgettingAFolder:
    def test_one_folder_is_forgotten_and_the_repository_kept(
        self, service: WorkspaceService, store: InMemoryWorkspaceMappingStore
    ) -> None:
        service.map_folder(
            scope_id=PRODUCT, scope_path=PRODUCT_PATH, folder=STUDIO_FOLDER / "Product"
        )
        assert service.unmap(PRODUCT, folder=STUDIO_FOLDER / "Product") is True
        assert [m for m in store.load() if m.workspace_id == PRODUCT] == [PRODUCT_MAPPING]

    def test_a_folder_that_was_never_mapped_is_not_forgotten(
        self, service: WorkspaceService, store: InMemoryWorkspaceMappingStore
    ) -> None:
        before = tuple(store.load())
        assert service.unmap(PRODUCT, folder=STUDIO_FOLDER / "Elsewhere") is False
        assert tuple(store.load()) == before

    def test_a_folder_is_forgotten_only_for_the_scope_named(
        self, service: WorkspaceService, store: InMemoryWorkspaceMappingStore
    ) -> None:
        assert service.unmap(PRODUCT, folder=STUDIO_FOLDER) is False
        assert folder_mapping() in store.load()
