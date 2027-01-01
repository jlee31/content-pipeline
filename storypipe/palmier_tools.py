"""Run python -m storypipe.palmier_tools with Palmier open to refresh discovery."""
import json
from pathlib import Path

from storypipe.palmier import Palmier


def discover(client):
    tools = []
    params = {}
    while True:
        reply = client._reply(client._post("tools/list", params))
        if "error" in reply:
            raise SystemExit(reply["error"]["message"])
        result = reply["result"]
        tools.extend(result["tools"])
        if not result.get("nextCursor"):
            return tools
        params = {"cursor": result["nextCursor"]}


def properties(tools, name):
    return next((t["inputSchema"].get("properties", {}) for t in tools if t["name"] == name), {})


def capabilities(tools):
    entries = properties(tools, "add_clips").get("entries", {}).get("items", {}).get("properties", {})
    return {
        "vertical": [name for name in ("manage_project", "create_timeline") if "aspectRatio" in properties(tools, name)],
        "tracks": "manage_tracks" if "remove" in properties(tools, "manage_tracks") else None,
        "image": [t["name"] for t in tools if "image" in json.dumps(t).lower() and t["name"] in ("import_media", "add_clips")],
        "transform": "set_clip_properties" if "transform" in properties(tools, "set_clip_properties") else None,
        "audio": "add_clips" if "trackIndex" in entries and "startFrame" in entries else None,
        "speed": "set_clip_properties" if "speed" in properties(tools, "set_clip_properties") else None,
        "text": [t["name"] for t in tools if "text" in t["name"]],
    }


if __name__ == "__main__":
    tools = discover(Palmier())
    Path("docs/palmier-tools.json").write_text(json.dumps({"capabilities": capabilities(tools), "tools": tools}, indent=2) + "\n")
