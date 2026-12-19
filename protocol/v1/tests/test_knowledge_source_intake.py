from __future__ import annotations

from starlette.testclient import TestClient

from protocol.v1.adapters.common import digest
from protocol.v1.deployment.advisory_write_bridge import PendingStore, apply_knowledge, preview_knowledge
from protocol.v1.runtime.native_knowledge_store import NativeKnowledgeStore
from protocol.v1.runtime.reference_composition import build_reference_gateway
from protocol.v1.security.oauth_resource import JWTTokenVerifier
from protocol.v1.tests.test_mcp_confirmed_writes import _approve, _browser_form, _call, setup  # noqa: F401
from protocol.v1.tests.test_mcp_http import HEADERS, ROOT, _config, _jwks, _jwt, signing_key  # noqa: F401
from protocol.v1.tests.test_native_knowledge_store import _request as knowledge_request, _validate
from protocol.v1.transport.mcp_http import create_http_app


def _preview(client, headers, **material):
    result = _call(client, headers, "preview_knowledge_update", {"update": {"source_material": material}})
    assert not result.get("isError"), result
    return result["structuredContent"]


def _apply(client, headers, preview):
    result = _call(client, headers, "apply_knowledge_update", {
        "preview_id": preview["preview_id"], "confirmation": preview["confirmation"],
    })
    assert not result.get("isError"), result
    return result["structuredContent"]


def _search(client, headers, query):
    return _call(client, headers, "search_knowledge", {"query": query})["structuredContent"]["data"]["results"]


