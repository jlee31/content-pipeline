"""MCP boundary for Python and Storydesk integration tests.

The tool schemas come from docs/palmier-tools.json, the real `tools/list` of Palmier Pro, so a test can't pass
against a tool Palmier doesn't have. Like the real add_clips, a call without trackIndex puts its entries on one new
track."""
import json
from pathlib import Path

TOOLS = json.loads((Path(__file__).parents[1] / "docs" / "palmier-tools.json").read_text())["tools"]


class FakePalmier:
    def __init__(self, images=True):
        self.images = images
        self.calls = []
        self.tracks = [{"label": "V1", "trackId": "keep"}, {"label": "V2", "trackId": "old"}]
        self.next = 0

    def _post(self, method, params):
        assert method == "tools/list"
        return {"result": {"tools": TOOLS}}

    def _reply(self, reply):
        return reply

    def call(self, tool, **args):
        self.calls.append((tool, args))
        known = next(t for t in TOOLS if t["name"] == tool)
        assert set(args) <= set(known["inputSchema"].get("properties", {})), (tool, args)
        if tool == "import_media" and args["source"]["path"].endswith(".png") and not self.images:
            raise SystemExit("unsupported image")
        if tool == "add_clips":
            assert not any("trackIndex" in e for e in args["entries"])
            self.next += 1
            self.tracks.append({"label": f"T{self.next}", "trackId": f"t{self.next}",
                                "media": [e["mediaRef"] for e in args["entries"]]})
        if tool == "manage_tracks":
            gone = {r["trackId"] for r in args.get("remove", [])}
            self.tracks = [t for t in self.tracks if t["trackId"] not in gone]
        return {
            "get_media": {"timelines": [{"name": "sample-edit", "timelineId": "existing"}]},
            "get_timeline": {"tracks": [dict(t) for t in self.tracks]},
            "create_timeline": {"timelineId": "new"},
            "import_media": {"mediaRef": "media-" + Path(args.get("source", {}).get("path", "x")).suffix[1:]},
            "add_clips": {"clips": [{"id": "clip"}]},
        }.get(tool, {})
