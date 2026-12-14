"""First observed balances and T24 updates for scope pairs granted by the local profile."""
from datetime import datetime, timezone
import re

from protocol.v1.adapters.common import PROTOCOL_VERSION, digest, timepoint
from protocol.v1.runtime.portfolio_checkpoint import (
    CheckpointError, build_checkpoint, persist_checkpoint, project_from_checkpoint_through_cursor,
)
from protocol.v1.runtime.portfolio_update_service import (
    PortfolioUpdateError, accept_portfolio_update, build_portfolio_update_preview, new_approval,
)
from protocol.v1.runtime.research_thesis_store import ThesisError
from protocol.v1.transport.local_portfolio_http import LocalPortfolioHTTP, observation_time, quantity_updates

DEFAULT_PORTFOLIO = "manual-local"
DEFAULT_ACCOUNT = "first-account"
SYMBOL = re.compile(r"[0-9A-Z][0-9A-Z.-]{0,15}")
CURRENCIES = {"KRX": "KRW", "NYSE": "USD", "NASDAQ": "USD"}


def _text(value):
    if (not isinstance(value, str) or not 1 <= len(value.strip()) <= 100 or
            any(ord(char) < 32 for char in value)):
        raise ValueError("Invalid display name")
    return value.strip()


def _amount(value, *, nonnegative):
    lower = 0 if nonnegative else -(2**53 - 1)
    if type(value) not in (int, float) or not lower <= value <= 2**53 - 1:
        raise ValueError("Invalid observation value")
    return value


