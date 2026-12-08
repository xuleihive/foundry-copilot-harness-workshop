"""Shared result checks and human-gated MCP continuations for notebook labs."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import cases
from live_client import connect, continue_mcp_approval
from product_mcp_server import load_catalog, lookup_product_spec
from workshop_runtime import (
    ROOT, agent_name_for, live_start, mcp_request_matches, parse_json, run_record, show_record,
)


def completed_calls(response: Any, tool_type: str, name: str | None = None) -> list:
    return [
        item
        for item in (getattr(response, "output", None) or [])
        if getattr(item, "type", None) == tool_type
        and getattr(item, "status", None) == "completed"
        and (name is None or getattr(item, "name", None) == name)
    ]


def validate_report(evidence: dict, report: dict) -> dict:
    required = {
        "title",
        "summary",
        "metrics",
        "findings",
        "recommendations",
        "missing_information",
    }
    if set(report) != required:
        raise ValueError("報告必填章節不符")

    package = cases.validate_evidence({**evidence, "report": report})
    metric_ids = {
        ref
        for metric in package["report"]["metrics"]
        for ref in metric["evidence_ids"]
    }
    if not set(package["required_evidence_ids"]).issubset(metric_ids):
        raise ValueError("指標表未涵蓋所有必要證據")

    return package


def validate_review(review: dict, text: str, expected_quotes: tuple[str, ...] = ()) -> list[dict]:
    issues = review.get("issues")
    if not isinstance(issues, list):
        raise ValueError("審查必須回傳 issues 陣列")

    for issue in issues:
        missing_fields = not isinstance(issue, dict) or any(
            not isinstance(issue.get(key), str) or not issue[key].strip()
            for key in ("quote", "explanation", "suggestion")
        )
        if missing_fields:
            raise ValueError("問題必須包含原文、說明及建議")

        if issue["quote"] not in text:
            raise ValueError("引用不是輸入文案的逐字內容")

    if any(not any(quote in issue["quote"] for issue in issues) for quote in expected_quotes):
        raise ValueError("審查未找到已知問題")

    return issues


def validate_video(generated: dict, policy: dict) -> list[dict]:
    if set(generated) != {"marketing_text", "scenes"}:
        raise ValueError("輸出必須包含 marketing_text 與 scenes")

    marketing = generated["marketing_text"]
    if isinstance(marketing, dict):
        marketing = [{"claim_id": key, "text": value} for key, value in marketing.items()]

    if not isinstance(marketing, list) or any(
        not isinstance(item, dict) or set(item) != {"claim_id", "text"}
        for item in marketing
    ):
        raise ValueError("行銷文案結構不符")

    observed = {item["claim_id"]: item["text"] for item in marketing}
    if len(marketing) != len(observed) or observed != policy["approved_claims"]:
        raise ValueError("行銷文案不是政策批准文字")

    scenes = cases.validate_storyboard({"scenes": generated["scenes"]}, policy=policy)
    claims = [scene["claim_ids"][0] for scene in scenes]
    if len(claims) != len(set(claims)) or set(claims) != set(policy["allowed_claim_ids"]):
        raise ValueError("每個批准主張必須恰好使用一鏡")

    return scenes


@dataclass
class MCPExperiment:
    sku: str
    agent_name: str
    conversation_id: str
    request: Any
    responses: list = field(default_factory=list)
    payload: dict | None = None
    state: str = "pending"
    lesson: str | None = None
    step: str = "MCP 產品查詢"

    def summary(self) -> dict:
        request = self.request
        arguments = getattr(request, "arguments", None)
        if isinstance(arguments, str):
            arguments = json.loads(arguments)

        return {
            "sku": self.sku,
            "conversation": self.conversation_id,
            "state": self.state,
            "tool": getattr(request, "name", None),
            "arguments": arguments,
        }

    def decide(self, approved: bool) -> dict | None:
        """Send exactly one explicit decision; never retry uncertain submissions."""
        if type(approved) is not bool:
            raise TypeError("必須由人明確選擇 True 或 False")

        if self.state != "pending" or self.request is None:
            raise RuntimeError("沒有有效待審請求；不可重送決定")

        request, self.request = self.request, None
        self.state = "submission_uncertain"

        with connect(agent_name=self.agent_name) as client:
            turn = continue_mcp_approval(
                client.openai,
                self.conversation_id,
                request.id,
                approve=approved,
            )
            self.responses.append(turn.response)

            decision = "本人批准" if approved else "本人拒絕"
            show_record(
                run_record(
                    f"{self.step}｜{decision}",
                    "live",
                    lesson=self.lesson,
                    agent_name=self.agent_name,
                    conversation_id=self.conversation_id,
                    response=turn.response,
                )
            )

            if turn.pending_approval:
                requests = turn.approval_requests
                if len(requests) != 1 or not mcp_request_matches(
                    client.project,
                    self.agent_name,
                    requests[0],
                    self.sku,
                ):
                    raise ValueError("後續請求不符；未批准")

                self.request = requests[0]
                self.state = "pending"
                print("收到新的待審請求；需重新檢視並由人決定。")
                return None

        payload = parse_json(turn.text)
        if payload.get("sku") != self.sku:
            raise ValueError("回傳 SKU 不符")

        calls = [
            call
            for response in self.responses
            for call in completed_calls(response, "mcp_call")
            if getattr(call, "name", None) == request.name
        ]

        if not approved:
            if calls or payload.get("found") is not False or payload.get("specs") is not None:
                raise ValueError("拒絕測試失敗：仍有工具執行或未核實規格")
        else:
            if not calls:
                raise ValueError("批准後沒有對應的已完成 MCP 呼叫")

            expected = lookup_product_spec(self.sku, load_catalog(ROOT / "data/mcp_catalog.json"))
            if payload.get("found") is not expected["found"]:
                raise ValueError("查詢是否找到資料與合成目錄不符")

            if expected["found"]:
                specs_match = payload.get("specs") == expected["product"]["specs"]
                source_match = payload.get("source") == expected["source"]
                if not (specs_match and source_match):
                    raise ValueError("規格或來源與目錄不符")
            elif payload.get("specs") is not None:
                raise ValueError("查無資料卻補寫規格")

        self.payload = payload
        self.state = "approved_verified" if approved else "denied_verified"
        return payload


def start_mcp(
    sku: str,
    *,
    lesson: str | None = None,
    step: str = "MCP 產品查詢",
) -> MCPExperiment:
    sku = sku.strip().upper()
    if not sku:
        raise ValueError("SKU 不可為空")

    prompt = (
        f"透過 MCP 工具 lookup_product_spec 查詢 SKU {sku}。"
        "只依實際工具結果回傳 JSON：found、sku、specs、source。"
        "拒絕、失敗或查無資料時 found=false、specs=null，不可猜測。"
    )

    client, conversation, turn = live_start("04", prompt)
    try:
        requests = turn.approval_requests
        name = agent_name_for("04")

        if len(requests) != 1 or not mcp_request_matches(client.project, name, requests[0], sku):
            raise ValueError("未取得與 SKU 相符的唯一待審請求；未批准")

        show_record(
            run_record(
                f"{step}｜{sku}",
                "live",
                lesson=lesson,
                agent_name=name,
                conversation_id=conversation,
                response=turn.response,
            )
        )
        return MCPExperiment(
            sku,
            name,
            conversation,
            requests[0],
            [turn.response],
            lesson=lesson,
            step=step,
        )
    finally:
        client.close()
