# SPDX-License-Identifier: AGPL-3.0-or-later
"""Freigabe als reine Funktion – CLI, Dashboard und MCP rufen dieselbe Stelle auf.

Garantien:
- `by` ist "human" oder "qc". Alles andere (insbesondere ein Sprachmodell) wird abgelehnt.
- "qc" nur, wo das Profil es erlaubt UND die feste Grenze es zulässt (nur Follow-ups, nie E-Mail).
- Freigegeben wird nur aus `pending_review`, atomar.
"""

from sellspecht.db.store import Store, now
from sellspecht.outreach import repo
from sellspecht.profile.outreach import OutreachSpec, qc_may_ever_approve

APPROVERS = ("human", "qc")


class ApprovalError(ValueError):
    """Freigabe nicht erlaubt."""


def qc_allowed(policy: OutreachSpec | None, channel: str, step: str) -> bool:
    return (policy is not None and qc_may_ever_approve(channel, step)
            and policy.approval_for(channel, step) == "qc")


def approve(store: Store, message_id: str, by: str, policy: OutreachSpec | None = None,
            batch_id: str | None = None) -> None:
    if by not in APPROVERS:
        raise ApprovalError(f"Freigabe nur durch 'human' oder 'qc', nicht {by!r}")
    msg = store.get_message(message_id)
    if by == "qc" and not qc_allowed(policy, msg["channel"], msg["step"]):
        raise ApprovalError(f"QC darf {msg['channel']}/{msg['step']} nicht freigeben – nur ein Mensch")
    if by == "qc" and msg["qc_status"] != "passed":
        raise ApprovalError("QC-Freigabe nur nach bestandener Prüfung")
    fields = {"approved_by": by, "approved_at": now()}
    if batch_id:
        fields["batch_id"] = batch_id
    if not repo.transition(store, message_id, "pending_review", "approved", **fields):
        raise ApprovalError(f"Nachricht ist nicht in Prüfung (Status {store.get_message(message_id)['status']})")


def reject(store: Store, message_id: str, note: str | None = None) -> None:
    fields = {"error": f"abgelehnt: {note}"} if note else {}
    if not repo.transition(store, message_id, "pending_review", "rejected", **fields):
        raise ApprovalError("Nachricht ist nicht in Prüfung")
