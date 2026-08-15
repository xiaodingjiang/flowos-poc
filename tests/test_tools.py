"""等价工具集成契约测试：docs/tool-contract.md 声明的三个工具。"""
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from agentteams_poc.tools import (  # noqa: E402
    read_repo_bundle, run_tests, write_draft_patch,
)

SCENARIO = Path(__file__).parent.parent / "scenarios" / "order-pay-fail"


def test_read_repo_bundle_returns_real_files(tmp_path):
    (tmp_path / "a.txt").write_text("hello", encoding="utf-8")
    res = read_repo_bundle(tmp_path)
    assert res["ok"] is True
    assert any(f["path"] == "a.txt" and f["content"] == "hello" for f in res["files"])


def test_read_repo_bundle_missing_dir(tmp_path):
    res = read_repo_bundle(tmp_path / "nope")
    assert res["ok"] is False
    assert "not found" in res["error"]


def test_write_draft_patch_whitelist(tmp_path):
    res = write_draft_patch(tmp_path, "--- a/x\n+++ b\n", "DF-0001")
    assert res["ok"] is True
    assert "drafts" in res["draft_path"]
    assert (tmp_path / "drafts" / "DF-0001.patch").exists()


def test_write_draft_patch_rejects_bad_id(tmp_path):
    res = write_draft_patch(tmp_path, "patch", "NOT-A-DEFECT")
    assert res["ok"] is False


def test_run_tests_present():
    res = run_tests({"tests_added": [{"name": "t", "type": "unit"}]})
    assert res["pass"] is True
    assert res["tests"] == 1


def test_run_tests_missing():
    res = run_tests({})
    assert res["pass"] is False
    assert res["tests"] == 0


def test_scenario_bundle_readable():
    res = read_repo_bundle(SCENARIO / "input" / "repo-bundle")
    assert res["ok"] is True
    # 至少能读到 README.md（真实文件，不是编造引用）
    assert any(f["path"] == "README.md" for f in res["files"])
