"""MCP boundary for Python and Storydesk integration tests."""


class FakePalmier:
    def __init__(self, images=True):
        self.images = images
        self.calls = []
        self.tracks = [{"name": "manual", "id": "keep"}, {"name": "sd:old", "id": "old"}]
        self.next = 0

    def _post(self, method, params):
        assert method == "tools/list"
        fields = {"create_track": {"name": {}, "type": {}}, "delete_track": {"trackId": {}},
                  "add_clips": {"entries": {"items": {"properties": {"trackId": {}, "gain": {}}}}}}
        return {"result": {"tools": [{"name": k, "inputSchema": {"properties": v}} for k, v in fields.items()]}}

    def _reply(self, reply):
        return reply

    def call(self, tool, **args):
        self.calls.append((tool, args))
        if tool == "import_media" and args["source"]["path"].endswith(".png") and not self.images:
            raise SystemExit("unsupported image")
        if tool == "create_track":
            self.next += 1
            self.tracks.append(dict(args, id=str(self.next)))
        if tool == "delete_track":
            self.tracks = [t for t in self.tracks if t["id"] != args["trackId"]]
        return {
            "get_media": {"timelines": [{"name": "sample-edit", "timelineId": "existing"}]},
            "get_timeline": {"tracks": list(self.tracks)},
            "create_timeline": {"timelineId": "new"},
            "create_track": {"trackId": str(self.next)},
            "import_media": {"mediaRef": "media"},
            "add_clips": {"clips": [{"id": "clip"}]},
        }.get(tool, {})
