"""等价工具集成：repo-reader / repo-writer / test-runner 的包内落地实现。

对应 docs/tool-contract.md（等价 MCP 契约）。每个工具为纯 Python 函数，
入参/出参为 JSON 可序列化对象，便于迁移为 MCP tool。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional


def read_repo_bundle(repo_dir: Path) -> dict:
    """repo-reader 等价实现：只读代码库 bundle。

    出参: {"ok": true, "files": [{"path","content","bytes"}]}
    错误: {"ok": false, "error": "..."}
    """
    root = Path(repo_dir)
    if not root.is_dir():
        return {"ok": False, "error": f"repo dir not found: {root}"}
    files = []
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = str(p.relative_to(root)).replace("\\", "/")
            try:
                content = p.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError) as e:
                files.append({"path": rel, "content": "", "bytes": 0,
                              "error": str(e)})
                continue
            files.append({"path": rel, "content": content, "bytes": len(content)})
    return {"ok": True, "files": files}


def write_draft_patch(repo_dir: Path, patch: str, defect_id: str) -> dict:
    """repo-writer 等价实现：仅写草稿区（repo_dir/drafts/），生产路径白名单拒绝。

    出参: {"ok": true, "draft_path": "..."}
    错误: {"ok": false, "error": "..."}
    """
    root = Path(repo_dir)
    if not root.is_dir():
        return {"ok": False, "error": f"repo dir not found: {root}"}
    if not (isinstance(defect_id, str) and defect_id.startswith("DF-")):
        return {"ok": False, "error": "defect_id must match ^DF-\\d{4}$"}
    draft_dir = root / "drafts"
    draft_dir.mkdir(parents=True, exist_ok=True)
    # 白名单：只允许 drafts/ 下写
    target = draft_dir / f"{defect_id}.patch"
    try:
        target.write_text(patch, encoding="utf-8")
    except OSError as e:
        return {"ok": False, "error": f"write failed: {e}"}
    return {"ok": True, "draft_path": str(target)}


def run_tests(proposal: dict) -> dict:
    """test-runner 等价实现：校验测试存在性（POC 内确定性；复赛接真实 pytest runner）。

    出参: {"pass": bool, "detail": str, "tests": int}
    """
    tests = proposal.get("tests_added", []) or []
    return {
        "pass": bool(tests),
        "detail": f"已添加 {len(tests)} 条测试" if tests else "未添加任何测试",
        "tests": len(tests),
    }
