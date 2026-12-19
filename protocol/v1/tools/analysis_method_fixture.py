"""Local synthetic mentor evidence used by the analysis-method review fixture."""
from datetime import datetime

from protocol.v1.adapters.common import timepoint
from protocol.v1.runtime.analysis_methods import history_lookup

CUTOFF = "2026-02-04T00:00:00+00:00"
METHOD_ID = "synthetic:contract-coverage"


class SyntheticMentorExcerpts:
    def __init__(self):
        self.claims, self.evidence = [], []
        self.add("a", "a", "mentor-a", "Compare new orders with the existing backlog.")
        self.add("b", "b", "mentor-b", "Confirm new orders against a second period.")
        self.add("c", "c", "mentor-c", "A public contract register can fill a reporting gap.")
        self.add("citation", "b", "mentor-b", "Mentor B repeated Mentor A's report.", origin="a")

    def add(self, key, target, speaker, excerpt, *, origin=None, at="2026-02-01T00:00:00+00:00"):
        claim_id = f"claim:pasted:{key}"
        moment = timepoint(at)
        self.claims.append({
            "claim_id": claim_id, "registration_state": "canonical", "speaker": speaker,
            "effective_at": moment, "horizon": "long_term", "subject_refs": [f"synthetic:{target}"],
            "statement": excerpt, "conditions": [], "invalidation": [], "evidence_refs": [f"evidence:{key}"],
            "mentor_history": {"source_role": "citation", "origin_claim_id": f"claim:pasted:{origin}"} if origin
            else {"source_role": "original"},
        })
        self.evidence.append({
            "evidence_id": f"evidence:{key}", "evidence_kind": "pasted_source_excerpt",
            "published_at": moment, "verification": "workflow_verified", "source_locator": "lines 2-2",
            "content_ref_or_value": excerpt, "source": {
                "document_id": f"source:pasted:{key}", "provider_or_publisher": "Synthetic desk",
                "url_or_external_id": f"https://synthetic.example.test/{key}",
            },
        })

    def overlay(self, *, as_of):
        if as_of < datetime.fromisoformat("2026-02-01T00:00:00+00:00"):
            return None
        return {"claims": self.claims, "evidence": self.evidence}


def method_lookup():
    return history_lookup(SyntheticMentorExcerpts())


def proposal(request_id="synthetic:propose"):
    def case(key, kind, reason):
        return {
            "session_id": f"synthetic:session-{key}", "as_of": CUTOFF, "claim_id": f"claim:pasted:{key}",
            "case_event_id": f"synthetic:event-{key}", "subject_ref": f"synthetic:{key}", "kind": kind, "reason": reason,
        }

    return {"request_id": request_id, "base_version": 0, "action": "propose",
            "reason": "Compare case A's supplier contract and case B's separately announced project.",
            "definition": {
                "title": "Separate new contracts from the backlog",
                "scope": {"roles": ["industry"], "horizons": ["long_term"],
                          "sectors": ["power", "industrial"], "regimes": ["expansion"]},
                "mentor_roles": {"mentor-a": ["industry"], "mentor-b": ["industry"]},
                "procedure": ["Use new contract observations and exclude the backlog from the numerator.",
                              "Require six months of confirmed observations."],
                "gate": {"metric": "new_contracts", "months": 6, "reason": "Six months of new contracts are required."},
                "exceptions": [{"flag": "complete_contract_register", "reason": "A complete verified register fills the gap."}],
                "cases": [case("a", "support", "Supplier A's newly signed contract has its own published report."),
                          case("b", "support", "Project B has a separate disclosure in another session."),
                          case("c", "counterexample", "The public register fills the missing company-report window.")],
            }}
