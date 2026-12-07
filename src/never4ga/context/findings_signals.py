"""Open doctor findings, put where the session that can fix them starts.

`core/07` Stage F, Vault health. Diagnosis records each finding in the findings
ledger (`details/data-indexing-maintenance.md` section 20), and the service's
periodic tier keeps it current (section 22). A ledger nobody reads warns
nobody, so startup reads it: the findings inside the resolved workspace are
counted and listed, and the rest of the vault is one count.

Startup never diagnoses. A full diagnosis would cost far more than the startup
budget allows, and the ledger already holds the last one's answer. The
provider reads, sorts and shortens; it never repairs and never judges whether
a finding is right (`core/02` section 32).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from never4ga.domain.context import ContextDepth, ContextRequest
from never4ga.domain.document import VaultPath
from never4ga.domain.provenance import AcquisitionReason, AcquisitionStage
from never4ga.domain.releases import UPDATE_AVAILABLE
from never4ga.domain.scope import ResolvedScope
from never4ga.domain.signals import MAX_SIGNAL_TEXT_LENGTH, ContextSignal, SignalValue
from never4ga.layout import CHILD_WORKSPACE_DIRECTORY
from never4ga.ports.maintenance_findings import MaintenanceFinding, MaintenanceFindings
from never4ga.schema import Severity

__all__ = ["FINDINGS_LISTED_LIMIT", "FindingsSignalProvider"]

#: How many findings ride in the signal. The count always tells the whole
#: truth; the listing is where to start, and a startup pack is bounded.
FINDINGS_LISTED_LIMIT: Final = 10

#: The order findings are listed in: errors before warnings.
_ORDER: Final = (Severity.ERROR, Severity.WARNING)

_ELLIPSIS: Final = "…"

#: Not one of core/07 section 12's codes, so it declares its stage: the ledger
#: is the vault's own derived metadata, read without a model.
_REASON_CODE: Final = "open_finding"

#: Findings about the machine rather than the vault, listed in every
#: workspace's pack (`core/07` Stage F).
_MACHINE_RULES: Final = frozenset({UPDATE_AVAILABLE})


class FindingsSignalProvider:
    """The ledger's open findings for one workspace, and a count for the rest."""

    provider_id = "vault_health"

    def __init__(self, findings: MaintenanceFindings | None) -> None:
        self._findings = findings

    def supports(self, request: ContextRequest) -> bool:
        """Startup only: the ledger changes hourly, not within a session."""
        return request.depth is ContextDepth.STARTUP

    def collect(self, request: ContextRequest, scope: ResolvedScope) -> Sequence[ContextSignal]:
        directory = scope.workspace_path.segments[:-1]
        reason = AcquisitionReason.of(
            _REASON_CODE, stage=AcquisitionStage.METADATA, detail="/".join(directory)
        )
        if self._findings is None:
            # No ledger to read. Saying nothing would read as a healthy vault.
            return (self._signal("vault_health.unavailable", True, reason),)

        found = self._findings.open_findings()
        here = [f for f in found if f.rule in _MACHINE_RULES or _inside(f.path, directory)]
        elsewhere = len(found) - len(here)
        here.sort(key=lambda f: f.detected_at, reverse=True)
        here.sort(key=lambda f: _ORDER.index(f.severity))

        signals: list[ContextSignal] = []
        if here:
            signals.append(self._signal("vault_health.findings", len(here), reason))
            signals.append(
                self._signal(
                    "vault_health.items",
                    [_item(f, directory) for f in here[:FINDINGS_LISTED_LIMIT]],
                    reason,
                )
            )
        if elsewhere:
            signals.append(self._signal("vault_health.elsewhere", elsewhere, reason))
        return tuple(signals)

    def _signal(self, kind: str, value: SignalValue, reason: AcquisitionReason) -> ContextSignal:
        return ContextSignal(provider_id=self.provider_id, kind=kind, value=value, reason=reason)


def _inside(path: VaultPath | None, directory: tuple[str, ...]) -> bool:
    """Whether a finding is the workspace's own, and not a child workspace's.

    A child workspace lives under the parent's `Workspaces/` folder (core/03),
    and its findings belong to the session working there.
    """
    if path is None or len(path.segments) <= len(directory):
        return False
    if path.segments[: len(directory)] != directory:
        return False
    return path.segments[len(directory)] != CHILD_WORKSPACE_DIRECTORY


def _item(finding: MaintenanceFinding, directory: tuple[str, ...]) -> dict[str, SignalValue]:
    path = "/".join(finding.path.segments[len(directory) :]) if finding.path else ""
    return {
        "rule": finding.rule,
        "severity": str(finding.severity),
        "path": _keep_end(path),
        "message": _keep_start(finding.message.replace("\n", " ")),
        "detected": finding.detected_at.date().isoformat(),
    }


def _keep_start(text: str) -> str:
    """A message cut to fit a signal. Its start says what is wrong."""
    if len(text) <= MAX_SIGNAL_TEXT_LENGTH:
        return text
    return text[: MAX_SIGNAL_TEXT_LENGTH - len(_ELLIPSIS)] + _ELLIPSIS


def _keep_end(text: str) -> str:
    """A path cut to fit a signal. Its end names the file."""
    if len(text) <= MAX_SIGNAL_TEXT_LENGTH:
        return text
    return _ELLIPSIS + text[-(MAX_SIGNAL_TEXT_LENGTH - len(_ELLIPSIS)) :]
