import subprocess
from unittest.mock import Mock

from src.rag_core.tools.sandbox import execute_python_code


def test_execute_python_code_refuses_benign_code_before_starting_subprocess(monkeypatch):
    run = Mock(return_value=subprocess.CompletedProcess([], 0, stdout="42\n", stderr=""))
    monkeypatch.setattr(subprocess, "run", run)

    result = execute_python_code("print(6 * 7)")

    run.assert_not_called()
    assert result["success"] is False
    assert result["stdout"] == ""
    assert "Chưa kiểm chứng" in result["stderr"]
