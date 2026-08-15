"""AgentTeams POC —— 主数据（defect_id / trace_id 签发，单写多读）。

对应用户方案中 Data Steward `entity-registry-sync` 的最小切片。

诚实标注：
- 本 POC 的 defect_id 由本地状态文件（默认 $PWD/state/seq.txt，可用
  AGENTTEAMS_POC_STATE 覆盖）单调递增签发；真实 AgentTeams 中由框架主数据统一签发。
- seq 读写使用原子写（临时文件 + rename）与跨进程文件锁，多 Worker/多进程并发不重复。
- 安装为包后运行不会写进 site-packages（状态目录默认为进程工作目录下 state/）。
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path
from typing import Optional

from agentteams_poc._lock import file_lock

_SEQ_FILE: Optional[Path] = None


def _seq_file() -> Path:
    global _SEQ_FILE
    if _SEQ_FILE is None:
        override = os.environ.get("AGENTTEAMS_POC_STATE")
        if override:
            _SEQ_FILE = Path(override) / "seq.txt"
        else:
            _SEQ_FILE = Path.cwd() / "state" / "seq.txt"
    return _SEQ_FILE


def _next_seq() -> int:
    p = _seq_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    with file_lock(p):
        if p.exists():
            try:
                seq = int(p.read_text().strip() or "0")
            except ValueError:
                seq = 0
        else:
            seq = 0
        seq += 1
        # 原子写：临时文件 + rename，避免半写导致 seq 损坏
        fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".seq-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(str(seq))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, p)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        return seq


class Registry:
    """签发 defect_id / trace_id，并维护对象 -> 血缘引用（最小实体注册表）。"""

    def __init__(self):
        self._entities: dict[str, dict] = {}

    def new_defect_id(self) -> str:
        return f"DF-{_next_seq():04d}"

    @staticmethod
    def new_trace_id() -> str:
        return "tr-" + hashlib.sha256(os.urandom(16)).hexdigest()[:16]

    def register(self, entity_id: str, kind: str, meta: dict) -> None:
        self._entities[entity_id] = {"kind": kind, **meta}

    def get(self, entity_id: str) -> Optional[dict]:
        return self._entities.get(entity_id)

    def link(self, child: str, parent: str) -> None:
        """血缘：child 继承 parent 的 trace/上下文引用。"""
        ent = self._entities.setdefault(child, {"kind": "unknown"})
        ent["parent"] = parent
