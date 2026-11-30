import re
import subprocess
from pathlib import Path

import pytest

from scar.remediation import engine

ROOT = Path(__file__).resolve().parents[2]
SECRET_PATTERNS = [r"-----BEGIN (RSA |EC )?PRIVATE KEY-----", r"(?i)password\s*=\s*['\"][^'\"]{4,}['\"]",
                   r"ghp_[A-Za-z0-9]{30,}", r"(?i)aws_secret_access_key", r"eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}"]


def test_execute_always_refused():
    with pytest.raises(engine.UnauthorizedRemediationError):
        engine.execute({"recommendation_id": "x"})
    with pytest.raises(engine.UnauthorizedRemediationError):
        engine.execute({"recommendation_id": "x"}, mode="EXECUTE", approved=True, force=True)


def test_no_execution_path_in_engine():
    src = (ROOT / "src/scar/remediation/engine.py").read_text()
    assert "cursor" not in src and ".execute(" not in src


def test_rendered_sql_never_executed(small_run):
    for a in small_run["artifacts"].values():
        if len(a["recs"]):
            assert (~a["recs"].executed.astype(bool)).all()
            assert (a["recs"]["mode"] == "DRY_RUN").all()


def _tracked_files():
    try:
        out = subprocess.check_output(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT)
        return [ROOT / p for p in out.decode().splitlines()]
    except Exception:
        return [p for p in ROOT.rglob("*") if p.is_file() and ".git" not in p.parts]


def test_no_secrets_in_repository():
    hits = []
    for p in _tracked_files():
        if p.suffix in {".parquet", ".png", ".svg", ".pdf", ".zip"} or not p.exists() or p.stat().st_size > 2e6:
            continue
        txt = p.read_text(errors="ignore")
        for pat in SECRET_PATTERNS:
            if re.search(pat, txt) and "SECRET_PATTERNS" not in txt:
                hits.append((str(p), pat))
    assert not hits, hits


def test_env_example_has_no_values():
    p = ROOT / ".env.example"
    if p.exists():
        for line in p.read_text().splitlines():
            if line.strip() and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                assert v.strip() in ("", "<required>", "<optional>") or "PASSWORD" not in k
