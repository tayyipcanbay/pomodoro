"""Create .env from .env.example with fresh random secrets. Never overwrites an existing .env.

Usage: python scripts/make_env.py [path]   (default: .env next to .env.example)
"""

import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / ".env"
    if target.exists():
        print(f"{target} already exists; leaving it alone.")
        return 0
    render_token = secrets.token_urlsafe(48)
    lines = []
    for line in (ROOT / ".env.example").read_text().splitlines():
        key = line.split("=", 1)[0]
        if key == "SECRET_KEY":
            line = f"SECRET_KEY={secrets.token_urlsafe(48)}"
        elif key in ("FIGURE_RENDERER_TOKEN", "RENDER_TOKEN"):
            line = f"{key}={render_token}"
        lines.append(line)
    target.write_text("\n".join(lines) + "\n")
    target.chmod(0o600)
    print(f"Wrote {target} with new random secrets.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
