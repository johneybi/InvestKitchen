"""Authenticated, account-scoped T24 review and apply for the WSL local profile."""

from dataclasses import dataclass
from datetime import date, datetime
import json
import re
import secrets
import threading

import anyio
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from protocol.v1.adapters.common import digest, public_reference
from protocol.v1.runtime.asset_identity import canonical_asset_identity, public_asset_identity
from protocol.v1.runtime.portfolio_checkpoint import (
    CheckpointError, project_from_checkpoint_through_cursor, project_from_latest_checkpoint,
)
from protocol.v1.runtime.portfolio_update_service import (
    PortfolioUpdateError, accept_portfolio_update, build_portfolio_update_preview, new_approval,
)
from protocol.v1.runtime.research_thesis_store import ThesisError, token_matches
from protocol.v1.transport.research_thesis_http import TOKEN, body

API = "/api/v1/manual-portfolios"
REVIEW = "/portfolio-update-review"
SOURCE = "user-observation:desktop:"
SOURCE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
HASH = re.compile(r"[0-9a-f]{64}")
FIELDS = {"quantity", "observed_at", "effective_at", "recorded_at", "value", "cost_basis_values",
          "avg_cost_values", "valuation", "state", "quantity_status", "quantity_basis"}
STALE = {"preview_stale", "checkpoint_effective_at_not_increasing"}


@dataclass
class PendingReview:
    session_key: str
    target: tuple[str, str]
    base_version: str
    expires_at: int
    content_hash: str
    candidate: dict
    receipt: dict | None = None


def review_value(value):
    if isinstance(value, list):
        return [review_value(item) for item in value]
    if isinstance(value, dict):
        return {key: review_value(item) for key, item in value.items() if key != "source_evidence"}
    return value


def observation_time(value):
    if isinstance(value, dict) and set(value) == {"precision", "value"}:
        raw = value["value"]
        if isinstance(raw, str):
            if value["precision"] == "date_only" and date.fromisoformat(raw).isoformat() == raw:
                return value
            if (value["precision"] == "source_exact"
                    and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)", raw)):
                datetime.fromisoformat(raw.replace("Z", "+00:00"))
                return value
    raise ValueError("Invalid observation time")


def quantity_updates(values, state, account_id):
    request_fields = {"base_version", "source_id", "snapshot_effective_at", "rows", "batch"}
    if not isinstance(values, dict) or set(values) != request_fields:
        raise ValueError("Invalid observation fields")
    if (not isinstance(values["source_id"], str) or not SOURCE_ID.fullmatch(values["source_id"])
            or type(values["batch"]) is not bool or not isinstance(values["rows"], list)
            or not 1 <= len(values["rows"]) <= (200 if values["batch"] else 1)):
        raise ValueError("Invalid observation rows")
    positions = {row["position_id"] for row in state["positions"]}
    cash = {row["cash_id"] for row in state["cash"]}
    positions_in, cash_in = [], []
    for row in values["rows"]:
        if not isinstance(row, dict):
            raise ValueError("Invalid observation row")
        if set(row) == {"position_id", "quantity"} and isinstance(row["position_id"], str):
            if row["position_id"] not in positions:
                raise ThesisError(404, "row_outside_account")
            quantity = row["quantity"]
            if type(quantity) not in (float, int) or not 0 <= quantity <= 2**53 - 1:
                raise ValueError("Invalid quantity")
            positions_in.append({**row, "account_id": account_id})
        elif set(row) == {"cash_id", "amount"} and isinstance(row["cash_id"], str):
            if row["cash_id"] not in cash:
                raise ThesisError(404, "row_outside_account")
            amount = row["amount"]
            if type(amount) not in (float, int) or not -(2**53 - 1) <= amount <= 2**53 - 1:
                raise ValueError("Invalid amount")
            cash_in.append(row)
        else:
            raise ValueError("Invalid observation row")
    return {
        "request_version": 1, "portfolio_id": state["portfolio_id"], "reconcile_account_id": account_id,
        "snapshot_effective_at": observation_time(values["snapshot_effective_at"]),
        "source_ref": SOURCE + values["source_id"],
        "changes": {"position_observations": positions_in, "cash_amounts": cash_in},
    }


