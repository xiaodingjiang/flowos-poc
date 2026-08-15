import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.agentteams_poc.registry import Registry  # noqa: E402


def test_registry_issues_unique_ids():
    reg = Registry()
    d1 = reg.new_defect_id()
    d2 = reg.new_defect_id()
    assert d1 != d2
    assert d1.startswith("DF-")


def test_registry_single_write_read():
    reg = Registry()
    reg.register("DF-0001", "defect", {"root_cause_type": "NPE"})
    assert reg.get("DF-0001")["kind"] == "defect"


def test_registry_link_parent():
    reg = Registry()
    reg.register("DF-0001", "defect", {})
    reg.link("DF-0001", "REQ-001")
    assert reg.get("DF-0001")["parent"] == "REQ-001"
