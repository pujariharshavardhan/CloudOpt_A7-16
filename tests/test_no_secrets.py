"""AC-0.6: no AWS access keys in the repository; secret-bearing paths are gitignored."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", "data", "node_modules", "__pycache__", ".pytest_cache", ".venv", "venv"}
KEY_RE = re.compile(rb"(?<![A-Z0-9])(AKIA|ASIA)[A-Z0-9]{16}(?![A-Z0-9])")
SECRET_RE = re.compile(rb"aws_secret_access_key\s*[=:]\s*['\"]?[A-Za-z0-9/+]{40}")


def _files():
    for p in ROOT.rglob("*"):
        if p.is_file() and not (set(p.relative_to(ROOT).parts) & SKIP_DIRS) and p.stat().st_size < 5_000_000:
            yield p


def test_no_aws_keys_in_tree():
    hits = [str(p.relative_to(ROOT)) for p in _files()
            if KEY_RE.search(p.read_bytes()) or SECRET_RE.search(p.read_bytes())]
    assert hits == [], f"possible AWS credentials in: {hits}"


def test_pattern_actually_matches():
    fake = b"key=AKIA" + b"ABCDEFGHIJKLMNOP"
    assert KEY_RE.search(fake)


def test_gitignore_covers_secrets_and_data():
    lines = {l.strip() for l in (ROOT / ".gitignore").read_text().splitlines()}
    for needed in (".env", "*.db", "data/"):
        assert needed in lines
