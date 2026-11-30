import subprocess
import sys
import venv
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.slow
def test_clean_install_in_fresh_venv(tmp_path):
    """Install the package into a brand-new virtual environment and run the CLI."""
    env = tmp_path / "venv"
    venv.EnvBuilder(with_pip=True).create(env)
    py = env / "bin" / "python"
    r = subprocess.run([str(py), "-m", "pip", "install", "-q", str(ROOT)],
                       capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr[-2000:]
    r = subprocess.run([str(env / "bin" / "scar"), "--version"], capture_output=True, text=True)
    assert r.returncode == 0 and "scar 0.1.0" in r.stdout
    r = subprocess.run([str(env / "bin" / "scar"), "generate-data", "--days", "14", "--warehouses", "2",
                        "--out", str(tmp_path / "d")], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-2000:]
