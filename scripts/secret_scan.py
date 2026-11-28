"""PHASE 12 — DevSecOps secret scan (CI step).

Scans the backend source for common secret patterns (AWS/GCP/stripe keys,
GitHub tokens, private keys, generic high-entropy assignments). Exits non-zero
if any candidate is found outside an allowlist (test fixtures, .env.example).

Run by the ``api`` CI job. Not a substitute for a real SAST (bandit/semgrep) —
it's a lightweight guard that documents the DevSecOps posture. **"Ne pas déclarer
invulnérable."**
"""
import re
import sys
from pathlib import Path

PATTERNS = [
    (re.compile(r"AKIA[0-9A-Z]{16}"), "AWS access key id"),
    (re.compile(r"AIza[0-9A-Za-z_\-]{35}"), "Google API key"),
    (re.compile(r"sk_live_[0-9a-zA-Z]{24}"), "Stripe live secret key"),
    (re.compile(r"ghp_[A-Za-z0-9]{36}"), "GitHub personal access token"),
    (re.compile(r"gho_[A-Za-z0-9]{36}"), "GitHub OAuth token"),
    (re.compile(r"-----BEGIN (RSA |EC |OPENSSH |)PRIVATE KEY-----"), "Private key block"),
    (re.compile(r"(?i)password\s*=\s*['\"][^'\"]{8,}['\"]"), "Hardcoded password assignment"),
    (re.compile(r"(?i)secret\s*=\s*['\"][^'\"]{16,}['\"]"), "Hardcoded secret assignment"),
    (re.compile(r"(?i)api[_-]?key\s*=\s*['\"][^'\"]{20,}['\"]"), "Hardcoded API key assignment"),
]

# Files/dirs to skip (test fixtures, vendored, env examples, this script itself).
SKIP = {"tests", "__pycache__", ".venv", "node_modules", ".env.example", "seed_admin_e2e.py",
        "seed_browser_e2e.py", "secret_scan.py", "conftest.py"}


def scan(root: Path):
    findings = []
    for path in root.rglob("*.py"):
        if any(part in SKIP for part in path.parts):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            for pattern, label in PATTERNS:
                if pattern.search(line):
                    # Allow obviously-fake test/example values.
                    if any(fake in line for fake in ("example", "fake", "test-", "ci-ephemeral",
                                                     "integration-test", "placeholder", "XXXX", "your-")):
                        continue
                    findings.append((str(path.relative_to(root)), lineno, label, line.strip()[:120]))
    return findings


def main():
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("backend/app")
    if not root.exists():
        print(f"secret_scan: root {root} not found — skipping (non-fatal)")
        return 0
    findings = scan(root)
    if not findings:
        print(f"secret_scan: PASS — no secret candidates in {root}")
        return 0
    print(f"secret_scan: FAIL — {len(findings)} candidate(s) found:")
    for f, lineno, label, line in findings[:20]:
        print(f"  {f}:{lineno} [{label}] {line}")
    if len(findings) > 20:
        print(f"  ... and {len(findings) - 20} more")
    return 1


if __name__ == "__main__":
    sys.exit(main())
