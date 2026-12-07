"""Open doctor findings reach the startup pack of the workspace they concern.

`core/07` Stage F, Vault health. The service's periodic diagnosis keeps the
findings ledger current (`details/data-indexing-maintenance.md` sections 20 and
22), and startup reads it: a finding nobody is shown warns nobody. Startup never
diagnoses, so these tests fill the ledger directly.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from never4ga.adapters.fakes import InMemoryMaintenanceFindings
from never4ga.context.budget import startup_budget
from never4ga.context.findings_signals import FINDINGS_LISTED_LIMIT, FindingsSignalProvider
from never4ga.domain.context import ContextDepth, ContextRequest
from never4ga.domain.document import VaultPath
from never4ga.domain.identity import ConceptId
from never4ga.domain.provenance import AcquisitionReason, ReasonCode
from never4ga.domain.scope import ResolvedScope, ScopeRequest
from never4ga.domain.signals import MAX_SIGNAL_TEXT_LENGTH
from never4ga.ports.maintenance_findings import MaintenanceFinding
from never4ga.schema import Severity

WORKSPACE = "10_Workspaces/Demo"
START = datetime(2026, 3, 1, 9, 0, tzinfo=UTC)


def request(depth: ContextDepth = ContextDepth.STARTUP) -> ContextRequest:
    return ContextRequest(scope=ScopeRequest(), depth=depth, budget=startup_budget())


def scope() -> ResolvedScope:
    return ResolvedScope(
        workspace_id=ConceptId.new(),
        workspace_path=VaultPath.parse(f"{WORKSPACE}/workspace.md"),
        reason=AcquisitionReason.of(ReasonCode.WORKSPACE_REQUIRED),
    )


@pytest.fixture
def ledger() -> InMemoryMaintenanceFindings:
    return InMemoryMaintenanceFindings()


def finding(
    ledger: InMemoryMaintenanceFindings,
    path: str | None,
    *,
    rule: str = "broken_link",
    severity: Severity = Severity.WARNING,
    message: str = "Notes/gone.md does not exist",
    hours: int = 0,
) -> None:
    ledger.record(
        MaintenanceFinding(
            finding_id=str(ConceptId.new()),
            rule=rule,
            severity=severity,
            fingerprint=f"{rule}|{path}|{message}",
            message=message,
            detected_at=START + timedelta(hours=hours),
            path=VaultPath.parse(path) if path else None,
        )
    )


def signals(ledger: InMemoryMaintenanceFindings | None) -> dict[str, Any]:
    collected = FindingsSignalProvider(ledger).collect(request(), scope())
    return {signal.kind: signal.value for signal in collected}


class TestWhatIsListed:
    def test_a_finding_in_the_workspace_is_listed(
        self, ledger: InMemoryMaintenanceFindings
    ) -> None:
        finding(ledger, f"{WORKSPACE}/Notes/thing.md")
        found = signals(ledger)
        assert found["vault_health.findings"] == 1
        assert found["vault_health.items"] == [
            {
                "rule": "broken_link",
                "severity": "warning",
                "path": "Notes/thing.md",
                "message": "Notes/gone.md does not exist",
                "detected": "2026-03-01",
            }
        ]
        assert "vault_health.elsewhere" not in found

    def test_errors_come_first_then_the_newest(self, ledger: InMemoryMaintenanceFindings) -> None:
        finding(ledger, f"{WORKSPACE}/a.md", message="old warning", hours=0)
        finding(ledger, f"{WORKSPACE}/b.md", message="new warning", hours=5)
        finding(
            ledger,
            f"{WORKSPACE}/c.md",
            rule="invalid_lifecycle",
            severity=Severity.ERROR,
            message="an error",
            hours=1,
        )
        items = signals(ledger)["vault_health.items"]
        assert [item["message"] for item in items] == ["an error", "new warning", "old warning"]

    def test_the_listing_is_capped_and_the_count_is_not(
        self, ledger: InMemoryMaintenanceFindings
    ) -> None:
        for number in range(FINDINGS_LISTED_LIMIT + 3):
            finding(ledger, f"{WORKSPACE}/note-{number}.md", hours=number)
        found = signals(ledger)
        assert found["vault_health.findings"] == FINDINGS_LISTED_LIMIT + 3
        assert len(found["vault_health.items"]) == FINDINGS_LISTED_LIMIT

    def test_a_long_value_is_shortened_to_fit_a_signal(
        self, ledger: InMemoryMaintenanceFindings
    ) -> None:
        deep = "/".join(["a-folder-with-a-long-name"] * 6)
        finding(ledger, f"{WORKSPACE}/{deep}/note.md", message="x" * 300)
        (item,) = signals(ledger)["vault_health.items"]
        assert len(item["message"]) <= MAX_SIGNAL_TEXT_LENGTH
        assert item["message"].endswith("…")
        assert len(item["path"]) <= MAX_SIGNAL_TEXT_LENGTH
        assert item["path"].endswith("note.md")


class TestWhatIsNot:
    def test_another_workspace_is_only_counted(self, ledger: InMemoryMaintenanceFindings) -> None:
        finding(ledger, "10_Workspaces/Other/Notes/thing.md")
        finding(ledger, None, rule="index_is_stale", message="the index is behind the vault")
        assert signals(ledger) == {"vault_health.elsewhere": 2}

    def test_a_child_workspace_is_its_own(self, ledger: InMemoryMaintenanceFindings) -> None:
        finding(ledger, f"{WORKSPACE}/Workspaces/Child/Notes/thing.md")
        assert signals(ledger) == {"vault_health.elsewhere": 1}

    def test_a_sibling_whose_name_starts_the_same_is_not_inside(
        self, ledger: InMemoryMaintenanceFindings
    ) -> None:
        finding(ledger, f"{WORKSPACE}-Two/Notes/thing.md")
        assert signals(ledger) == {"vault_health.elsewhere": 1}

    def test_a_resolved_finding_is_gone(self, ledger: InMemoryMaintenanceFindings) -> None:
        finding(ledger, f"{WORKSPACE}/Notes/thing.md")
        (open_finding,) = ledger.open_findings()
        ledger.resolve(open_finding.fingerprint, START + timedelta(days=1))
        assert signals(ledger) == {}

    def test_a_healthy_vault_says_nothing(self, ledger: InMemoryMaintenanceFindings) -> None:
        assert signals(ledger) == {}


class TestWhenThereIsNoLedger:
    def test_the_pack_says_the_findings_are_unavailable(self) -> None:
        # Silence would read as a healthy vault.
        assert signals(None) == {"vault_health.unavailable": True}


class TestWhenItRuns:
    def test_startup_only(self, ledger: InMemoryMaintenanceFindings) -> None:
        provider = FindingsSignalProvider(ledger)
        assert provider.supports(request(ContextDepth.STARTUP))
        assert not provider.supports(request(ContextDepth.FOCUSED))


class TestAMachineFindingIsListedEverywhere:
    """`update_available` concerns the machine, not the vault (`core/07` Stage F)."""

    def test_it_is_listed_in_any_workspace(self, ledger: InMemoryMaintenanceFindings) -> None:
        finding(
            ledger,
            None,
            rule="update_available",
            message="never4ga 9.9.9 is available (installed 0.0.1)",
        )
        found = signals(ledger)
        assert [item["rule"] for item in found["vault_health.items"]] == ["update_available"]
        assert "vault_health.elsewhere" not in found

    def test_another_finding_with_no_path_is_still_only_counted(
        self, ledger: InMemoryMaintenanceFindings
    ) -> None:
        finding(ledger, None, rule="config_names_a_retired_setting", message="x")
        assert signals(ledger) == {"vault_health.elsewhere": 1}
