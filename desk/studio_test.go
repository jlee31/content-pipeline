package main

import (
	"encoding/json"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestStudioTimeline(t *testing.T) {
	if _, err := exec.LookPath("node"); err != nil {
		t.Skip("requires node")
	}
	if out, err := exec.Command("node", "--test", "testdata/studio.test.js", "testdata/studio-dom.test.js", "testdata/ramp.test.js", "testdata/hover.test.js").CombinedOutput(); err != nil {
		t.Fatalf("%s: %v", out, err)
	}
}

// Use a real project and Python worker. Never point a test save at the user's projects.
func studioFixture(t *testing.T) *server {
	t.Helper()
	repo, _ := filepath.Abs("..")
	root := t.TempDir()
	projectFixture(t, root)
	if _, err := exec.LookPath("ffmpeg"); err != nil {
		t.Skip("requires FFmpeg")
	}
	if _, err := os.Stat(filepath.Join(repo, ".venv/bin/python")); err != nil {
		t.Skip("requires Python environment")
	}
	if err := os.Symlink(filepath.Join(repo, ".venv"), filepath.Join(root, ".venv")); err != nil {
		t.Fatal(err)
	}
	paths, err := filepath.Glob(filepath.Join(repo, "storypipe", "*.py"))
	if err != nil {
		t.Fatal(err)
	}
	paths = append(paths, filepath.Join(repo, "config.yaml"))
	if err := os.MkdirAll(filepath.Join(root, "storypipe"), 0755); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(filepath.Join(repo, "storypipe/tts"), filepath.Join(root, "storypipe/tts")); err != nil {
		t.Fatal(err)
	}
	for _, path := range paths {
		rel, _ := filepath.Rel(repo, path)
		b, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		if err = os.WriteFile(filepath.Join(root, rel), b, 0644); err != nil {
			t.Fatal(err)
		}
	}
	cmd := exec.Command("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=24:duration=3", "-pix_fmt", "yuv420p", filepath.Join(root, testVideo))
	if out, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("%s: %v", out, err)
	}
	return &server{root: root, slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}
}

func studioReply(t *testing.T, s *server, op, text string) string {
	t.Helper()
	id, err := s.act(action{Do: "studio", Key: testVideo, Notes: op, Text: text})
	if err != nil {
		t.Fatal(err)
	}
	if op == "open" || op == "snap" {
		return id
	}
	deadline := time.Now().Add(30 * time.Second)
	for time.Now().Before(deadline) {
		result, err := s.act(action{Do: "studio-result", Key: testVideo, Text: id})
		if err != nil {
			t.Fatal(err)
		}
		if result != "" {
			return result
		}
		time.Sleep(20 * time.Millisecond)
	}
	t.Fatal("timed out waiting for Studio")
	return ""
}

func TestStudioReadsWorkerPreviewAndDraft(t *testing.T) {
	s := studioFixture(t)
	var info struct {
		Duration float64
		Source   string
		Tracks   int
	}
	if err := json.Unmarshal([]byte(studioReply(t, s, "open", "{}")), &info); err != nil || info.Duration != 3 || info.Source == "" || info.Tracks != 0 {
		t.Fatalf("open %+v: %v", info, err)
	}
	spec := `{"name":"test","cuts":[{"start":0.5,"end":2.5}],"frame":"wide","caption":"wrong turn"}`
	var out struct {
		Video, Draft string
		Duration     float64
	}
	if err := json.Unmarshal([]byte(studioReply(t, s, "preview", spec)), &out); err != nil || !strings.HasPrefix(out.Video, "work/meme-preview/") || out.Duration != 2 {
		t.Fatalf("preview %+v: %v", out, err)
	}
	rec := httptest.NewRecorder()
	asApp(s.handler()).ServeHTTP(rec, httptest.NewRequest("GET", "http://127.0.0.1:7790/file/"+out.Video, nil))
	if rec.Code != 200 || rec.Body.Len() == 0 {
		t.Errorf("preview not served: %d", rec.Code)
	}
	if err := json.Unmarshal([]byte(studioReply(t, s, "save", spec)), &out); err != nil {
		t.Fatal(err)
	}
	ms := scanMemes(s.root)
	if len(ms) != 1 || ms[0].Project != "x" || ms[0].ID != out.Draft || ms[0].Seconds != 2 || ms[0].Caption != "wrong turn" || ms[0].Status != "new" {
		t.Fatalf("Studio draft was not visible in Clip to Edit: %+v", ms)
	}
	req, _ := json.Marshal(map[string]string{"draft": out.Draft})
	var resumed struct {
		Edit struct {
			Name, Frame string
			Cuts        []struct{ Start, End float64 }
		}
		Changed bool
	}
	if err := json.Unmarshal([]byte(studioReply(t, s, "open", string(req))), &resumed); err != nil {
		t.Fatal(err)
	}
	edit := resumed.Edit
	if resumed.Changed || edit.Name != "test" || edit.Frame != "wide" || len(edit.Cuts) != 1 || edit.Cuts[0].End != 2.5 {
		t.Fatalf("did not resume the saved edit: %+v", resumed)
	}
	board, _ := json.Marshal(s.board()["jobs"])
	if strings.Contains(string(board), out.Video) {
		t.Fatal("Studio output leaked into board polls")
	}
}

func TestStudioLimitsOperationsAndOwnership(t *testing.T) {
	s := studioFixture(t)
	for _, a := range []action{
		{Do: "studio", Key: "config.yaml", Notes: "open", Text: "{}"},
		{Do: "studio", Key: testVideo, Notes: "upload", Text: "{}"},
		{Do: "studio", Key: testVideo, Notes: "save", Text: "bad"},
		{Do: "studio", Key: testVideo, Notes: "rank", Text: strings.Repeat("a", 1024*1024+1)},
		{Do: "studio-result", Key: testVideo, Text: "9"},
	} {
		if _, err := s.act(a); err == nil {
			t.Fatalf("accepted %s for %s", a.Notes, a.Key)
		}
	}
	j := s.start("render", testVideo, "meme")
	defer s.finish(j, false)
	if _, err := s.act(action{Do: "studio", Key: testVideo, Notes: "save", Text: "{}"}); err == nil {
		t.Fatal("concurrent save")
	}
	if _, err := s.act(action{Do: "studio-result", Key: testVideo, Text: "1"}); err == nil {
		t.Fatal("other job result")
	}
}