def _initial_rows(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 200:
        raise ValueError("Invalid rows")
    output = []
    seen = set()
    for item in rows:
        if not isinstance(item, dict) or type(item.get("selected")) is not bool:
            raise ValueError("Invalid row selection")
        if set(item) == {"selected", "symbol", "venue", "name", "quantity"}:
            symbol, venue = item["symbol"], item["venue"]
            if not isinstance(symbol, str) or not SYMBOL.fullmatch(symbol) or venue not in CURRENCIES:
                raise ValueError("Invalid instrument")
            key = f"position:{venue}:{symbol}"
            value = _amount(item["quantity"], nonnegative=True)
            row = {**item, "name": _text(item["name"]), "quantity": value, "row_id": key}
        elif set(item) == {"selected", "currency", "amount"} and item["currency"] in ("KRW", "USD"):
            key = "cash:" + item["currency"]
            row = {**item, "amount": _amount(item["amount"], nonnegative=False), "row_id": key}
        else:
            raise ValueError("Invalid observation row")
        if key in seen:
            raise ValueError("Duplicate observation row")
        seen.add(key)
        output.append(row)
    if not any(row["selected"] for row in output):
        raise ValueError("Select at least one row")
    return output


def _initial_portfolio(target, name, observed_at, rows, source):
    portfolio, account = target
    positions, cash = [], []
    for row in rows:
        if not row["selected"]:
            continue
        common = {"portfolio_id": portfolio, "account_id": account, "observed_at": observed_at,
                  "authority": "portfolio_fact", "source_evidence": [source]}
        if "symbol" in row:
            quantity = row["quantity"]
            positions.append({**common, "position_id": row["row_id"], "quantity": quantity,
                              "quantity_status": "confirmed", "quantity_basis": "direct_observation",
                              "state": "open" if quantity else "closed",
                              "asset": {"asset_type": "stock", "symbol": row["symbol"], "venue": row["venue"],
                                        "currency": CURRENCIES[row["venue"]], "display_name": row["name"],
                                        "provider_refs": {}}})
        else:
            currency = row["currency"]
            cash.append({**common, "cash_id": row["row_id"], "currency": currency,
                         "cash_kind": "nominal_balance", "provider_label": None,
                         "value": {"amount": row["amount"], "currency": currency, "value_basis": "observed"}})
    return {"protocol_version": PROTOCOL_VERSION, "portfolio_id": portfolio, "display_name": name,
            "generated_at": observed_at, "positions": positions, "cash": cash, "transactions": [], "policies": [],
            "accounts": [{"account_id": account, "portfolio_id": portfolio, "display_name": name,
                          "provider_id": None, "account_type": "general", "base_currency": "KRW", "role": "core",
                          "status": "active", "constraints": []}],
            "completeness": {"holdings": "unknown", "cash": "unknown", "valuation": "unknown", "fx": "unknown",
                             "transactions": "unknown", "accounts": [{"account_id": account, "holdings": "unknown",
                                                                       "cash": "unknown", "observed_at": observed_at}]},
            "migration_gaps": []}


class WebManualPortfolio:
    def __init__(self, checkpoints, writes, *, clock):
        self.checkpoints = checkpoints
        self.writes = writes
        self.clock = clock
        self.reader = LocalPortfolioHTTP(None, checkpoints, writes)

    @staticmethod
    def authorize(grant, target):
        if "portfolio.read" not in grant.permissions:
            raise ThesisError(403, "portfolio_permission_denied")
        for pair in grant.portfolio_account_scope:
            if target == f"{pair.portfolio_id}/{pair.account_id}":
                return pair.portfolio_id, pair.account_id
        raise ThesisError(404, "account_outside_scope")

    @classmethod
    def authorize_write(cls, grant, target):
        pair = cls.authorize(grant, target)
        if "portfolio.update" not in grant.permissions:
            raise ThesisError(403, "portfolio_permission_denied")
        return pair

    def _state(self, pair):
        try:
            self.checkpoints.latest(pair[0])
        except CheckpointError as exc:
            if exc.code != "checkpoint_not_found":
                raise ThesisError(503, "portfolio_checkpoint_unavailable") from exc
            return None
        return self.reader.get_portfolio_state(pair)

    def list(self, grant):
        if "portfolio.read" not in grant.permissions:
            raise ThesisError(403, "portfolio_permission_denied")
        accounts = []
        for pair in grant.portfolio_account_scope:
            state = self._state((pair.portfolio_id, pair.account_id))
            accounts.append({"portfolio_id": pair.portfolio_id, "account_id": pair.account_id,
                             "registered": state is not None, "display_name": state["display_name"] if state else None})
        return {"accounts": accounts, "can_update": "portfolio.update" in grant.permissions}

    def detail(self, grant, target):
        pair = self.authorize(grant, target)
        state = self._state(pair)
        if state is None:
            raise ThesisError(404, "account_unregistered")
        return state

    def preview(self, connection, grant, target, values):
        pair = self.authorize_write(grant, target)
        state = self._state(pair)
        if not isinstance(values, dict):
            raise ValueError("Invalid observation")
        if values.get("mode") == "initial":
            if state is not None:
                raise ThesisError(409, "account_already_registered")
            if set(values) != {"mode", "display_name", "observed_at", "rows"}:
                raise ValueError("Invalid initial observation fields")
            name, at, rows = _text(values["display_name"]), observation_time(values["observed_at"]), _initial_rows(values["rows"])
            candidate = {"mode": "initial", "display_name": name, "observed_at": at, "rows": rows}
            return candidate, candidate
        if values.get("mode") != "update" or set(values) != {"mode", "base_version", "observed_at", "rows"}:
            raise ValueError("Invalid update fields")
        if state is None or values["base_version"] != state["version"]:
            raise ThesisError(409, "preview_stale")
        rows = values["rows"]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 200:
            raise ValueError("Invalid rows")
        entered, display = [], []
        known = {row["position_id"]: (row["display_name"], row["quantity"], "quantity") for row in state["positions"]}
        known.update({row["cash_id"]: (row["currency"], row["amount"], "amount") for row in state["cash"]})
        seen = set()
        for item in rows:
            if not isinstance(item, dict) or set(item) != {"row_id", "value", "selected"} or type(item["selected"]) is not bool:
                raise ValueError("Invalid update row")
            row_id = item["row_id"]
            if not isinstance(row_id, str) or row_id not in known or row_id in seen:
                raise ThesisError(404, "row_outside_account")
            seen.add(row_id)
            label, before, field = known[row_id]
            value = _amount(item["value"], nonnegative=field == "quantity")
            display.append({**item, "label": label, "before": before})
            if item["selected"]:
                key = "position_id" if field == "quantity" else "cash_id"
                entered.append({key: row_id, field: value})
        at = observation_time(values["observed_at"])
        update = quantity_updates({"base_version": state["version"], "source_id": digest([target, at, entered]),
                                   "snapshot_effective_at": at, "rows": entered, "batch": len(rows) > 1}, state, pair[1])
        response = build_portfolio_update_preview(update, checkpoint_store=self.checkpoints, write_store=self.writes,
                                                  identity_scope_account_ids={pair[1]})
        if not response.get("candidate"):
            raise ThesisError(409, "no_portfolio_changes")
        return {"mode": "update", "base_version": state["version"], "candidate": response["candidate"]}, {
            "mode": "update", "display_name": state["display_name"], "observed_at": at, "rows": display}

    @staticmethod
    def _verification(request_id):
        return "local-web-portfolio-approval:" + digest(request_id)

    @staticmethod
    def _receipt(pair, checkpoint):
        return {"portfolio_id": pair[0], "account_id": pair[1], "checkpoint_id": checkpoint["checkpoint_id"]}

    def recover(self, connection, grant, target, request_id):
        pair = self.authorize(grant, target)
        ref = self._verification(request_id)
        for checkpoint in self.checkpoints.read_all():
            if checkpoint["portfolio_id"] == pair[0] and checkpoint["acceptance_verification_ref"] == ref:
                return self._receipt(pair, checkpoint)
        return None

    def apply(self, connection, grant, target, candidate, approval):
        pair = self.authorize_write(grant, target)
        ref = self._verification(approval["request_id"])
        state = self._state(pair)
        if candidate["mode"] == "initial":
            if state is not None:
                raise ThesisError(409, "account_already_registered")
            observed_at = candidate["observed_at"]
            portfolio = _initial_portfolio(pair, candidate["display_name"], observed_at, candidate["rows"], ref)
            checkpoint = build_checkpoint(portfolio, self.writes, snapshot_effective_at=observed_at,
                                          through_commit_id=None, source_kind="manual_snapshot", source_ref=ref,
                                          acceptance_verification_ref=ref,
                                          created_at=timepoint(datetime.fromtimestamp(self.clock(), timezone.utc).isoformat()))
            project_from_checkpoint_through_cursor(checkpoint, self.writes, through_commit_id=None, generated_at=observed_at)
            persist_checkpoint(self.checkpoints, self.writes, checkpoint, require_new=True)
        else:
            if state is None or state["version"] != candidate["base_version"]:
                raise ThesisError(409, "preview_stale")
            change = candidate["candidate"]
            receipt = new_approval(change, approval_ref=ref)
            expected = digest([change, receipt])

            def verify(change_value, receipt_value):
                return {"verified": digest([change_value, receipt_value]) == expected, "verification_ref": ref}

            result = accept_portfolio_update(change, receipt, checkpoint_store=self.checkpoints,
                                             write_store=self.writes, approval_verifier=verify)
            checkpoint = self.checkpoints.get(pair[0], result["checkpoint_id"])
        return self._receipt(pair, checkpoint)


def portfolio_error(exc):
    code = exc.code
    if code in {"preview_stale", "checkpoint_identity_conflict", "checkpoint_effective_at_not_increasing"}:
        return ThesisError(409, code)
    if isinstance(exc, PortfolioUpdateError) and code.startswith(("portfolio_update_", "reconciliation_")):
        return ThesisError(422, "invalid_portfolio_observation")
    return ThesisError(503, "portfolio_checkpoint_unavailable")