class LocalPortfolioHTTP:
    def __init__(self, local_session, checkpoints, writes):
        self.local_session = local_session
        self.checkpoints = checkpoints
        self.writes = writes
        self.reviews: dict[str, PendingReview] = {}
        self.lock = threading.Lock()

    def _auth(self, token, target=None, *, csrf=None, write=False):
        session, grant = self.local_session.store.identity(token)
        if "portfolio.read" not in grant.permissions or (write and "portfolio.update" not in grant.permissions):
            raise ThesisError(403, "portfolio_permission_denied")
        pairs = {(scope.portfolio_id, scope.account_id) for scope in grant.portfolio_account_scope}
        if target is not None and target not in pairs:
            raise ThesisError(404, "account_outside_scope")
        if write and not token_matches(csrf, session["csrf"]):
            raise ThesisError(403, "invalid_csrf")
        return session, grant, pairs

    def get_portfolio_state(self, target):
        portfolio_id, account_id = target
        try:
            projection = project_from_latest_checkpoint(self.checkpoints, self.writes, portfolio_id=portfolio_id)
        except CheckpointError as exc:
            raise ThesisError(503, "portfolio_checkpoint_unavailable") from exc
        portfolio, checkpoint = projection["materialization"]["portfolio"], projection["checkpoint"]
        account = next((row for row in portfolio["accounts"] if row["account_id"] == account_id), None)
        if account is None:
            raise ThesisError(404, "account_unavailable")
        observed = next((row for row in portfolio["completeness"]["accounts"] if row["account_id"] == account_id), {})
        positions = []
        for row in portfolio["positions"]:
            if row["account_id"] == account_id:
                asset = row["asset"]
                positions.append({"position_id": public_reference(row["position_id"]), "quantity": row["quantity"],
                                  "observed_at": row.get("observed_at"), "state": row["state"],
                                  **{key: asset.get(key) for key in ("symbol", "display_name", "venue", "currency")}})
        cash = [{"cash_id": public_reference(row["cash_id"]), "amount": row["value"]["amount"],
                 "currency": row["currency"], "cash_kind": row["cash_kind"], "observed_at": row.get("observed_at")}
                for row in portfolio["cash"] if row["account_id"] == account_id]
        state = {"portfolio_id": portfolio_id, "account_id": account_id, "display_name": account["display_name"],
                 "checkpoint_id": checkpoint["checkpoint_id"], "checkpoint_at": checkpoint["snapshot_effective_at"],
                 "observed_at": observed.get("observed_at"), "positions": positions, "cash": cash}
        batch = checkpoint.get("account_batch") or {}
        source = checkpoint.get("source_ref") or ""
        if batch.get("account_id") == account_id and batch["held_rows"] and source.startswith(SOURCE):
            state["correction"] = {
                "source_id": source.removeprefix(SOURCE), "snapshot_effective_at": checkpoint["snapshot_effective_at"],
                "rows": [{("position_id" if kind == "position" else "cash_id"): public_reference(identity)}
                         for kind, identity in (key.split(":", 1) for key in batch["held_rows"])
                         if kind in {"position", "cash"}],
            }
        state["version"] = digest([state, projection["delta"]["transaction_commit_ids"]])
        return state

    def _prune(self, now):
        for key in [key for key, review in self.reviews.items() if review.expires_at <= now]:
            del self.reviews[key]

    def preview_portfolio_update(self, request, token, values):
        target = (request.path_params["portfolio"], request.path_params["account"])
        csrf = request.headers.get("x-csrf-token")
        with self.lock:
            session, _, _ = self._auth(token, target, csrf=csrf, write=True)
            now = self.local_session.store.clock()
            self._prune(now)
            state = self.get_portfolio_state(target)
            update = quantity_updates(values, state, target[1])
            if values["base_version"] != state["version"]:
                raise ThesisError(409, "preview_stale")
            result = build_portfolio_update_preview(
                update, checkpoint_store=self.checkpoints, write_store=self.writes, identity_scope_account_ids={target[1]},
            )
            if self.get_portfolio_state(target)["version"] != state["version"]:
                raise ThesisError(409, "preview_stale")
            view = result.get("review", result)
            reconciliation = view["reconciliation"]
            candidate = result.get("candidate")
            positions = {}
            if candidate:
                positions = {digest(public_asset_identity(canonical_asset_identity(row["asset"]))):
                             public_reference(row["position_id"])
                             for row in candidate["reconciled_portfolio"]["positions"] if row["account_id"] == target[1]}
            differences = []
            for row in view["differences"]:
                identity = row["identity"]
                if identity["account_id"] != target[1] or row["domain"] not in {"position", "cash"}:
                    raise ThesisError(503, "review_scope_invalid")
                if row["domain"] == "position":
                    key = digest({key: value for key, value in identity.items() if key != "account_id"})
                    selector = {"position_id": positions[key]}
                else:
                    selector = {"cash_id": public_reference(identity["cash_id"])}
                differences.append({**selector, "change_type": row["change_type"], "field_changes": [
                    review_value(field) for field in row["field_changes"] if field["field"] in FIELDS
                ]})
            output = {"status": result["status"], "portfolio_id": target[0], "account_id": target[1],
                      "base_version": state["version"], "source_id": values["source_id"],
                      "snapshot_effective_at": view["snapshot_effective_at"], "differences": differences,
                      "unconfirmed": [row for row in reconciliation["unconfirmed"]
                                      if values["batch"] or row["reason"] != "not_observed"],
                      "resolved": reconciliation.get("resolved", [])}
            if result["status"] == "no_changes":
                return JSONResponse(output)
            if len(self.reviews) >= 256:
                raise ThesisError(503, "review_capacity")
            if candidate["base_checkpoint_id"] != state["checkpoint_id"]:
                raise ThesisError(409, "preview_stale")
            review_id = secrets.token_urlsafe(32)
            expires_at = min(int(now + 300), session["expires_at"])
            if expires_at <= self.local_session.store.clock():
                raise ThesisError(410, "review_expired")
            content_hash = digest([output, candidate["candidate_digest"], review_id, expires_at])
            self.reviews[review_id] = PendingReview(
                session["session_key"], target, state["version"], expires_at, content_hash, candidate,
            )
            return JSONResponse({**output, "review_id": review_id, "content_hash": content_hash,
                                 "expires_at": expires_at, "review_path": f"{REVIEW}/{review_id}"}, 201)

    def apply_portfolio_update(self, token, csrf, review_id, content_hash, action):
        with self.lock:
            session, grant, _ = self._auth(token, csrf=csrf, write=True)
            self._prune(self.local_session.store.clock())
            review = self.reviews.get(review_id)
            if review is None or review.session_key != session["session_key"]:
                raise ThesisError(410, "review_expired")
            self._auth(token, review.target, csrf=csrf, write=True)
            if not token_matches(content_hash, review.content_hash):
                raise ThesisError(409, "review_content_changed")
            if action == "cancel":
                if review.receipt is not None:
                    return JSONResponse(review.receipt)
                del self.reviews[review_id]
                return Response(status_code=204)
            if review.receipt is not None:
                return JSONResponse(review.receipt)
            if self.get_portfolio_state(review.target)["version"] != review.base_version:
                raise ThesisError(409, "preview_stale")
            if review.expires_at <= self.local_session.store.clock():
                raise ThesisError(410, "review_expired")

            # The session-bound explicit approval is the trusted interaction. The
            # exact server candidate and approval are verified by the T24 acceptor.
            # No externally supplied T24 confirmation phrase or approval is accepted.
            self._auth(token, review.target, csrf=csrf, write=True)
            candidate = review.candidate
            interaction = digest([grant.subject, session["session_key"], review_id, content_hash])
            approval = new_approval(candidate, approval_ref=f"local-portfolio-approval:{interaction}")
            expected_candidate, expected_approval = digest(candidate), digest(approval)
            verification_ref = "local-portfolio-verification:" + digest([interaction, expected_candidate, expected_approval])

            def verify(candidate_value, approval_value):
                return {"verified": digest(candidate_value) == expected_candidate and digest(approval_value) == expected_approval,
                        "verification_ref": verification_ref}

            result = accept_portfolio_update(candidate, approval, checkpoint_store=self.checkpoints,
                                             write_store=self.writes, approval_verifier=verify)
            checkpoint = self.checkpoints.get(review.target[0], result["checkpoint_id"])
            projection = project_from_checkpoint_through_cursor(
                checkpoint, self.writes, through_commit_id=candidate["journal_cursor"].get("through_commit_id"),
                generated_at=candidate["snapshot_effective_at"],
            )
            if (checkpoint["reconciliation_candidate_ref"] != candidate["candidate_id"]
                    or digest(projection["materialization"]["portfolio"]) != digest(candidate["reconciled_portfolio"])):
                raise ThesisError(503, "portfolio_readback_mismatch")
            review.receipt = {"status": "applied", "review_id": review_id, "content_hash": content_hash,
                              "portfolio_id": review.target[0], "account_id": review.target[1],
                              "checkpoint_id": checkpoint["checkpoint_id"], "accepted_at": result["accepted_at"],
                              "read_back": {"matches": True, "checkpoint_id": checkpoint["checkpoint_id"]}}
            return JSONResponse(review.receipt)

    async def list_accounts(self, request):
        token = self.local_session._token(request)
        _, grant, pairs = await anyio.to_thread.run_sync(self._auth, token)
        return JSONResponse({"accounts": [{"portfolio_id": portfolio_id, "account_id": account_id}
                                          for portfolio_id, account_id in sorted(pairs)],
                             "can_update": "portfolio.update" in grant.permissions})

    async def read_account(self, request):
        token = self.local_session._token(request)
        target = (request.path_params["portfolio"], request.path_params["account"])

        def read():
            self._auth(token, target)
            return self.get_portfolio_state(target)

        return JSONResponse(await anyio.to_thread.run_sync(read))

    async def preview(self, request):
        token = self.local_session._token(request)
        try:
            values = json.loads(await body(request, "application/json"))
            return await anyio.to_thread.run_sync(self.preview_portfolio_update, request, token, values)
        except PortfolioUpdateError as exc:
            raise ThesisError(409 if exc.code in STALE else 400, exc.code) from exc
        except CheckpointError as exc:
            raise ThesisError(503, "portfolio_checkpoint_unavailable") from exc
        except (ValueError, RecursionError, ClientDisconnect) as exc:
            raise ThesisError(400, "invalid_request") from exc

    async def decide(self, request):
        token = self.local_session._token(request)
        review_id = request.path_params["review_id"]
        if not TOKEN.fullmatch(review_id):
            raise ThesisError(410, "review_expired")
        try:
            values = json.loads(await body(request, "application/json"))
            if (not isinstance(values, dict) or set(values) != {"action", "content_hash"}
                    or values["action"] not in ("approve", "cancel") or not isinstance(values["content_hash"], str)
                    or not HASH.fullmatch(values["content_hash"])):
                raise ValueError
        except (ValueError, RecursionError, ClientDisconnect) as exc:
            raise ThesisError(400, "invalid_request") from exc
        try:
            return await anyio.to_thread.run_sync(
                self.apply_portfolio_update, token, request.headers.get("x-csrf-token"),
                review_id, values["content_hash"], values["action"],
            )
        except PortfolioUpdateError as exc:
            raise ThesisError(409 if exc.code in STALE else 503, exc.code) from exc
        except CheckpointError as exc:
            raise ThesisError(503, "portfolio_checkpoint_unavailable") from exc

    def routes(self):
        account = API + "/{portfolio}/{account}"
        return [Route(API, self.list_accounts), Route(account, self.read_account),
                Route(account + "/previews", self.preview, methods=["POST"]),
                Route(REVIEW + "/{review_id}", self.decide, methods=["POST"])]
