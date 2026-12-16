r"""算法单元测试引用包装：直接运行 vision/tools/test_rules.py 与 test_reporter.py，不重写用例。

运行：
    D:\software\Anaconda3\envs\cg-api\python.exe -m pytest tests\unit -q
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TORCH_PY = Path(r"D:\software\Anaconda3\envs\torch241_cu124\python.exe")


def _run(script: Path, python_exe: str):
    proc = subprocess.run(
        [python_exe, str(script)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    assert proc.returncode == 0, f"{script.name} exit {proc.returncode}\n{out}"
    assert "FAIL " not in out, f"{script.name} 存在 FAIL\n{out}"
    return out


def _vision_python() -> str:
    return str(TORCH_PY) if TORCH_PY.exists() else os.environ.get("VISION_PYTHON", sys.executable)


def test_vision_rules():
    out = _run(ROOT / "vision" / "tools" / "test_rules.py", _vision_python())
    assert "PASS " in out


def test_vision_reporter():
    out = _run(ROOT / "vision" / "tools" / "test_reporter.py", _vision_python())
    assert "PASS " in out
