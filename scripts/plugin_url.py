"""Point the Claude plugin at your own Pomodoro server.

Usage: python scripts/plugin_url.py https://pomodoro.example.com
Rewrites plugins/pomodoro/.claude-plugin/plugin.json (homepage and the connector URL). Commit the change to your
fork, then set PLUGIN_MARKETPLACE on your server to that fork (docs/self-hosting.md → Claude plugin).
"""

import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

MANIFEST = Path(__file__).resolve().parent.parent / "plugins" / "pomodoro" / ".claude-plugin" / "plugin.json"


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__.strip())
        return 2
    url = sys.argv[1].strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.path or parts.query:
        print("Give the site's https address without a path, e.g. https://pomodoro.example.com")
        return 2
    data = json.loads(MANIFEST.read_text())
    data["homepage"] = url
    data["mcpServers"]["pomodoro"]["url"] = url + "/mcp"
    MANIFEST.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    print(f"The plugin now connects to {url}/mcp")
    return 0


if __name__ == "__main__":
    sys.exit(main())
