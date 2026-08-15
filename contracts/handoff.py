"""交接契约引擎：跨 Agent 交接的准出/准入 + 证据链追加式写入。

对应全流程方案 S-FL-1 `fullflow-handoff` 的最小可运行切片。
设计要点：
- 每个交接产物（结论包/修复提案/门禁报告）都做 Schema 校验（准入），缺项即 BLOCK；
- 每次交接事件追加写入 append-only JSONL 证据链，含 SHA-256 链式哈希；
- 主数据 defect_id / trace_id 由 src/agentteams_poc.registry 签发（单写多读）；
- 证据链实现统一收敛到 src/agentteams_poc.evidence.EvidenceChain（单一权威实现）。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

try:
    from jsonschema import validate, ValidationError
    HAVE_JSONSCHEMA = True
except Exception:  # pragma: no cover
    HAVE_JSONSCHEMA = False

# 证据链单一权威实现：本模块不再重复实现，直接复用 src 版。
# （测试与流水线均以 src/agentteams_poc/evidence.py 为准，避免双实现漂移。）
from agentteams_poc.evidence import EvidenceChain  # noqa: E402,F401

# ---------------------------------------------------------------------------
# Schema 校验
# ---------------------------------------------------------------------------
_SCHEMA_DIR = Path(__file__).resolve().parent


def load_schema(name: str) -> dict:
    p = _SCHEMA_DIR / f"{name}.schema.json"
    if not p.exists():
        raise FileNotFoundError(f"schema not found: {p}")
    return json.loads(p.read_text(encoding="utf-8"))


def validate_contract(payload: dict, schema_name: str) -> list[str]:
    """返回违规清单；空列表 = 通过。缺 jsonschema 时做最小字段检查。"""
    errors: list[str] = []
    schema = load_schema(schema_name)
    if HAVE_JSONSCHEMA:
        try:
            validate(instance=payload, schema=schema)
        except ValidationError as e:
            errors.append(f"{schema_name}: {e.message}")
    else:  # pragma: no cover - 兜底，jsonschema 正常安装
        req = schema.get("required", [])
        for k in req:
            if k not in payload:
                errors.append(f"{schema_name}: missing required field '{k}'")
    return errors


# ---------------------------------------------------------------------------
# 交接契约执行
# ---------------------------------------------------------------------------
class Handoff:
    """一次交接：from_agent -> to_agent，payload 过 schema 准入，产物写证据链。"""

    def __init__(self, evidence: EvidenceChain, trace_id: str):
        self.evidence = evidence
        self.trace_id = trace_id

    def deliver(self, from_agent: str, to_agent: str, payload: dict,
                schema_name: str, *, block_on_failure: bool = True) -> dict:
        errors = validate_contract(payload, schema_name)
        record = {
            "from": from_agent, "to": to_agent,
            "schema": schema_name,
            "payload": payload,
            "violations": errors,
            "status": "BLOCKED" if errors else "ACCEPTED",
        }
        self.evidence.append("handoff", record, trace_id=self.trace_id)
        if errors and block_on_failure:
            raise ValueError(
                f"handoff BLOCKED: {schema_name} violations: {errors}")
        return record
