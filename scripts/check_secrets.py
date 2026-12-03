"""Look for secrets in the files git tracks (or would track): keys, tokens, private keys, filled-in .env files.

A safety net for `make security` when gitleaks isn't installed; CI also runs gitleaks over the whole history.
Exit code 1 lists what it found. A line can opt out with the comment  pragma: allowlist secret.
"""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATTERNS = {
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"),
    "Google OAuth client secret": re.compile(r"GOCSPX-[A-Za-z0-9_\-]{20,}"),
    "Google API key": re.compile(r"AIza[0-9A-Za-z_\-]{35}"),
    "AWS access key": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "Anthropic/OpenAI key": re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_\-]{32,}\b"),
    "Slack token": re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b"),
    "database URL with a password": re.compile(r"postgres(?:ql)?(?:\+\w+)?://[^:/\s@]+:(?!pomodoro@|PASSWORD@|password@)[^@\s/]{6,}@[^\s'\"]*(?:neon\.tech|amazonaws|supabase|render\.com|\.cloud)"),
    "Pomodoro token": re.compile(r"\bp(?:at|rt)_[A-Za-z0-9_\-]{40,}\b"),
}
SECRET_FILES = re.compile(r"(^|/)(\.env(\..+)?|env\.yaml|.+\.(pem|key|p12))$")
ALLOWED_FILES = {".env.example", "env.yaml.example"}


def tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout
    return [f for f in out.splitlines() if f]


def main() -> int:
    problems = []
    for name in tracked_files():
        path = ROOT / name
        if SECRET_FILES.search(name) and Path(name).name not in ALLOWED_FILES:
            problems.append(f"{name}: a secrets file must not be committed (it should be git-ignored)")
        if not path.is_file() or path.stat().st_size > 2_000_000:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if "pragma: allowlist secret" in line:
                continue
            for label, rx in PATTERNS.items():
                if rx.search(line):
                    problems.append(f"{name}:{i}: looks like a {label}")
    if problems:
        print("Possible secrets:\n  " + "\n  ".join(problems))
        return 1
    print("No secrets found.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
