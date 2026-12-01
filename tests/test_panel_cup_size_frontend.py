"""Exercise the Freestyle cup size controls, preview and service call in Node."""

from pathlib import Path
import subprocess


def test_freestyle_cup_size():
    result = subprocess.run(
        ["node", "--experimental-vm-modules", "--test", "tests/frontend/cup_size.test.mjs"],
        cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stdout + result.stderr
