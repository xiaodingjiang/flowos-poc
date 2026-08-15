"""pytest 共享夹具：把仓库根目录与 src/ 加入 sys.path，并隔离 registry 状态。

- sys.path：保证 `from agentteams_poc.*` 与 `from contracts.handoff import *` 在
  未安装包（未 pip install -e .）时也能被正确导入。
- AGENTTEAMS_POC_STATE：指向临时目录，测试期间的 defect_id 不污染仓库内
  state/seq.txt（可复现性：测试与 golden 互不影响）。
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (str(ROOT), str(ROOT / "src")):
    if p not in sys.path:
        sys.path.insert(0, p)

# 测试隔离的 registry 状态目录（seq 与仓库 state/seq.txt 解耦）
os.environ.setdefault(
    "AGENTTEAMS_POC_STATE",
    str(Path(tempfile.gettempdir()) / "agentteams-poc-test-state"),
)