def test_mentor_paste_through_http_approval_and_independent_comparison(setup, signing_key, tmp_path):
    client, headers, writes, _, backends = setup
    original = "가상냉각과 가상열은 계약이 확인되면 비교한다. 계약이 철회되면 재검토한다."
    publication = {"value": "2026-11-21T08:15:00+09:00", "precision": "source_exact"}
    original_body = f"합성연구실 · 모의 멘토 · {publication['value']}\n\n{original}"
    extract = {
        "quote": original, "subject_refs": ["가상냉각", "가상열", "액침냉각"],
        "conditions": ["계약이 확인되면"], "invalidation": ["계약이 철회되면"],
        "effective_at": {"value": "2026-11-21", "precision": "date_only"},
    }
    review = _preview(client, headers, text=original_body, source_kind="mentor_note",
                      speaker="모의 멘토", publisher="합성연구실", published_at=publication, candidates=[extract])
    assert review["status"] == "review_required"
    candidate, = review["candidates"]
    old_id = candidate["claim_id"]
    assert candidate["registration_state"] == "candidate"
    assert candidate["truth_status"] == "attributed_opinion"
    assert candidate["applicability_status"] == "conditional"
    assert candidate["conditions"] == extract["conditions"]
    assert candidate["invalidation"] == extract["invalidation"]
    assert candidate["evidence"][0]["source_locator"].startswith("lines 3-3, chars [")
    assert candidate["evidence"][0]["published_at"] == publication
    assert review["unconfirmed"] == ["external_source_verification"]
    assert review["current_state_fields"] == []
    approval_candidate = backends["fixture-reader"].connector_review(review["preview_id"])["canonical_payload"]
    _validate(approval_candidate, "knowledge-write-request.schema.json")
    assert approval_candidate["evidence"][0]["content_ref_or_value"] == original_body
    assert _search(client, headers, "액침냉각") == []
    attempt = _call(client, headers, "apply_knowledge_update", {
        "preview_id": review["preview_id"], "confirmation": review["confirmation"],
    })
    assert attempt["isError"]
    path, _ = _browser_form(client, review)
    approval_page = client.get(path).text
    assert all(value in approval_page for value in (original, "lines 3-3", "모의 멘토", publication["value"]))
    _approve(client, review)
    result = _apply(client, headers, review)
    assert result["status"] == "applied" and result["read_back"]["matches"]
    journal = NativeKnowledgeStore(tmp_path / "native-write")
    original_cutoff = journal.read_journal()[-1]["committed_at"]["value"]

    duplicate = _preview(client, headers, text=original_body.replace("\n", "\r\n") + "\r\n")
    assert duplicate == {"status": "no_changes", "reason": "source_already_registered",
                         "source_id": review["source_id"], "claim_count": 0}
    assert len(writes.pending) == 1

    # A fresh read-only client has neither the original text nor the approval cookie.
    read_headers = {**HEADERS, "Authorization": "Bearer " + _jwt(signing_key, scope="investkitchen.read")}
    read_gateway = build_reference_gateway(
        runtime_root=ROOT, manifest=ROOT / "protocol/v1/fixtures/full-reference.instance.json",
        personal_data_root=tmp_path / "personal", native_store_root=tmp_path / "native-write",
        read_only_stores=True,
    )
    resource = _config(["knowledge.read"])
    resource = resource.model_copy(update={"grants": resource.grants[:1]})
    read_app = create_http_app(read_gateway, JWTTokenVerifier(resource, _jwks(signing_key)))
    search_args = {"query": "냉", "limit": 1, "filters": {
        "subject_ref": "액침냉각", "as_of": original_cutoff, "from": "2026-11-21", "to": "2026-11-21",
        "applicability_status": "conditional",
    }}
    with TestClient(read_app, base_url="https://mcp.example.test") as reader:
        response = _call(reader, read_headers, "search_knowledge", search_args)["structuredContent"]
        assert response["data"]["matched_count"] == 1 and not response["data"]["truncated"]
        assert response["data"]["generation_id"] == review["generation_id"]
        assert response["provenance"][0]["source_id"] == review["generation_id"]
        hit, = response["data"]["results"]
        assert hit["claim_id"] == old_id and hit["registration_state"] == "canonical"
        assert hit["evidence"] == candidate["evidence"]
        assert hit["effective_at"] == extract["effective_at"]
        assert hit["conditions"] == extract["conditions"]
        missing_subject = {**search_args, "filters": {**search_args["filters"], "subject_ref": "합성 불일치"}}
        assert _call(reader, read_headers, "search_knowledge", missing_subject)["structuredContent"]["data"]["results"] == []
        legacy = reader.post("/mcp", headers={**read_headers, "MCP-Protocol-Version": "2025-11-25"},
                             json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": "search_knowledge", "arguments": search_args}})
        assert legacy.json()["result"]["structuredContent"]["data"] == response["data"]

        correction = "가상냉각과 가상열은 납품이 확인되면 비교한다. 납품이 지연되면 재검토한다."
        corrected = _preview(client, headers, text=f"정정 · 모의 멘토 · 2026-11-22\n{correction}",
                             speaker="모의 멘토", source_kind="mentor_note", published_at={
                                 "value": "2026-11-22", "precision": "date_only",
                             }, candidates=[{
                                 "quote": correction, "subject_refs": extract["subject_refs"],
                                 "conditions": ["납품이 확인되면"], "invalidation": ["납품이 지연되면"],
                                 "supersedes_claim_id": old_id,
                             }])
        assert corrected["superseded_claim_count"] == 1
        assert corrected["candidates"][0]["prior_revision"]["statement"] == original
        assert _search(reader, read_headers, "액침냉각")[0]["claim_id"] == old_id
        _approve(client, corrected)
        assert _apply(client, headers, corrected)["read_back"]["matches"]
        restored = _call(reader, read_headers, "search_knowledge", search_args)["structuredContent"]
        assert restored["data"] == response["data"] and restored["provenance"] == response["provenance"]
        after_args = {**search_args, "filters": {
            "as_of": journal.read_journal()[-1]["committed_at"]["value"], "subject_ref": "액침냉각",
        }}
        after = _call(reader, read_headers, "search_knowledge", after_args)["structuredContent"]["data"]
        assert after["results"][0]["supersedes_claim_id"] == old_id
        assert after["generation_id"] == corrected["generation_id"]
        latest, = _search(reader, read_headers, "액침냉각")
        assert latest["statement"] == correction
        assert latest["conditions"] == ["납품이 확인되면"]
        assert latest["supersedes_claim_id"] == old_id
        prior = latest["prior_revision"]
        assert prior["registration_state"] == "superseded"
        assert prior["evidence"] == candidate["evidence"]
        assert prior["statement"] == original
        assert _search(reader, read_headers, old_id)[0]["statement"] == original
        assert _preview(client, headers, text=original_body, candidates=[extract])["status"] == "no_changes"

        conflict = _preview(client, headers, text="새 내용", source_kind="mentor_note", speaker="모의 멘토",
                            candidates=[{"quote": "새 내용", "supersedes_claim_id": old_id}])
        assert conflict["status"] == "needs_review" and "approval_url" not in conflict
        current = _call(reader, read_headers, "get_current_knowledge", {})["structuredContent"]["data"]
        assert current["generation"]["generation_id"] == corrected["generation_id"]

    no_knowledge = _config(["system.capabilities.read"])
    no_knowledge = no_knowledge.model_copy(update={"grants": no_knowledge.grants[:1]})
    denied_app = create_http_app(read_gateway, JWTTokenVerifier(no_knowledge, _jwks(signing_key)))
    with TestClient(denied_app, base_url="https://mcp.example.test") as reader:
        denied = _call(reader, read_headers, "search_knowledge", search_args)
        assert denied["isError"] and "structuredContent" not in denied


def test_absent_source_or_ungrounded_extraction_never_stages_a_write(setup):
    client, headers, writes, _, _ = setup
    source_url = "https://example.test/unavailable"
    for material in ({"source_url": source_url}, {"text": source_url},
                     {"text": f"[합성 기사]({source_url})"}, {"text": " \n "}):
        unavailable = _preview(client, headers, **material)
        assert unavailable["status"] == "source_unavailable"
        assert unavailable["claim_count"] == 0 and "approval_url" not in unavailable
    result = _preview(client, headers, text="가상업종 언급", candidates=[{"quote": "확인되지 않은 실적"}])
    assert result["status"] == "needs_review"
    assert result["issues"][0]["reason"] == "quote_must_match_one_distinct_source_span"
    result = _preview(client, headers, text="가상업종 언급", candidates=[{
        "quote": "가상업종 언급", "conditions": ["확인되지 않은 조건"],
    }])
    assert result["issues"][0]["reason"] == "conditions_must_quote_the_candidate_excerpt"
    assert not writes.pending
    lookup = _call(client, headers, "search_knowledge", {
        "query": "가상업종", "filters": {"subject_ref": "가상업종", "as_of": "2099-01-01"},
    })["structuredContent"]
    assert lookup["data"]["results"] == [] and not lookup["data"]["truncated"]


def test_raw_only_http_paste_uses_existing_stale_preview_guard(setup):
    client, headers, writes, _, _ = setup
    article = "가상업종에서 시제품 발표가 있었다는 합성 기사다. 발표 시각과 공시는 미확인이다."
    first = _preview(client, headers, text=article)
    second = _preview(client, headers, text=article)
    assert first["candidates"][0]["statement"] == article
    assert first["candidates"][0]["truth_status"] == "unknown"
    assert first["candidates"][0]["evidence"][0]["published_at"] is None
    assert first["candidates"][0]["claim_id"] == second["candidates"][0]["claim_id"]
    _approve(client, first)
    _approve(client, second)
    assert _apply(client, headers, first)["status"] == "applied"
    stale = _call(client, headers, "apply_knowledge_update", {
        "preview_id": second["preview_id"], "confirmation": second["confirmation"],
    })
    assert stale["isError"]
    assert len(_search(client, headers, "가상업종")) == 1
    assert len(writes.pending) == 2
    attributed = _preview(client, headers, text=article, source_kind="article", publisher="합성기사편집부")
    assert attributed["status"] == "review_required" and attributed["source_id"] != first["source_id"]
    _approve(client, attributed)
    assert _apply(client, headers, attributed)["read_back"]["matches"]
    assert len(_search(client, headers, "가상업종")) == 2
    assert _preview(client, headers, text=article)["reason"] == "source_identity_ambiguous"


def test_identical_body_has_independent_speakers_and_publishers(setup):
    client, headers, _, _, _ = setup
    quote = "가상전력기기는 납품이 확인되면 비교한다."
    body = f"합성 메모\n\n{quote}\n다른 문장."
    extract = {"quote": quote, "conditions": ["납품이 확인되면"]}
    identities = [
        ("합성발언자A", "합성발행처X", "https://example.test/source/x"),
        ("합성발언자B", "합성발행처X", "https://example.test/source/x"),
        ("합성발언자A", "합성발행처Y", "https://example.test/source/y"),
    ]
    by_source = {}
    for speaker, publisher, url in identities:
        material = dict(text=body, source_kind="mentor_note", speaker=speaker, publisher=publisher,
                        source_url=url, candidates=[extract],
                        published_at={"value": "2026-11-21T08:15:00+09:00", "precision": "source_exact"})
        preview = _preview(client, headers, **material)
        assert preview["status"] == "review_required"
        candidate, = preview["candidates"]
        assert preview["source_id"] not in by_source
        assert _search(client, headers, candidate["claim_id"]) == []
        _approve(client, preview)
        assert _apply(client, headers, preview)["read_back"]["matches"]
        by_source[preview["source_id"]] = candidate["claim_id"]
        material["published_at"] = {"value": "2026-11-20T23:15:00Z", "precision": "source_exact"}
        duplicate = _preview(client, headers, **material)
        assert duplicate["status"] == "no_changes" and duplicate["claim_count"] == 0
        assert duplicate["source_id"] == preview["source_id"] and "approval_url" not in duplicate

    hits = _search(client, headers, "가상전력기기")
    assert len(hits) == 3
    assert len({row["claim_id"] for row in hits}) == 3
    assert len({row["evidence_refs"][0] for row in hits}) == 3
    for row in hits:
        evidence, = row["evidence"]
        source = evidence["source"]
        assert row["claim_id"] == by_source[source["document_id"]]
        assert evidence["excerpt"] == quote
        assert evidence["source_locator"] == f"lines 3-3, chars [{body.index(quote)},{body.index(quote) + len(quote)})"
        assert (row["speaker"], source["provider_or_publisher"], source["url_or_external_id"]) in identities
        assert _search(client, headers, source["document_id"])[0]["claim_id"] == row["claim_id"]
    assert len(_search(client, headers, "합성발언자B")) == 1
    assert len(_search(client, headers, "합성발행처Y")) == 1
    for partial in ({}, {"speaker": "합성발언자A"}, {"publisher": "합성발행처X", "candidates": [extract]}):
        ambiguous = _preview(client, headers, text=body, **partial)
        assert ambiguous == {"status": "needs_review", "reason": "source_identity_ambiguous", "claim_count": 0}


def test_previous_source_id_can_add_an_excerpt_without_rewriting_provenance(setup, tmp_path):
    client, headers, _, _, _ = setup
    first = "가상수소는 실증이 끝나면 살핀다."
    second = "가상수소는 납품이 확인되면 비교한다."
    body = f"\n{first}\n{second}\n"
    body_hash = digest(body.strip())
    source_id = f"source:pasted:{body_hash}"
    start = body.index(first)
    end = start + len(first)
    first_span = digest([source_id, start, end])
    previous_generation = f"knowledge-generation:pasted:{body_hash}"
    request = knowledge_request(generation_id=previous_generation)
    source = {"source_type": "mentor_note", "provider_or_publisher": "합성연구소", "speaker": "합성멘토",
              "document_id": source_id}
    source_fields = {"source": source, "authority_class": "user_supplied", "verification": "partial",
                     "freshness": "unknown", "recorded_at": request["generated_at"], "subject_refs": []}
    excerpt_id = f"evidence:excerpt:{first_span}"
    request["current_state"] = {}
    request["evidence"] = [
        {**source_fields, "evidence_id": f"evidence:pasted:{body_hash}", "evidence_kind": "pasted_source_body",
         "content_ref_or_value": body, "lifecycle_scope": "context_only"},
        {**source_fields, "evidence_id": excerpt_id, "evidence_kind": "pasted_source_excerpt",
         "content_ref_or_value": first, "lifecycle_scope": "canonical", "source_locator": f"lines 2-2, chars [{start},{end})"},
    ]
    claim = request["claims"][0]
    claim.update(claim_id=f"claim:pasted:{first_span}", statement=first, subject_refs=[], speaker="합성멘토",
                 conditions=["실증이 끝나면"], invalidation=[], evidence_refs=[excerpt_id])
    previous = _call(client, headers, "preview_knowledge_update", {"update": request})["structuredContent"]
    _approve(client, previous)
    assert _apply(client, headers, previous)["read_back"]["matches"]

    replay_body = body.strip().replace("\n", "\r\n")
    assert _preview(client, headers, text=replay_body)["source_id"] == source_id
    old_hit, = _search(client, headers, "가상수소")
    additional = [{"quote": first}, {"quote": second, "conditions": ["납품이 확인되면"]}]
    review = _preview(client, headers, text=replay_body, publisher="합성연구소", candidates=additional)
    assert review["status"] == "review_required" and review["claim_count"] == 1
    assert review["generation_id"] != previous_generation and review["source_id"] == source_id
    candidate, = review["candidates"]
    evidence, = candidate["evidence"]
    assert candidate["speaker"] == "합성멘토" and evidence["source"] == source
    assert evidence["source_locator"] == f"lines 3-3, chars [{body.index(second)},{body.index(second) + len(second)})"
    assert len(_search(client, headers, "가상수소")) == 1
    _approve(client, review)
    assert _apply(client, headers, review)["read_back"]["matches"]
    hits = _search(client, headers, "가상수소")
    assert len(hits) == 2
    assert next(row for row in hits if row["claim_id"] == claim["claim_id"]) == old_hit
    assert _preview(client, headers, text=replay_body, candidates=additional)["status"] == "no_changes"
    journal = NativeKnowledgeStore(tmp_path / "native-write").read_journal()
    assert len(journal) == 2
    assert len(journal[1]["request"]["evidence"]) == 1


def test_plain_article_without_client_extraction_can_be_reviewed(tmp_path):
    native_root = tmp_path / "native"
    approval_root = tmp_path / "approvals"
    pending = PendingStore(tmp_path / "pending")
    article = "합성 기사 본문\n가상열은 시제품을 공개했다고 밝혔다. 공시 여부와 발표 시각은 확인되지 않았다."
    review = preview_knowledge({"source_material": {"text": article, "source_kind": "article"}},
                               native_root=native_root, pending_store=pending)
    assert review["status"] == "review_required"
    candidate, = review["candidates"]
    assert candidate["evidence"][0]["excerpt"] == article
    assert candidate["truth_status"] == "unknown"
    assert candidate["applicability_status"] == "unresolved"
    assert candidate["evidence"][0]["published_at"] is None
    assert set(review["unconfirmed"]) == {"speaker", "published_at", "publisher", "external_source_verification"}
    applied = apply_knowledge(review["pending_id"], review["confirmation"], native_root=native_root,
                              approval_root=approval_root, pending_store=pending)
    assert applied["status"] == "applied" and applied["read_back"]["matches"]
    committed, = NativeKnowledgeStore(native_root).read_journal()
    assert committed["request"]["evidence"][0]["content_ref_or_value"] == article
