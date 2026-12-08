from contextlib import nullcontext
from copy import deepcopy
from types import SimpleNamespace
import json

import pytest

import cases
import experiments


@pytest.mark.parametrize("section, field, invalid_value, error", [
    ("summary", "evidence_ids", ["E999"], "引用的證據 ID"),
    ("metrics", "value", "999999999", "指標值與引用證據不符"),
])
def test_report_validator_rejects_tampered_output(section, field, invalid_value, error):
    payload = cases.load_json(cases.DATA / "report_script_input.json")
    original = deepcopy(payload["report"])
    experiments.validate_report(payload, original)
    invalid = deepcopy(original)
    target = invalid[section][0] if section == "metrics" else invalid[section]
    target[field] = invalid_value
    with pytest.raises(ValueError, match=error):
        experiments.validate_report(payload, invalid)
    assert payload["report"] == original


def test_review_checks_every_quote_and_required_issue():
    text = "這台筆電保證人人都成功。"
    good = {"issues": [{"quote": "保證人人都成功", "explanation": "絕對保證", "suggestion": "移除保證"}]}
    experiments.validate_review(good, text, ("保證人人都成功",))
    for replacement in ("不在輸入", ""):
        bad = deepcopy(good)
        bad["issues"][0]["quote"] = replacement
        with pytest.raises(ValueError):
            experiments.validate_review(bad, text)
    with pytest.raises(ValueError, match="已知"):
        experiments.validate_review({"issues": []}, text, ("保證",))
    assert experiments.validate_review({"issues": []}, "中性文案") == []


def test_video_package_rejects_unapproved_copy_and_duplicate_claim():
    policy = cases.load_json(cases.DATA / "video_policy.json")
    package = {
        "marketing_text": dict(policy["approved_claims"]),
        "scenes": [
            {"asset": policy["approved_assets"][claim], "duration": 2,
             "description": policy["approved_descriptions"][claim],
             "caption": policy["approved_claims"][claim], "claim_ids": [claim]}
            for claim in policy["allowed_claim_ids"]
        ],
    }
    experiments.validate_video(package, policy)
    bad = deepcopy(package)
    bad["marketing_text"]["C1"] = "Unapproved claim"
    with pytest.raises(ValueError, match="批准文字"):
        experiments.validate_video(bad, policy)
    bad = deepcopy(package)
    bad["scenes"][1] = deepcopy(bad["scenes"][0])
    with pytest.raises(ValueError, match="恰好"):
        experiments.validate_video(bad, policy)


@pytest.mark.parametrize("approved, found", [(True, True), (True, False), (False, False)])
def test_mcp_decision_uses_original_conversation_once(approved, found, monkeypatch):
    sku = "DEMO-LAPTOP-001" if found or not approved else "NOT-IN-CATALOG"
    expected = experiments.lookup_product_spec(sku, experiments.load_catalog(cases.DATA / "mcp_catalog.json"))
    request = SimpleNamespace(id="approval-1", name="catalog___lookup_product_spec", arguments=json.dumps({"sku": sku}))
    payload = {"found": found, "sku": sku,
               "specs": expected["product"]["specs"] if found else None, "source": expected["source"]}
    response = SimpleNamespace(id="response-2", output=[
        SimpleNamespace(type="mcp_call", name=request.name, status="completed"),
    ] if approved else [])
    turn = SimpleNamespace(response=response, pending_approval=False, text=json.dumps(payload))
    calls = []

    def continue_turn(client, conversation, request_id, *, approve):
        calls.append((conversation, request_id, approve))
        return turn

    monkeypatch.setattr(experiments, "connect", lambda **kwargs: nullcontext(SimpleNamespace(openai=object())))
    monkeypatch.setattr(experiments, "continue_mcp_approval", continue_turn)
    monkeypatch.setattr(experiments, "show_record", lambda record: None)
    run = experiments.MCPExperiment(sku, "agent", "original-conversation", request)
    assert run.decide(approved) == payload
    assert calls == [("original-conversation", "approval-1", approved)]
    with pytest.raises(RuntimeError, match="重送"):
        run.decide(approved)
    assert len(calls) == 1


def test_mcp_network_failure_remains_uncertain_and_cannot_retry(monkeypatch):
    monkeypatch.setattr(experiments, "connect", lambda **kwargs: nullcontext(SimpleNamespace(openai=object())))
    def fail(*args, **kwargs):
        raise TimeoutError("service timeout")
    monkeypatch.setattr(experiments, "continue_mcp_approval", fail)
    run = experiments.MCPExperiment("SKU", "agent", "conversation", SimpleNamespace(id="approval"))
    with pytest.raises(TimeoutError):
        run.decide(True)
    assert run.state == "submission_uncertain"
    with pytest.raises(RuntimeError):
        run.decide(True)


def test_mcp_rejects_approval_inference_before_connect(monkeypatch):
    monkeypatch.setattr(experiments, "connect", lambda **kwargs: pytest.fail("must not connect"))
    run = experiments.MCPExperiment("SKU", "agent", "conversation", SimpleNamespace(id="approval"))
    with pytest.raises(TypeError):
        run.decide("yes")
    assert run.state == "pending"


def test_start_mcp_rejects_wrong_request_without_leaking_client(monkeypatch):
    closed = []
    client = SimpleNamespace(project=object(), close=lambda: closed.append(True))
    turn = SimpleNamespace(
        approval_requests=[SimpleNamespace(name="wrong_tool", arguments='{"sku":"OTHER"}')],
    )
    monkeypatch.setattr(experiments, "live_start", lambda *args: (client, "conversation", turn))
    monkeypatch.setattr(experiments, "agent_name_for", lambda case: "agent")
    monkeypatch.setattr(experiments, "mcp_request_matches", lambda *args: False)
    with pytest.raises(ValueError, match="未批准"):
        experiments.start_mcp("DEMO-LAPTOP-001")
    assert closed == [True]
