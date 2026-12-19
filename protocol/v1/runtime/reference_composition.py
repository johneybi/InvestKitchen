from __future__ import annotations

import json
import os
import subprocess
import sys
import uuid
import time
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from protocol.v1.adapters.common import digest, result_envelope, timepoint
from protocol.v1.adapters.gateway_facade import ReadOnlyGatewayFacade, build_compatibility_handlers
from protocol.v1.adapters.native_history import get_decision_history, get_transaction_history
from protocol.v1.adapters.advisory_state import get_active_plans, get_current_policy, get_open_items, get_plan_history
from protocol.v1.runtime.advisory_plan_update import PlanUpdateCoordinator
from protocol.v1.adapters.native_personal import (
    get_current_knowledge as get_native_current_knowledge,
    get_portfolio_state as get_native_portfolio_state,
    search_knowledge as search_native_knowledge,
)
from protocol.v1.adapters.materialized_portfolio import get_materialized_portfolio_state
from protocol.v1.runtime.native_write_store import NativeWriteStore
from protocol.v1.runtime.advisory_state_store import AdvisoryPlanStore, AdvisoryPolicyStore, OpenItemStore
from protocol.v1.runtime.advisory_policy_update import (
    apply_policy_update,
    build_policy_update_preview,
)
from protocol.v1.runtime.historical_decision_store import HistoricalDecisionStore
from protocol.v1.runtime.historical_transaction_store import HistoricalTransactionStore
from protocol.v1.runtime.knowledge_source_intake import prepare_pasted_knowledge_preview
from protocol.v1.runtime.native_knowledge_store import (
    NativeKnowledgeStore,
    apply_knowledge_commit,
    build_knowledge_preview,
)
from protocol.v1.runtime.portfolio_checkpoint import (
    PortfolioCheckpointStore,
    project_from_checkpoint_through_cursor,
    project_from_latest_checkpoint_through_cursor,
)
from protocol.v1.runtime.personal_data_store import PersonalDataStore
from protocol.v1.runtime.portfolio_reconciliation import journal_cursor_for_snapshot
from protocol.v1.runtime.portfolio_update_service import (
    accept_portfolio_update,
    approval_phrase,
    build_portfolio_update_preview,
    new_approval,
)
from protocol.v1.runtime.portfolio_account_sync import (
    AccountBindingRegistry,
    AccountSnapshotReader,
    accept_account_sync,
    build_account_sync_preview,
)
from protocol.v1.runtime.account_state import AccountStateReader
from protocol.v1.runtime.account_observations import ApprovedObservationStore, CurrentAccountService, overlay_current_accounts
from protocol.v1.runtime.opinion_weighting import (
    OpinionWeightingStore,
    apply_weighting_update,
    build_opinion_consensus,
    build_weighting_update_preview,
    get_opinion_weighting_result,
)
from protocol.v1.runtime.monitor_registry import (
    MonitorRegistryError,
    MonitorRegistryStore,
    apply_monitor_update,
    build_monitor_update_preview,
)
from protocol.v1.runtime.session_materializer import (
    SessionMaterializationError,
    apply_session_materialization,
    build_session_materialization_preview,
    trading_material_session_dates,
)
from protocol.v1.security.trusted_approval import ApprovalRejected, TrustedApprovalStore


MarketHandler = Callable[[dict[str, Any]], dict[str, Any]]


