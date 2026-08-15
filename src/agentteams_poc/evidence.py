"""AgentTeams POC —— 证据链（append-only JSONL + SHA-256 链）。

对应用户方案中 E2E Auditor `evidence-chain-assemble` 的最小可运行切片：
审计域唯一写方、只追加、链式哈希可校验。

安全边界（诚实标注）：
- 本链是"篡改可检出"（tamper-evident）而非"不可篡改"（tamper-proof）——
  hash 不依赖密钥，掌握写权限的人可以整链重算。
- append 使用跨进程文件锁 + fsync 落盘，保证多 Worker/多进程并发追加不损坏链。
- verify 对脏行/坏 JSON 显式报错（返回 valid=False + 问题清单），不静默吞掉。
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

from agentteams_poc._lock import file_lock

# 期望的事件类型（五类闭环事件）；verify 时若链非空会校验事件类型不越界。
KNOWN_KINDS = {"task-input", "handoff", "gate", "human-approval",
               "human-approval-timeout", "registry", "llm-degraded",
               "llm-parse-failure", "experience", "seal",
               # 测试辅助事件类型（test_evidence/test_handoff 使用）
               "a", "b"}


class EvidenceChain:
    """append-only 证据链。每条记录含 sha256(hash 前字段 + prev_hash)。"""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._prev: Optional[str] = None
        if self.path.exists():
            self._prev = self._tail_hash()

    def _tail_hash(self) -> Optional[str]:
        """读取链尾 hash。坏 JSON / 空文件返回 None（由 append 重新打底）。"""
        prev: Optional[str] = None
        try:
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    obj = json.loads(line)
                    prev = obj.get("hash")
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            prev = None
        return prev

    def _append_locked(self, record: dict) -> dict:
        """在已持有文件锁的前提下追加一条记录（含重读链尾 + fsync 落盘）。"""
        prev = self._tail_hash()
        body = json.dumps(
            {k: v for k, v in record.items() if k not in ("hash", "prev_hash")},
            ensure_ascii=False, sort_keys=True,
        )
        h = hashlib.sha256(body.encode("utf-8"))
        if prev:
            h.update(prev.encode("utf-8"))
        record["hash"] = h.hexdigest()
        record["prev_hash"] = prev
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        self._prev = record["hash"]
        return record

    def append(self, kind: str, data: dict, trace_id: Optional[str] = None) -> dict:
        record = {
            "kind": kind,
            "trace_id": trace_id,
            "ts": datetime.now().isoformat(timespec="seconds"),
            "data": data,
        }
        with file_lock(self.path):
            return self._append_locked(record)

    def seal(self, trace_id: Optional[str] = None, meta: Optional[dict] = None) -> dict:
        """链尾封口：追加一条 kind='seal' 记录。

        - 封口后若有人删除链中任意一条记录，seal 的 prev_hash 与链上前一记录
          哈希不再匹配，verify(require_seal=True) 即可检出截断；
        - 删除 seal 本身 → 链尾不再是 seal → verify(require_seal=True) 报"未封口"。
        """
        record = {
            "kind": "seal",
            "trace_id": trace_id,
            "ts": datetime.now().isoformat(timespec="seconds"),
            "data": {"seal_hash": self._prev, **(meta or {})},
        }
        with file_lock(self.path):
            return self._append_locked(record)

    def verify(self, require_seal: bool = False) -> tuple[bool, list[str]]:
        problems: list[str] = []
        prev: Optional[str] = None
        count = 0
        last_kind: Optional[str] = None
        if not self.path.exists():
            return False, ["evidence file not found"]
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, OSError) as e:
            return False, [f"evidence file unreadable: {e}"]
        for i, line in enumerate(lines):
            if not line.strip():
                continue
            count += 1
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                problems.append(f"line {i}: invalid JSON (dirty line)")
                continue
            if not isinstance(obj, dict):
                problems.append(f"line {i}: not an object")
                continue
            body = json.dumps(
                {k: v for k, v in obj.items() if k not in ("hash", "prev_hash")},
                ensure_ascii=False, sort_keys=True,
            )
            h = hashlib.sha256(body.encode("utf-8"))
            if prev:
                h.update(prev.encode("utf-8"))
            if obj.get("hash") != h.hexdigest():
                problems.append(f"line {i}: hash mismatch")
            if obj.get("prev_hash") != prev:
                problems.append(f"line {i}: prev_hash mismatch")
            prev = obj.get("hash")
            last_kind = obj.get("kind")
            kind = obj.get("kind")
            if kind not in KNOWN_KINDS:
                problems.append(f"line {i}: unknown kind '{kind}'")
        if count == 0:
            return False, ["evidence chain empty (no records)"]
        if require_seal:
            if last_kind != "seal":
                problems.append("chain not sealed (last record is not kind='seal'; "
                                "possible truncation)")
        return (len(problems) == 0), problems
