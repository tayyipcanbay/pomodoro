"""Run a command with the settings from .env added to its environment:  python scripts/with_env.py .env -- cmd …

Used by `make dev`, `migrate`, `renderer` and `seed`, so only those commands get your secrets (tests, scanners
and installs never do), and the values never show up in make's output or in the process list. Reads plain
KEY=value lines like Docker Compose's env_file: blank lines and lines starting with # are skipped, the value is
everything after the first =, and one pair of surrounding quotes is removed. Standard library only.
"""
import os
import re
import sys

LINE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)")


def read(path: str) -> dict[str, str]:
    values = {}
    with open(path, encoding="utf-8") as f:
        for n, raw in enumerate(f, 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            m = LINE.fullmatch(line.removeprefix("export "))
            if not m:
                sys.exit(f"{path}:{n}: expected KEY=value")
            key, value = m.groups()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            values[key] = value
    return values


def main(argv: list[str]) -> None:
    if len(argv) < 3 or argv[1] != "--":
        sys.exit("usage: with_env.py .env -- command [args…]")
    path, cmd = argv[0], argv[2:]
    env = dict(os.environ)
    if os.path.exists(path):
        env.update(read(path))
    else:
        print(f"{path} not found: run `make env` first (continuing without it)", file=sys.stderr)
    os.execvpe(cmd[0], cmd, env)  # noqa: S606  # nosec B606 - runs the make target's own command


if __name__ == "__main__":
    main(sys.argv[1:])