class ConnectorWriteRejected(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_timepoint(value: Any) -> datetime:
    raw = value.get("value") if isinstance(value, dict) else None
    if not isinstance(raw, str):
        raise ConnectorWriteRejected("write_identity_invalid")
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ConnectorWriteRejected("write_identity_invalid") from exc
    if parsed.tzinfo is None:
        raise ConnectorWriteRejected("write_identity_invalid")
    return parsed.astimezone(timezone.utc)


class _ConnectorWriteCoordinator:
    """Process-local preview binding for the personal MCP connector.

    Canonical persistence remains in the existing domain stores. The connector
    only retains pending previews; process restart therefore invalidates pending
    approval and fails closed instead of replaying stale client state.
    """

    def __init__(
        self,
        *,
        native_store: NativeWriteStore,
        native_knowledge: NativeKnowledgeStore,
        checkpoint_store: PortfolioCheckpointStore | None,
        approval_store: TrustedApprovalStore,
        principal: dict[str, Any],
        grant: dict[str, Any],
        account_registry: AccountBindingRegistry | None = None,
        account_providers: Mapping[str, AccountSnapshotReader] | None = None,
        account_sync_max_age_seconds: int = 300,
        advisory_policies: AdvisoryPolicyStore | None = None,
        advisory_plans: AdvisoryPlanStore | None = None,
        plan_portfolio_stores: dict[str, AdvisoryPlanStore] | None = None,
        plan_preview_ttl_seconds: int = 300,
        opinion_weighting: OpinionWeightingStore | None = None,
        monitor_registry: MonitorRegistryStore | None = None,
        session_exchange_root: Path | None = None,
        knowledge_baseline: Callable[[], dict[str, Any]] | None = None,
    ) -> None:
        self.native_store = native_store
        self.native_knowledge = native_knowledge
        self.checkpoint_store = checkpoint_store
        self.approval_store = approval_store
        self.principal = deepcopy(principal)
        self.grant = deepcopy(grant)
        self.account_registry = account_registry
        self.account_providers = dict(account_providers or {})
        self.account_sync_max_age_seconds = int(account_sync_max_age_seconds)
        self.advisory_policies = advisory_policies
        self.plan_updates = (PlanUpdateCoordinator(advisory_plans, approval_store, principal, grant,
                             portfolio_stores=plan_portfolio_stores, preview_ttl_seconds=plan_preview_ttl_seconds)
                             if advisory_plans is not None else None)
        self.opinion_weighting = opinion_weighting
        self.monitor_registry = monitor_registry
        self.session_exchange_root = session_exchange_root
        self.knowledge_baseline = knowledge_baseline
        self.pending: dict[str, dict[str, Any]] = {}
        self.consumed: set[str] = set()

    def _authorize(self, permission: str | Iterable[str], *, portfolio_id: str | None = None, approve: bool = False) -> None:
        now = _utc_now()
        for field in ("subject_user_id", "client_id", "credential_binding_id"):
            if str(self.principal.get(field) or "") != str(self.grant.get(field) or ""):
                raise ConnectorWriteRejected("write_identity_mismatch")
        if _parse_timepoint(self.principal.get("expires_at")) <= now or _parse_timepoint(self.grant.get("expires_at")) <= now:
            raise ConnectorWriteRejected("write_authority_expired")
        permissions = {str(value) for value in self.grant.get("permissions") or []}
        required = ({permission} if isinstance(permission, str) else {str(value) for value in permission}) | ({"operation.approve"} if approve else set())
        if not required.issubset(permissions):
            raise ConnectorWriteRejected("write_permission_denied")
        if portfolio_id is not None:
            scopes = {str(value) for value in self.grant.get("portfolio_scope") or []}
            if portfolio_id not in scopes:
                raise ConnectorWriteRejected("portfolio_scope_denied")

    def _register(self, preview_id: str, value: dict[str, Any]) -> None:
        if preview_id in self.pending or preview_id in self.consumed:
            raise ConnectorWriteRejected("preview_identity_conflict")
        self.pending[preview_id] = value

    def review(self, preview_id: str) -> dict[str, Any]:
        """Internal human-review view; never installed as a model tool."""
        if self.plan_updates is not None and preview_id.startswith("plan-preview:"):
            return self.plan_updates.review(preview_id)
        pending = self.pending.get(preview_id)
        if not isinstance(pending, dict):
            raise ConnectorWriteRejected("preview_not_found_or_expired")
        if pending["kind"] == "knowledge":
            return deepcopy(pending["preview"]["preview"])
        if pending["kind"] == "portfolio":
            return deepcopy(pending["candidate"])
        raise ConnectorWriteRejected("unsupported_review_kind")

    def discard(self, preview_id: str) -> None:
        if self.plan_updates is not None:
            self.plan_updates.discard(preview_id)
        self.pending.pop(preview_id, None)
        self.consumed.discard(preview_id)

    def _consume_pending(
        self, preview_id: str, kind: str, confirmation: Any, *,
        portfolio_permission: str | Iterable[str] | None = None,
    ) -> dict[str, Any]:
        if preview_id in self.consumed:
            raise ConnectorWriteRejected("preview_replayed")
        pending = self.pending.get(preview_id)
        if not isinstance(pending, dict) or pending.get("kind") != kind:
            raise ConnectorWriteRejected("preview_not_found_or_expired")
        if portfolio_permission is not None:
            self._authorize(portfolio_permission, portfolio_id=str(pending["portfolio_id"]), approve=True)
        if confirmation != pending["confirmation"]:
            raise ConnectorWriteRejected("confirmation_mismatch")
        if self.pending.pop(preview_id, None) is not pending:
            raise ConnectorWriteRejected("preview_replayed")
        self.consumed.add(preview_id)
        return pending

    def preview_knowledge(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._authorize("knowledge.commit")
        update = payload.get("update")
        if not isinstance(update, dict):
            raise ConnectorWriteRejected("knowledge_update_invalid")
        if "source_material" in update:
            preview, review = prepare_pasted_knowledge_preview(update, self.native_knowledge, allow_corrections=True)
            return review if preview is None else self._stage_knowledge_preview(
                preview, source_review=review, target_session_date=payload.get("target_session_date"),
            )
        generation_id = str(update.get("generation_id") or "")
        if generation_id and any(
            str(row.get("generation_id") or "") == generation_id
            for row in self.native_knowledge.read_journal()
        ):
            raise ConnectorWriteRejected("knowledge_generation_already_committed")
        claims = update.get("claims") or []
        mentor_review = isinstance(claims, list) and any(isinstance(row, dict) and "mentor_history" in row for row in claims)
        if mentor_review and any(isinstance(row, dict) and "supersedes_claim_id" in row for row in claims):
            raise ConnectorWriteRejected("knowledge_source_correction_requires_source_material")
        preview = build_knowledge_preview(
            update,
            base_generation_id=self.native_knowledge.latest_generation_id(),
            allow_corrections=mentor_review,
        )
        return self._stage_knowledge_preview(preview, target_session_date=payload.get("target_session_date"))

    def _stage_knowledge_preview(
        self, preview: dict[str, Any], *, source_review: dict[str, Any] | None = None,
        target_session_date: str | None = None,
    ) -> dict[str, Any]:
        from protocol.v1.runtime.knowledge_session_dates import review_session_dates

        review = source_review or {}
        mutation = preview["preview"]
        request = mutation["canonical_payload"]
        session_registration = review_session_dates(request, target_session_date)
        preview_id = str(mutation["preview_id"])
        confirmation = f"APPROVE KNOWLEDGE UPDATE {str(mutation['payload_digest'])[:12]}"
        self._register(preview_id, {
            "kind": "knowledge",
            "preview": preview,
            "confirmation": confirmation,
            "allows_corrections": bool(review.get("superseded_claim_count")) or any("mentor_history" in row for row in request["claims"]),
        })
        return {
            "status": "review_required",
            "preview_id": preview_id,
            "operation_id": mutation["operation_id"],
            "expires_at": mutation["expires_at"],
            "payload_digest": mutation["payload_digest"],
            "base_generation_id": mutation.get("base_version"),
            "generation_id": request["generation_id"],
            "evidence_count": len(request.get("evidence") or []),
            "claim_count": len(request.get("claims") or []),
            "current_state_fields": sorted((request.get("current_state") or {}).keys()),
            "session_registration": session_registration,
            "confirmation": confirmation,
            "approval_requirement": {"method": "trusted_connector_confirmation",
                                     "approval_url_required": False,
                                     "model_may_approve": False},
            "recovery": {"tool": "get_knowledge_generation",
                         "arguments": {"generation_id": request["generation_id"],
                                       "expected_payload_digest": mutation["payload_digest"],
                                       "include_content": False},
                         "retry_apply_safe": False},
            **review,
        }

    def register_knowledge(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Execute a bounded standing grant, not a model assertion of human approval."""
        self._authorize("knowledge.commit", approve=True)
        if self.grant.get("request_policy", {}).get("knowledge_registration") != "append_only":
            raise ConnectorWriteRejected("knowledge_registration_not_granted")
        from protocol.v1.runtime.native_knowledge_store import validate_knowledge_request
        source_preview = None
        source_review = {}
        if "source_material" in payload:
            if set(payload) != {"source_material"}:
                raise ConnectorWriteRejected("knowledge_input_profiles_mixed")
            source_preview, source_review = prepare_pasted_knowledge_preview(payload, self.native_knowledge)
            if source_preview is None:
                return source_review
            update = source_preview["preview"]["canonical_payload"]
        elif "update" in payload:
            if set(payload) - {"update", "target_session_date"}:
                raise ConnectorWriteRejected("knowledge_input_profiles_mixed")
            update = validate_knowledge_request(deepcopy(payload["update"]))
        else:
            from protocol.v1.runtime.knowledge_note import validate_note, note_generation_id, build_note_update
            note = validate_note(payload)
            observed_note = self.native_knowledge.get_generation(note_generation_id(note), include_content=True)
            if observed_note["commit_status"] == "committed":
                content = observed_note.get("content") or {}
                evidence = content.get("evidence", [])
                if (len(evidence) != 1 or evidence[0].get("content_ref_or_value") != note["source_text"]
                        or content.get("current_state") != {}):
                    raise ConnectorWriteRejected("knowledge_generation_conflict")
                return {"status": "already_registered", "generation_id": note_generation_id(note),
                        "payload_digest": observed_note["payload_digest"],
                        "read_back": {"matches": True, "status": "committed"},
                        "summary_changes_applied": False,
                        "recovery": {"tool": "get_knowledge_generation", "arguments": {
                            "generation_id": note_generation_id(note), "include_content": True}}}
            update = build_note_update(note)
        recovery = {"tool": "get_knowledge_generation", "arguments": {
            "generation_id": update["generation_id"], "expected_payload_digest": digest(update),
            "include_content": False}, "retry_apply_safe": False}
        # Read-back is safe after response loss, even following a process restart.
        observed = self.native_knowledge.get_generation(update["generation_id"],
            expected_payload_digest=digest(update), include_content=False)
        if observed["commit_status"] == "committed":
            if not observed.get("expected_payload_matches"):
                return {"status": "blocked", "reason": "knowledge_generation_conflict", "recovery": recovery}
            return {"status": "already_registered", "generation_id": update["generation_id"],
                    "payload_digest": digest(update), "read_back": {"matches": True, "status": "committed"},
                    "recovery": recovery}
        if update["current_state"] or not update["evidence"] or not update["claims"]:
            return {"status": "blocked", "reason": "knowledge_addition_only",
                    "next_tool": "preview_knowledge_update"}
        # The exact native base version is checked again under the commit lock.
        # Capture it before examining overlays so a concurrent replacement fails closed.
        base = self.native_knowledge.latest_generation_id()
        baseline = self.knowledge_baseline() if self.knowledge_baseline else {}
        existing = [baseline, self.native_knowledge.overlay() or {}]
        has_new = False
        for collection, key in (("evidence", "evidence_id"), ("claims", "claim_id")):
            known = {row[key]: row for source in existing for row in source.get(collection, [])}
            has_new = has_new or any(row[key] not in known for row in update[collection])
            if any(row[key] in known and row != known[row[key]] for row in update[collection]):
                return {"status": "blocked", "reason": "knowledge_replacement_requires_review",
                        "next_tool": "preview_knowledge_update"}
        if not has_new:
            return {"status": "already_present", "new_generation_created": False}
        if any(row["registration_state"] in {"rejected", "superseded"} for row in update["claims"]):
            return {"status": "blocked", "reason": "knowledge_lifecycle_change_requires_review",
                    "next_tool": "preview_knowledge_update"}
        prepared = (self._stage_knowledge_preview(source_preview) if source_preview is not None
                    else self.preview_knowledge({**payload, "update": update}))
        preview_id = prepared["preview_id"]
        pending = self.pending[preview_id]
        if pending["preview"]["preview"].get("base_version") != base:
            self.discard(preview_id)
            return {"status": "blocked", "reason": "knowledge_base_version_conflict"}
        pending["registration"] = True
        try:
            result = self.apply_knowledge({"preview_id": preview_id, "confirmation": prepared["confirmation"]})
            if source_preview is not None:
                result["source_id"] = source_review["source_id"]
            return {**result, "registration_mode": "server_granted_append_only"}
        except Exception:
            # A write or receipt may have completed; never encourage blind replay.
            return {"status": "outcome_unknown", "recovery": recovery, "retry_apply_safe": False}
        finally:
            self.discard(preview_id)

    def apply_knowledge(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._authorize("knowledge.commit", approve=True)
        preview_id = str(payload.get("preview_id") or "")
        confirmation = payload.get("confirmation")
        pending = self._consume_pending(preview_id, "knowledge", confirmation)
        preview = pending["preview"]
        if preview["preview"].get("base_version") != self.native_knowledge.latest_generation_id():
            raise ConnectorWriteRejected("preview_stale")
        approval = self.approval_store.issue(
            preview,
            principal=self.principal,
            grant=self.grant,
            interaction_ref="mcp-confirmation:" + digest([preview_id, confirmation])[:24],
            approval_method=("server_granted_knowledge_addition" if pending.get("registration") else "mcp_explicit_confirmation"),
            ttl_seconds=300,
        )
        result = apply_knowledge_commit(
            preview,
            approval,
            principal=self.principal,
            grant=self.grant,
            approval_verifier=self.approval_store.verify,
            store=self.native_knowledge,
            allow_corrections=pending.get("allows_corrections") is True,
        )
        if result.get("replayed") is True:
            raise ConnectorWriteRejected("write_replay_detected")
        generation_id = str(result["generation_id"])
        followups = {}
        if self.session_exchange_root is not None and self.handlers().get("preview_session_materialization"):
            session_dates = trading_material_session_dates(preview["preview"]["canonical_payload"])
            sessions = []
            for session_date in session_dates:
                try:
                    sessions.append(self.preview_session_materialization({"session_date": session_date}))
                except ConnectorWriteRejected as exc:
                    sessions.append({
                        "status": "blocked", "session_date": session_date,
                        "error_code": exc.code, **({"details": exc.details} if exc.details else {}),
                    })
            followups = {"session_materialization": {"required": bool(session_dates), "sessions": sessions}}
        try:
            observed = self.native_knowledge.get_generation(
                generation_id, expected_payload_digest=result["payload_digest"], include_content=False)
            read_back = {"generation_id": generation_id, "payload_digest": observed["payload_digest"],
                         "matches": observed["expected_payload_matches"], "status": observed["commit_status"]}
        except Exception:
            # The commit has returned successfully. A read failure must not turn
            # this into a rejected write or invite a second apply.
            read_back = {"generation_id": generation_id, "matches": None, "status": "unavailable"}
        return {
            "status": "applied",
            "preview_id": preview_id,
            "generation_id": generation_id,
            "payload_digest": result["payload_digest"],
            "committed_at": result["committed_at"],
            "read_back": read_back,
            "recovery": {"tool": "get_knowledge_generation",
                         "arguments": {"generation_id": generation_id,
                                       "expected_payload_digest": result["payload_digest"],
                                       "include_content": False},
                         "retry_apply_safe": False},
            **followups,
        }

    def preview_portfolio(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.checkpoint_store is None:
            raise ConnectorWriteRejected("portfolio_update_unavailable")
        update = payload.get("update")
        if not isinstance(update, dict):
            raise ConnectorWriteRejected("portfolio_update_invalid")
        portfolio_id = str(update.get("portfolio_id") or "")
        self._authorize("portfolio.update", portfolio_id=portfolio_id)
        request_digest = digest(update)
        previous = next((row for row in reversed(self.pending.values())
                         if row["kind"] == "portfolio" and row.get("request_digest") == request_digest), None)
        # Preserve the reviewed identity when the same request still reconciles against
        # the same checkpoint and journal. Rebuild against current state before reuse.
        preview_update = ({**update, "created_at": previous["candidate"]["created_at"]}
                          if previous is not None and update.get("created_at") is None else update)
        result = build_portfolio_update_preview(
            preview_update,
            checkpoint_store=self.checkpoint_store,
            write_store=self.native_store,
        )
        if result["status"] == "no_changes":
            return result
        if (preview_update is not update
                and result["candidate"]["candidate_id"] != previous["candidate"]["candidate_id"]):
            result = build_portfolio_update_preview(
                update, checkpoint_store=self.checkpoint_store, write_store=self.native_store,
            )
            if result["status"] == "no_changes":
                return result
        candidate = result["candidate"]
        review = result["review"]
        preview_id = str(candidate["candidate_id"])
        if previous is None or preview_id != previous["candidate"]["candidate_id"]:
            self._register(preview_id, {
                "kind": "portfolio",
                "candidate": candidate,
                "confirmation": review["approval_phrase"],
                "portfolio_id": portfolio_id,
                "base_checkpoint_id": candidate["base_checkpoint_id"],
                "request_digest": request_digest,
            })
        return {
            "status": "review_required",
            "preview_id": preview_id,
            "candidate_digest": candidate["candidate_digest"],
            "portfolio_id": portfolio_id,
            "snapshot_effective_at": review["snapshot_effective_at"],
            "summary": review["summary"],
            "differences": review["differences"],
            "gaps": review["gaps"],
            "confirmation": review["approval_phrase"],
            **({"reconciliation": review["reconciliation"]} if "reconciliation" in review else {}),
        }

    def apply_portfolio(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.checkpoint_store is None:
            raise ConnectorWriteRejected("portfolio_update_unavailable")
        preview_id = str(payload.get("preview_id") or "")
        confirmation = payload.get("confirmation")
        pending = self._consume_pending(preview_id, "portfolio", confirmation, portfolio_permission="portfolio.update")
        portfolio_id = str(pending["portfolio_id"])
        candidate = pending["candidate"]
        latest_checkpoint = self.checkpoint_store.latest(portfolio_id)
        if latest_checkpoint.get("checkpoint_id") != pending.get("base_checkpoint_id"):
            raise ConnectorWriteRejected("preview_stale")
        current_cursor = journal_cursor_for_snapshot(
            self.native_store,
            portfolio_id=portfolio_id,
            snapshot_effective_at=candidate["snapshot_effective_at"],
        )
        if current_cursor != candidate.get("journal_cursor"):
            raise ConnectorWriteRejected("preview_stale")
        projection = project_from_checkpoint_through_cursor(
            latest_checkpoint,
            self.native_store,
            through_commit_id=current_cursor.get("through_commit_id"),
            generated_at=candidate.get("created_at"),
        )
        current_portfolio = projection.get("materialization", {}).get("portfolio")
        if not isinstance(current_portfolio, dict) or digest(current_portfolio) != candidate.get("current_portfolio_digest"):
            raise ConnectorWriteRejected("preview_stale")
        approved_point = max(_utc_now(), _parse_timepoint(candidate.get("created_at")))
        approved_at = timepoint(approved_point.isoformat().replace("+00:00", "Z"))
        approval = new_approval(
            candidate,
            approval_ref="mcp-confirmation:" + digest([preview_id, confirmation, uuid.uuid4().hex])[:24],
            approved_at=approved_at,
        )

        expected_candidate_digest = digest(candidate)
        expected_approval_digest = digest(approval)

        def verify(candidate_value: dict[str, Any], approval_value: dict[str, Any]) -> dict[str, Any]:
            verified = (
                digest(candidate_value) == expected_candidate_digest
                and digest(approval_value) == expected_approval_digest
                and approval_value.get("confirmation") == confirmation
            )
            return {
                "verified": verified,
                "verification_ref": (
                    "mcp-portfolio-approval:" + digest([preview_id, expected_approval_digest])[:24]
                    if verified else None
                ),
            }

        result = accept_portfolio_update(
            candidate,
            approval,
            checkpoint_store=self.checkpoint_store,
            write_store=self.native_store,
            approval_verifier=verify,
        )
        committed = self.checkpoint_store.get(portfolio_id, result["checkpoint_id"])
        read_back_projection = project_from_checkpoint_through_cursor(
            committed,
            self.native_store,
            through_commit_id=candidate.get("journal_cursor", {}).get("through_commit_id"),
            generated_at=candidate.get("snapshot_effective_at"),
        )
        read_back_portfolio = read_back_projection.get("materialization", {}).get("portfolio")
        state_matches = (
            isinstance(read_back_portfolio, dict)
            and digest(read_back_portfolio) == digest(candidate.get("reconciled_portfolio"))
        )
        if not state_matches:
            raise ConnectorWriteRejected("portfolio_readback_mismatch")
        return {
            "status": "applied",
            "preview_id": preview_id,
            "portfolio_id": portfolio_id,
            "candidate_digest": result["candidate_digest"],
            "checkpoint_id": result["checkpoint_id"],
            "accepted_at": result["accepted_at"],
            "read_back": {
                "checkpoint_id": committed["checkpoint_id"],
                "candidate_ref": committed.get("reconciliation_candidate_ref"),
                "matches": (
                    committed.get("reconciliation_candidate_ref") == candidate["candidate_id"]
                    and state_matches
                ),
                "state_digest": digest(read_back_portfolio) if isinstance(read_back_portfolio, dict) else None,
            },
        }

    def preview_account_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.checkpoint_store is None or self.account_registry is None or not self.account_providers:
            raise ConnectorWriteRejected("account_sync_unavailable")
        portfolio_id = str(payload.get("portfolio_id") or "")
        account_id = str(payload.get("account_id") or "")
        if not portfolio_id or not account_id:
            raise ConnectorWriteRejected("account_sync_scope_invalid")
        self._authorize({"account.read", "portfolio.update"}, portfolio_id=portfolio_id)
        result = build_account_sync_preview(
            portfolio_id=portfolio_id,
            account_id=account_id,
            registry=self.account_registry,
            providers=self.account_providers,
            checkpoint_store=self.checkpoint_store,
            write_store=self.native_store,
            max_age_seconds=self.account_sync_max_age_seconds,
        )
        if result.get("status") == "no_change":
            return {
                "status": "no_change",
                "portfolio_id": portfolio_id,
                "account_id": account_id,
                "provider_id": result.get("provider_id"),
                "snapshot_effective_at": result.get("snapshot_effective_at"),
                "summary": result.get("summary"),
            }
        candidate = result.get("candidate")
        review = result.get("review")
        if not isinstance(candidate, dict) or not isinstance(review, dict):
            raise ConnectorWriteRejected("account_sync_preview_invalid")
        preview_id = str(candidate.get("candidate_id") or "")
        self._register(preview_id, {
            "kind": "account_sync",
            "sync_preview": result,
            "candidate": candidate,
            "confirmation": review["approval_phrase"],
            "portfolio_id": portfolio_id,
            "account_id": account_id,
            "base_checkpoint_id": self.checkpoint_store.latest(portfolio_id).get("checkpoint_id"),
        })
        return {
            "status": "review_required",
            "preview_id": preview_id,
            "candidate_digest": candidate["candidate_digest"],
            "portfolio_id": portfolio_id,
            "account_id": account_id,
            "provider_id": result.get("provider_id"),
            "snapshot_effective_at": result.get("snapshot_effective_at"),
            "summary": review.get("summary"),
            "differences": review.get("differences"),
            "gaps": review.get("gaps"),
            "confirmation": review["approval_phrase"],
        }

    def apply_account_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.checkpoint_store is None:
            raise ConnectorWriteRejected("account_sync_unavailable")
        preview_id = str(payload.get("preview_id") or "")
        confirmation = payload.get("confirmation")
        pending = self._consume_pending(preview_id, "account_sync", confirmation, portfolio_permission="portfolio.update")
        portfolio_id = str(pending["portfolio_id"])
        candidate = pending.get("candidate")
        sync_preview = pending.get("sync_preview")
        if not isinstance(candidate, dict) or not isinstance(sync_preview, dict):
            raise ConnectorWriteRejected("account_sync_preview_invalid")
        latest_checkpoint = self.checkpoint_store.latest(portfolio_id)
        if latest_checkpoint.get("checkpoint_id") != pending.get("base_checkpoint_id"):
            raise ConnectorWriteRejected("preview_stale")
        current_cursor = journal_cursor_for_snapshot(
            self.native_store,
            portfolio_id=portfolio_id,
            snapshot_effective_at=candidate["snapshot_effective_at"],
        )
        if current_cursor != candidate.get("journal_cursor"):
            raise ConnectorWriteRejected("preview_stale")
        projection = project_from_latest_checkpoint_through_cursor(
            self.checkpoint_store,
            self.native_store,
            portfolio_id=portfolio_id,
            through_commit_id=current_cursor.get("through_commit_id"),
            generated_at=candidate.get("created_at"),
            identity_scope_account_ids={str(pending.get("account_id") or "")},
        )
        current_portfolio = projection.get("materialization", {}).get("portfolio")
        if not isinstance(current_portfolio, dict) or digest(current_portfolio) != candidate.get("current_portfolio_digest"):
            raise ConnectorWriteRejected("preview_stale")

        approved_point = max(_utc_now(), _parse_timepoint(candidate.get("created_at")))
        approved_at = timepoint(approved_point.isoformat().replace("+00:00", "Z"))
        approval = new_approval(
            candidate,
            approval_ref="mcp-account-sync:" + digest([preview_id, confirmation, uuid.uuid4().hex])[:24],
            approved_at=approved_at,
        )
        expected_candidate_digest = digest(candidate)
        expected_approval_digest = digest(approval)

        def verify(candidate_value: dict[str, Any], approval_value: dict[str, Any]) -> dict[str, Any]:
            verified = (
                digest(candidate_value) == expected_candidate_digest
                and digest(approval_value) == expected_approval_digest
                and approval_value.get("confirmation") == confirmation
            )
            return {
                "verified": verified,
                "verification_ref": (
                    "mcp-account-sync-approval:" + digest([preview_id, expected_approval_digest])[:24]
                    if verified else None
                ),
            }

        result = accept_account_sync(
            sync_preview,
            approval,
            checkpoint_store=self.checkpoint_store,
            write_store=self.native_store,
            approval_verifier=verify,
        )
        return {
            **result,
            "preview_id": preview_id,
        }

    def preview_policy_update(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.advisory_policies is None:
            raise ConnectorWriteRejected("policy_update_unavailable")
        update = payload.get("update")
        if not isinstance(update, dict):
            raise ConnectorWriteRejected("policy_update_invalid")
        portfolio_id = str(update.get("portfolio_id") or "")
        self._authorize("policy.update", portfolio_id=portfolio_id)
        preview = build_policy_update_preview(self.advisory_policies, update)
        preview_id = str(preview["preview_id"])
        self._register(preview_id, {
            "kind": "policy_update",
            "preview": preview,
            "confirmation": preview["confirmation"],
            "portfolio_id": portfolio_id,
        })
        return {
            "status": "review_required",
            "preview_id": preview_id,
            "candidate_digest": preview["candidate_digest"],
            "portfolio_id": portfolio_id,
            "current_policy_id": preview["current_policy_id"],
            "next_policy_id": preview["next_policy"]["policy_id"],
            "changed_rule_keys": preview["changed_rule_keys"],
            "confirmation": preview["confirmation"],
        }

    def apply_policy_update(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.advisory_policies is None:
            raise ConnectorWriteRejected("policy_update_unavailable")
        preview_id = str(payload.get("preview_id") or "")
        pending = self._consume_pending(preview_id, "policy_update", payload.get("confirmation"),
                                        portfolio_permission="policy.update")
        result = apply_policy_update(self.advisory_policies, pending["preview"])
        return {**result, "preview_id": preview_id}

    def preview_opinion_weighting_update(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.opinion_weighting is None:
            raise ConnectorWriteRejected("opinion_weighting_update_unavailable")
        update = payload.get("update")
        if not isinstance(update, dict):
            raise ConnectorWriteRejected("opinion_weighting_update_invalid")
        self._authorize("opinion.update")
        preview = build_weighting_update_preview(self.opinion_weighting, update)
        preview_id = str(preview["preview_id"])
        self._register(preview_id, {
            "kind": "opinion_weighting_update",
            "preview": preview,
            "confirmation": preview["confirmation"],
        })
        return {
            "status": "review_required",
            "preview_id": preview_id,
            "candidate_digest": preview["candidate_digest"],
            "current_policy_version": preview["current_policy_version"],
            "next_policy_version": preview["next_policy_version"],
            "changed_sections": preview["changed_sections"],
            "confirmation": preview["confirmation"],
        }

    def apply_opinion_weighting_update(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.opinion_weighting is None:
            raise ConnectorWriteRejected("opinion_weighting_update_unavailable")
        preview_id = str(payload.get("preview_id") or "")
        self._authorize("opinion.update", approve=True)
        pending = self._consume_pending(preview_id, "opinion_weighting_update", payload.get("confirmation"))
        result = apply_weighting_update(self.opinion_weighting, pending["preview"])
        return {**result, "preview_id": preview_id}

    def _verify_connector_confirmation(
        self, payload: dict[str, Any], pending: dict[str, Any], *,
        action: str, target: dict[str, str], base_version: str | None,
    ) -> None:
        confirmation = pending["confirmation"]
        preview_id = str(payload["preview_id"])
        preview = pending["preview"]
        envelope = {
            "operation": {"action": action, "target": target, "state": "awaiting_approval"},
            "approval_required": True,
            "apply_state": "not_applied",
            "preview": {
                "preview_id": preview_id,
                "action": action,
                "target": target,
                "base_version": base_version,
                "canonical_payload": preview,
                "payload_digest": digest(preview),
                "expires_at": timepoint(pending["expires_at"].isoformat()),
            },
        }
        try:
            approval = self.approval_store.issue(
                envelope,
                principal=self.principal,
                grant=self.grant,
                interaction_ref="mcp-confirmation:" + digest([preview_id, confirmation])[:24],
                approval_method="mcp_explicit_confirmation",
            )
        except ApprovalRejected as exc:
            raise ConnectorWriteRejected(exc.code) from exc
        verification = self.approval_store.verify(approval, self.principal, self.grant)
        if verification.get("verified") is not True or not verification.get("verification_ref"):
            raise ConnectorWriteRejected("trusted_approval_required")

    def preview_monitor_update(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.monitor_registry is None:
            raise ConnectorWriteRejected("monitor_update_unavailable")
        self._authorize("monitor.update")
        update = payload.get("update")
        if not isinstance(update, dict):
            raise ConnectorWriteRejected("monitor_update_invalid")
        try:
            preview = build_monitor_update_preview(self.monitor_registry, update)
        except MonitorRegistryError as exc:
            raise ConnectorWriteRejected(exc.code) from exc
        preview_id = "monitor-preview:" + uuid.uuid4().hex
        preview["preview_id"] = preview_id
        self._register(preview_id, {
            "kind": "monitor_update",
            "preview": preview,
            "confirmation": preview["confirmation"],
            "expires_at": _utc_now() + timedelta(minutes=5),
        })
        return {
            "status": "review_required",
            "preview_id": preview_id,
            "candidate_digest": preview["candidate_digest"],
            "action": preview["action"],
            "monitor_id": preview["monitor_id"],
            "next_monitor": deepcopy(preview["next_monitor"]),
            "confirmation": preview["confirmation"],
        }

    def apply_monitor_update(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.monitor_registry is None:
            raise ConnectorWriteRejected("monitor_update_unavailable")
        self._authorize("monitor.update", approve=True)
        preview_id = str(payload.get("preview_id") or "")
        pending = self._consume_pending(preview_id, "monitor_update", payload.get("confirmation"))
        preview = pending["preview"]
        self._verify_connector_confirmation(
            payload, pending, action="monitor.update", target={"monitor_id": preview["monitor_id"]},
            base_version=preview["base_digest"],
        )
        try:
            result = apply_monitor_update(self.monitor_registry, preview)
        except MonitorRegistryError as exc:
            raise ConnectorWriteRejected(exc.code) from exc
        return {**result, "preview_id": preview_id}

    def preview_session_materialization(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.session_exchange_root is None:
            raise ConnectorWriteRejected("session_materialization_unavailable")
        self._authorize("session.materialize")
        session_date = str(payload.get("session_date") or "")
        if not session_date:
            raise ConnectorWriteRejected("session_materialization_date_invalid")
        try:
            preview = build_session_materialization_preview(
                self.native_knowledge,
                session_date=session_date,
                exchange_root=self.session_exchange_root,
                candidate_symbols=(
                    [str(value) for value in payload.get("candidate_symbols") or []]
                    if "candidate_symbols" in payload else None
                ),
                candidate_selections=(
                    [dict(value) for value in payload.get("candidate_selections") or []]
                    if "candidate_selections" in payload else None
                ),
            )
        except SessionMaterializationError as exc:
            raise ConnectorWriteRejected(exc.code, details=exc.details) from exc
        if preview["status"] == "already_current":
            return {
                "status": "already_current",
                "session_date": preview["session_date"],
                "base_generation_id": preview["base_generation_id"],
                "candidate_symbols": preview["candidate_symbols"],
                "candidate_selections": preview.get("candidate_selections", []),
                "candidate_selection": preview["candidate_selection"],
                "selected_claim_count": preview["selected_claim_count"],
                "changes": preview["changes"],
            }
        now = _utc_now()
        # Recompute eligibility and exchange state at the current time. A new
        # proposed event timestamp alone does not change an existing review.
        plan = preview["plan"]
        previous = next(((key, row) for key, row in self.pending.items()
                         if row["kind"] == "session_materialization" and row["expires_at"] > now
                         and {**row["preview"]["plan"], "event_time": plan["event_time"]} == plan), None)
        if previous is None:
            preview_id = "session-materialization:" + digest([preview["plan_digest"], uuid.uuid4().hex])[:24]
            expires_at = now + timedelta(minutes=5)
            self._register(preview_id, {
                "kind": "session_materialization",
                "preview": preview,
                "confirmation": preview["confirmation"],
                "expires_at": expires_at,
            })
        else:
            preview_id, pending = previous
            preview = pending["preview"]
            expires_at = pending["expires_at"]
        return {
            "status": "review_required",
            "preview_id": preview_id,
            "session_date": preview["session_date"],
            "plan_digest": preview["plan_digest"],
            "base_generation_id": preview["base_generation_id"],
            "candidate_symbols": preview["candidate_symbols"],
            "candidate_selections": preview.get("candidate_selections", []),
            "candidate_selection": preview["candidate_selection"],
            "selected_claim_count": preview["selected_claim_count"],
            "changes": preview["changes"],
            "expires_at": timepoint(expires_at.isoformat()),
            "confirmation": preview["confirmation"],
        }

    def apply_session_materialization(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.session_exchange_root is None:
            raise ConnectorWriteRejected("session_materialization_unavailable")
        self._authorize("session.materialize", approve=True)
        preview_id = str(payload.get("preview_id") or "")
        pending = self._consume_pending(preview_id, "session_materialization", payload.get("confirmation"))
        preview = pending["preview"]
        self._verify_connector_confirmation(
            payload, pending, action="session.materialize", target={"session_date": preview["session_date"]},
            base_version=preview["base_generation_id"],
        )
        try:
            result = apply_session_materialization(
                preview,
                self.native_knowledge,
                exchange_root=self.session_exchange_root,
            )
        except SessionMaterializationError as exc:
            if exc.code == "session_materialization_preview_stale":
                raise ConnectorWriteRejected("preview_stale") from exc
            raise ConnectorWriteRejected(exc.code, details=exc.details) from exc
        return {**result, "preview_id": preview_id}

    def handlers(self) -> dict[str, Callable[[dict[str, Any]], dict[str, Any]]]:
        permissions = {str(value) for value in self.grant.get("permissions") or []}
        allowlist = {str(value) for value in self.grant.get("tool_allowlist") or []}

        def allowed(name: str) -> bool:
            return not allowlist or name in allowlist

        result: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {}
        if self.plan_updates is not None and "plan.update" in permissions:
            if allowed("preview_plan_update"):
                result["preview_plan_update"] = self.plan_updates.preview
            if "operation.approve" in permissions and allowed("apply_plan_update"):
                result["apply_plan_update"] = self.plan_updates.apply
        if ({"knowledge.commit", "operation.approve"}.issubset(permissions)
                and self.grant.get("request_policy", {}).get("knowledge_registration") == "append_only"
                and allowed("register_knowledge")):
            result["register_knowledge"] = self.register_knowledge
        if "knowledge.commit" in permissions and allowed("preview_knowledge_update"):
            result["preview_knowledge_update"] = self.preview_knowledge
            if "operation.approve" in permissions and allowed("apply_knowledge_update"):
                result["apply_knowledge_update"] = self.apply_knowledge
        if self.checkpoint_store is not None and "portfolio.update" in permissions:
            if allowed("preview_portfolio_update"):
                result["preview_portfolio_update"] = self.preview_portfolio
            if "operation.approve" in permissions and allowed("apply_portfolio_update"):
                result["apply_portfolio_update"] = self.apply_portfolio
            if (
                self.account_registry is not None
                and self.account_providers
                and "account.read" in permissions
                and allowed("preview_account_sync")
            ):
                result["preview_account_sync"] = self.preview_account_sync
                if "operation.approve" in permissions and allowed("apply_account_sync"):
                    result["apply_account_sync"] = self.apply_account_sync
        if self.advisory_policies is not None and "policy.update" in permissions:
            if allowed("preview_policy_update"):
                result["preview_policy_update"] = self.preview_policy_update
            if "operation.approve" in permissions and allowed("apply_policy_update"):
                result["apply_policy_update"] = self.apply_policy_update
        if self.opinion_weighting is not None and "opinion.update" in permissions:
            if allowed("preview_opinion_weighting_update"):
                result["preview_opinion_weighting_update"] = self.preview_opinion_weighting_update
            if "operation.approve" in permissions and allowed("apply_opinion_weighting_update"):
                result["apply_opinion_weighting_update"] = self.apply_opinion_weighting_update
        if self.monitor_registry is not None and "monitor.update" in permissions:
            if allowed("preview_monitor_update"):
                result["preview_monitor_update"] = self.preview_monitor_update
            if "operation.approve" in permissions and allowed("apply_monitor_update"):
                result["apply_monitor_update"] = self.apply_monitor_update
        if self.session_exchange_root is not None and "session.materialize" in permissions:
            if allowed("preview_session_materialization"):
                result["preview_session_materialization"] = self.preview_session_materialization
            if "operation.approve" in permissions and allowed("apply_session_materialization"):
                result["apply_session_materialization"] = self.apply_session_materialization
        return result


def _provider_child_env() -> dict[str, str]:
    """Return a deliberately small environment for provider subprocesses."""
    allowed = ("LANG", "LC_ALL", "TZ", "SSL_CERT_FILE")
    return {key: os.environ[key] for key in allowed if key in os.environ}


def _provider_unavailable(capability: str) -> dict[str, Any]:
    return result_envelope(
        capability=capability,
        producer="trademind.market.provider-process",
        status="unavailable",
        data=None,
        authority="market_observation",
        freshness="unknown",
        source_mode="live_fetch",
        warnings=["Market provider process is unavailable."],
        gaps=[{
            "gap_code": "market_provider_process_unavailable",
            "required_capability": capability,
            "scope": None,
            "reason": "The configured market provider process did not return a usable result.",
            "impact": "Current market observations are unavailable for this request.",
            "recoverable": True,
        }],
        permissions_used=["market.read"],
    )


def build_toss_readonly_subprocess_handlers(
    runtime_root: Path,
    *,
    secret_file: Path,
    provider_workspace: Path | None = None,
    timeout_seconds: float = 50.0,
) -> dict[str, MarketHandler]:
    """Bind self-contained Toss reads through a scrubbed provider subprocess."""
    runtime_root = runtime_root.resolve()
    provider_workspace = provider_workspace.resolve() if provider_workspace is not None else None
    secret_file = secret_file.resolve()
    if not secret_file.is_file():
        raise ValueError("market provider secret file is not configured")
    worker = runtime_root / "protocol" / "v1" / "providers" / "toss_readonly_worker.py"
    if not worker.is_file():
        raise ValueError("market provider worker is unavailable")
    cache: dict[str, tuple[float, dict[str, Any]]] = {}

    def cache_key(capability: str, payload: dict[str, Any]) -> str:
        normalized = deepcopy(payload)
        if isinstance(normalized.get("symbols"), list):
            normalized["symbols"] = sorted(str(value) for value in normalized["symbols"])
        return digest([capability, normalized])

    def invoke(capability: str, payload: dict[str, Any]) -> dict[str, Any]:
        key = cache_key(capability, payload)
        now = time.monotonic()
        cached = cache.get(key)
        if cached is not None and cached[0] > now:
            value = deepcopy(cached[1])
            value["source_mode"] = "cache"
            value["freshness"] = "cached"
            return value
        request = {"capability": capability, "input": dict(payload)}
        try:
            command = [sys.executable, str(worker)]
            if provider_workspace is not None:
                command.extend(["--provider-workspace", str(provider_workspace)])
            command.extend(["--secret-file", str(secret_file)])
            completed = subprocess.run(
                command,
                input=json.dumps(request, ensure_ascii=False),
                text=True,
                capture_output=True,
                env=_provider_child_env(),
                timeout=timeout_seconds,
                check=False,
            )
            if completed.returncode != 0 or not completed.stdout.strip():
                return _provider_unavailable(capability)
            value = json.loads(completed.stdout)
            result = value if isinstance(value, dict) else _provider_unavailable(capability)
            if result.get("status") in {"ok", "partial"}:
                ttl = 3.0 if capability == "market.quote" else 15.0
                cache[key] = (time.monotonic() + ttl, deepcopy(result))
            return result
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
            return _provider_unavailable(capability)

    return {
        "market.quote": lambda payload: invoke("market.quote", payload),
        "market.ohlcv": lambda payload: invoke("market.ohlcv", payload),
    }


def build_account_readonly_subprocess_provider(
    runtime_root: Path,
    *,
    provider_id: str,
    secret_file: Path,
    timeout_seconds: float = 50.0,
) -> AccountSnapshotReader:
    """Bind one credential-backed account reader behind a scrubbed subprocess.

    The parent process holds only the opaque provider account reference. Actual
    account numbers and credentials are resolved inside the child from the
    explicitly mounted secret file and are never returned to the MCP surface.
    """

    if provider_id not in {"toss_securities", "nhplug"}:
        raise ValueError("unsupported account provider binding")
    runtime_root = runtime_root.resolve()
    secret_file = secret_file.expanduser().resolve()
    if not secret_file.is_file():
        raise ValueError("account provider secret file is not configured")
    worker = runtime_root / "protocol" / "v1" / "providers" / "account_readonly_worker.py"
    if not worker.is_file():
        raise ValueError("account provider worker is unavailable")

    def invoke(binding: dict[str, Any]) -> dict[str, Any]:
        request = {"binding": deepcopy(binding)}
        try:
            completed = subprocess.run(
                [
                    sys.executable,
                    str(worker),
                    "--provider-id",
                    provider_id,
                    "--secret-file",
                    str(secret_file),
                ],
                input=json.dumps(request, ensure_ascii=False),
                text=True,
                capture_output=True,
                env=_provider_child_env(),
                timeout=timeout_seconds,
                check=False,
            )
            if completed.returncode != 0 or not completed.stdout.strip():
                raise RuntimeError("account_provider_process_unavailable")
            value = json.loads(completed.stdout)
            if not isinstance(value, dict):
                raise RuntimeError("account_provider_process_unavailable")
            return value
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
            raise RuntimeError("account_provider_process_unavailable") from exc

    return invoke


def build_reference_gateway(
    *,
    runtime_root: Path,
    manifest: Path,
    legacy_workspace: Path | None = None,
    personal_data_root: Path | None = None,
    market_provider: str = "none",
    market_secret_file: Path | None = None,
    native_store_root: Path | None = None,
    read_only_stores: bool = False,
    advisory_state_root: Path | None = None,
    advisory_plan_root: Path | None = None,
    plan_verification_root: Path | None = None,
    plan_verification_id: str | None = None,
    plan_preview_ttl_seconds: int = 300,
    historical_decision_root: Path | None = None,
    historical_transaction_root: Path | None = None,
    portfolio_checkpoint_root: Path | None = None,
    approval_store_root: Path | None = None,
    write_principal: dict[str, Any] | None = None,
    write_grant: dict[str, Any] | None = None,
    account_bindings: Iterable[Mapping[str, Any]] | None = None,
    account_snapshot_providers: Mapping[str, AccountSnapshotReader] | None = None,
    account_provider_secret_files: Mapping[str, Path] | None = None,
    account_sync_max_age_seconds: int = 300,
    account_cache_ttl_seconds: int = 30,
    account_observation_root: Path | None = None,
    account_observation_policy_file: Path | None = None,
    account_observation_key_file: Path | None = None,
    account_observation_read_only: bool = False,
    session_exchange_root: Path | None = None,
) -> ReadOnlyGatewayFacade:
    if read_only_stores and (write_principal is not None or write_grant is not None):
        raise ValueError("Read-only stores cannot receive write authority")
    runtime_root = runtime_root.resolve()
    legacy_workspace = legacy_workspace.resolve() if legacy_workspace is not None else None
    personal_data_root = personal_data_root.expanduser().resolve() if personal_data_root is not None else None
    if session_exchange_root is not None:
        session_exchange_root = session_exchange_root.resolve()
        protected = (runtime_root, legacy_workspace, personal_data_root, native_store_root,
                     advisory_state_root, advisory_plan_root, portfolio_checkpoint_root, approval_store_root)
        for root in (path.resolve() for path in protected if path is not None):
            if session_exchange_root.is_relative_to(root) or root.is_relative_to(session_exchange_root):
                raise ValueError("Session exchange must be separate from Core code and stores")
        if not session_exchange_root.is_dir():
            raise ValueError("Session exchange root is unavailable")
    market_handlers: dict[str, MarketHandler] | None = None
    if market_provider == "none":
        market_handlers = None
    elif market_provider in {"toss-readonly-subprocess", "toss-native-subprocess"}:
        if market_secret_file is None:
            raise ValueError("market provider secret file is required")
        market_handlers = build_toss_readonly_subprocess_handlers(
            runtime_root,
            secret_file=market_secret_file,
            provider_workspace=legacy_workspace if market_provider == "toss-readonly-subprocess" else None,
        )
    else:
        raise ValueError("unsupported market provider binding")

    configured_account_providers: dict[str, AccountSnapshotReader] = dict(account_snapshot_providers or {})
    account_bindings = list(account_bindings) if account_bindings is not None else None
    for provider_id, secret_file in (account_provider_secret_files or {}).items():
        if provider_id in configured_account_providers:
            raise ValueError("account provider configured more than once")
        configured_account_providers[provider_id] = build_account_readonly_subprocess_provider(
            runtime_root,
            provider_id=provider_id,
            secret_file=secret_file,
        )
    if configured_account_providers and account_bindings is None:
        raise ValueError("account bindings are required for account providers")

    history_handlers = None
    connector_handlers = None
    connector_review = None
    connector_discard = None
    native_store: NativeWriteStore | None = None
    native_knowledge: NativeKnowledgeStore | None = None
    historical_decisions: HistoricalDecisionStore | None = None
    historical_transactions: HistoricalTransactionStore | None = None
    open_items: OpenItemStore | None = None
    advisory_policies: AdvisoryPolicyStore | None = None
    advisory_plans: AdvisoryPlanStore | None = None
    opinion_weighting: OpinionWeightingStore | None = None
    monitor_registry: MonitorRegistryStore | None = None
    personal_store: PersonalDataStore | None = None
    configured_portfolio_ids: list[str] = []
    plan_portfolio_stores: dict[str, AdvisoryPlanStore] = {}
    if advisory_state_root is not None:
        root = advisory_state_root.resolve()
        candidate_open_items = OpenItemStore(root / "open-items")
        candidate_policies = AdvisoryPolicyStore(root / "policies", read_only=read_only_stores)
        candidate_plans = AdvisoryPlanStore(root / "plans", read_only=read_only_stores)
        candidate_opinion_weighting = OpinionWeightingStore(root / "opinion-weighting", read_only=read_only_stores)
        monitor_registry = MonitorRegistryStore(root / "monitors", read_only=read_only_stores)
        if candidate_open_items.exists():
            candidate_open_items.validate()
            open_items = candidate_open_items
        if candidate_policies.exists():
            candidate_policies.validate()
            advisory_policies = candidate_policies
        candidate_plans.validate()
        advisory_plans = candidate_plans
        if candidate_opinion_weighting.exists():
            candidate_opinion_weighting.validate()
            opinion_weighting = candidate_opinion_weighting
    if advisory_plan_root is not None:
        advisory_plans = AdvisoryPlanStore(advisory_plan_root, read_only=read_only_stores)
        advisory_plans.validate()
    if plan_verification_root is not None or plan_verification_id is not None:
        if advisory_plans is None or not plan_verification_root or not str(plan_verification_id or "").startswith("verification:"):
            raise ValueError("Plan verification requires an explicit verification namespace and separate store")
        verify_root = plan_verification_root.resolve()
        protected = [advisory_plans.root, runtime_root]
        protected.extend(root.resolve() for root in (personal_data_root, native_store_root, approval_store_root) if root is not None)
        if any(verify_root == root or verify_root.is_relative_to(root) or root.is_relative_to(verify_root) for root in protected):
            raise ValueError("Plan verification storage must be separate")
        plan_portfolio_stores[str(plan_verification_id)] = AdvisoryPlanStore(verify_root, read_only=read_only_stores)
    def plan_store_for(portfolio_id: str) -> AdvisoryPlanStore:
        return plan_portfolio_stores.get(portfolio_id, advisory_plans)
    if historical_decision_root is not None:
        candidate = HistoricalDecisionStore(historical_decision_root.resolve())
        if candidate.exists():
            candidate.validate()
            historical_decisions = candidate
    if historical_transaction_root is not None:
        candidate = HistoricalTransactionStore(historical_transaction_root.resolve())
        if candidate.exists():
            candidate.validate()
            historical_transactions = candidate
    if native_store_root is not None:
        native_store = NativeWriteStore(native_store_root.resolve(), read_only=read_only_stores)
        native_knowledge = NativeKnowledgeStore(native_store_root.resolve(), read_only=read_only_stores)
        if read_only_stores:
            native_store.read_journal()
            native_knowledge.read_journal()
        history_handlers = {
            "decision.history": lambda payload: get_decision_history(
                native_store,
                portfolio_id=str(payload["portfolio_id"]),
                status=payload.get("status"),
                limit=int(payload.get("limit", 50)),
                historical_store=historical_decisions,
            ),
            "transaction.history": lambda payload: get_transaction_history(
                native_store,
                portfolio_id=str(payload["portfolio_id"]),
                account_id=str(payload["account_id"]) if payload.get("account_id") is not None else None,
                limit=int(payload.get("limit", 100)),
                historical_store=historical_transactions,
            ),
        }

    handlers = build_compatibility_handlers(
        legacy_workspace if personal_data_root is None else None,
        market_handlers=market_handlers,
        history_handlers=history_handlers,
    )
    if open_items is not None:
        handlers["openitem.current"] = lambda payload: get_open_items(
            open_items,
            portfolio_id=str(payload["portfolio_id"]),
            limit=int(payload.get("limit", 50)),
        )
    if advisory_policies is not None:
        handlers["policy.current"] = lambda payload: get_current_policy(
            advisory_policies,
            portfolio_id=str(payload["portfolio_id"]),
        )
    if advisory_plans is not None:
        handlers["plan.active"] = lambda payload: get_active_plans(
            plan_store_for(str(payload["portfolio_id"])),
            portfolio_id=str(payload["portfolio_id"]),
        )
    if opinion_weighting is not None:
        handlers["opinion.weighting.current"] = lambda _payload: get_opinion_weighting_result(opinion_weighting)
    if personal_data_root is not None:
        personal_store = PersonalDataStore(personal_data_root)
        verification = personal_store.verify()
        configured_portfolio_ids = [str(value) for value in verification.get("portfolio_ids") or []]
        handlers.update({
            "portfolio.state": lambda payload: get_native_portfolio_state(
                personal_store,
                str(payload["portfolio_id"]),
            ),
            "knowledge.current": lambda payload: get_native_current_knowledge(
                personal_store,
                max_outlook=int(payload.get("max_outlook", 20)),
                native_knowledge=native_knowledge,
            ),
            "knowledge.search": lambda payload: search_native_knowledge(
                personal_store,
                str(payload.get("query") or ""),
                limit=int(payload.get("limit", 20)),
                filters=payload.get("filters"),
                native_knowledge=native_knowledge,
            ),
        })
    elif native_knowledge is not None and native_knowledge.has_generations():
        handlers.update({
            "knowledge.current": lambda payload: get_native_current_knowledge(
                None,
                max_outlook=int(payload.get("max_outlook", 20)),
                native_knowledge=native_knowledge,
            ),
            "knowledge.search": lambda payload: search_native_knowledge(
                None,
                str(payload.get("query") or ""),
                limit=int(payload.get("limit", 20)),
                filters=payload.get("filters"),
                native_knowledge=native_knowledge,
            ),
        })
    if opinion_weighting is not None and (personal_store is not None or native_knowledge is not None):
        def opinion_claims() -> list[dict[str, Any]]:
            baseline = personal_store.knowledge_projection() if personal_store is not None else {"claims": []}
            by_claim = {
                str(row.get("claim_id")): dict(row)
                for row in baseline.get("claims") or []
                if isinstance(row, dict) and row.get("claim_id")
            }
            overlay = native_knowledge.overlay() if native_knowledge is not None else None
            if overlay is not None:
                for row in overlay.get("claims") or []:
                    if isinstance(row, dict) and row.get("claim_id"):
                        by_claim[str(row["claim_id"])] = dict(row)
            return list(by_claim.values())

        handlers["opinion.consensus"] = lambda payload: result_envelope(
            capability="opinion.consensus",
            producer="investkitchen.opinion-weighting",
            status="ok",
            data=build_opinion_consensus(
                opinion_weighting.read(),
                opinion_claims(),
                question=str(payload.get("question") or ""),
                horizon=str(payload.get("horizon") or "weeks"),
                mode=str(payload.get("mode")) if payload.get("mode") is not None else None,
            ),
            authority="derived_calculation",
            freshness="local",
            source_mode="local_store",
            permissions_used=["opinion.read", "knowledge.read"],
        )
    if portfolio_checkpoint_root is not None:
        if native_store is None:
            raise ValueError("portfolio checkpoint root requires native store root")
        checkpoint_store = PortfolioCheckpointStore(portfolio_checkpoint_root.resolve(), read_only=read_only_stores)
        if read_only_stores:
            checkpoint_store.read_all()
        handlers["portfolio.state"] = lambda payload: get_materialized_portfolio_state(
            checkpoint_store,
            native_store,
            str(payload["portfolio_id"]),
        )
    write_configured = any(value is not None for value in (
        approval_store_root,
        write_principal,
        write_grant,
    ))
    if write_configured:
        if native_store is None or native_knowledge is None:
            raise ValueError("connector writes require native store root")
        if approval_store_root is None or not isinstance(write_principal, dict) or not isinstance(write_grant, dict):
            raise ValueError("connector writes require approval store, principal, and grant")
        checkpoint_store = (
            PortfolioCheckpointStore(portfolio_checkpoint_root.resolve())
            if portfolio_checkpoint_root is not None else None
        )
        coordinator = _ConnectorWriteCoordinator(
            native_store=native_store,
            native_knowledge=native_knowledge,
            checkpoint_store=checkpoint_store,
            approval_store=TrustedApprovalStore(approval_store_root.resolve()),
            principal=write_principal,
            grant=write_grant,
            account_registry=AccountBindingRegistry(account_bindings or []) if account_bindings is not None else None,
            account_providers=configured_account_providers,
            account_sync_max_age_seconds=account_sync_max_age_seconds,
            advisory_policies=advisory_policies,
            advisory_plans=advisory_plans,
            plan_portfolio_stores=plan_portfolio_stores,
            plan_preview_ttl_seconds=plan_preview_ttl_seconds,
            opinion_weighting=opinion_weighting,
            monitor_registry=monitor_registry,
            session_exchange_root=session_exchange_root,
            knowledge_baseline=personal_store.knowledge_projection if personal_store is not None else None,
        )
        connector_handlers = coordinator.handlers()
        connector_review = coordinator.review
        connector_discard = coordinator.discard
    if plan_portfolio_stores:
        if set(plan_portfolio_stores) & set(configured_portfolio_ids):
            raise ValueError("Plan verification namespace conflicts with a personal Portfolio")
        configured_portfolio_ids.extend(plan_portfolio_stores)
    account_reader = None
    if account_observation_read_only and configured_account_providers:
        raise ValueError("Read-only observation consumers must not receive broker credentials or providers")
    if account_bindings is not None and (configured_account_providers or account_observation_read_only):
        account_reader = AccountStateReader(
            AccountBindingRegistry(account_bindings), configured_account_providers,
            portfolio_ids=configured_portfolio_ids, cache_ttl_seconds=account_cache_ttl_seconds,
            max_age_seconds=account_sync_max_age_seconds,
            max_stale_seconds=max(900, account_sync_max_age_seconds),
        )
    account_read = account_reader.read if account_reader is not None else None
    observation_options = (account_observation_root, account_observation_policy_file, account_observation_key_file)
    if account_observation_read_only and any(value is None for value in observation_options):
        raise ValueError("Read-only observation consumers require a signed shared observation store")
    if any(value is not None for value in observation_options):
        if account_reader is None or any(value is None for value in observation_options):
            raise ValueError("Automatic observations require a reader, private data root, approved policy and signing key")
        protected = [runtime_root]
        protected.extend(path.resolve() for path in (
            personal_data_root, native_store_root, portfolio_checkpoint_root, approval_store_root, advisory_state_root,
        ) if path is not None)
        root = account_observation_root.resolve()
        if any(root == path or root.is_relative_to(path) or path.is_relative_to(root) for path in protected):
            raise ValueError("Broker observation data must be separate from product and canonical stores")
        if any(config.resolve() == path or config.resolve().is_relative_to(path)
               for config in (account_observation_policy_file, account_observation_key_file) for path in protected):
            raise ValueError("Broker observation consent and signing key must be outside product and canonical stores")
        observation_store = ApprovedObservationStore(account_observation_root, account_observation_policy_file, account_observation_key_file)
        for row in observation_store.scopes():
            if row["portfolio_id"] not in configured_portfolio_ids:
                raise ValueError("Automatic observation portfolio scope is not configured")
            observation_store.authorize(account_reader.registry.resolve(row["portfolio_id"], row["account_id"]))
        service = CurrentAccountService(account_reader, observation_store, read_only=account_observation_read_only)
        account_read = service.read
        if "portfolio.state" in handlers:
            original_portfolio_read = handlers["portfolio.state"]
            handlers["portfolio.state"] = lambda payload: overlay_current_accounts(
                original_portfolio_read(payload), service, str(payload["portfolio_id"]),
            )
    return ReadOnlyGatewayFacade(
        workspace=legacy_workspace or runtime_root,
        manifest=manifest.resolve(),
        handlers=handlers,
        connector_handlers=connector_handlers,
        connector_review=connector_review,
        connector_discard=connector_discard,
        portfolio_ids=configured_portfolio_ids,
        plan_history_reader=(lambda **kwargs: get_plan_history(plan_store_for(kwargs["portfolio_id"]), **kwargs)) if advisory_plans is not None else None,
        plan_store=advisory_plans,
        account_state_reader=account_read,
        monitor_reader=monitor_registry.list_monitors if monitor_registry is not None else None,
        knowledge_generation_reader=native_knowledge.get_generation if native_knowledge is not None else None,
        native_knowledge=native_knowledge,
    )
