import subprocess
import sys


def test_module_is_runnable_with_help():
    result = subprocess.run(
        [sys.executable, "-m", "ve_autotune", "--help"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert "log" in result.stdout
    assert "tune" in result.stdout
