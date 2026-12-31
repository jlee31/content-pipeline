package main

import (
	"fmt"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

const testFolder = "content/gta/projects/x"
const testVideo = testFolder + "/r.mov"

func projectFixture(t *testing.T, root string) string {
	t.Helper()
	dir := filepath.Join(root, testFolder)
	if err := os.MkdirAll(filepath.Join(dir, "memes"), 0755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "project.yaml"), []byte("name: X\nrecording: r.mov\nstatus: active\ncreated: 2026-12-22\n"), 0644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "r.mov"), []byte("video"), 0644); err != nil {
		t.Fatal(err)
	}
	return dir
}

func TestPythonProjectYamlReadByGo(t *testing.T) {
	repo, _ := filepath.Abs("..")
	py := filepath.Join(repo, ".venv/bin/python")
	if _, err := os.Stat(py); err != nil {
		t.Skip("no storypipe virtual environment")
	}
	root := t.TempDir()
	cmd := exec.Command(py, "-c", `
import sys
from pathlib import Path
from storypipe.projects import Project,write
folder=Path(sys.argv[1])
folder.mkdir(parents=True)
(folder/"a b.mov").touch()
write(Project("x","Dec 22 02:08","a b.mov","archived","2026-12-22",folder))
`, filepath.Join(root, testFolder))
	cmd.Dir = repo
	if out, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("%v: %s", err, out)
	}
	want := Project{Slug: "x", Name: "Dec 22 02:08", Recording: "a b.mov", Status: "archived", Created: "2026-12-22", Folder: testFolder, Video: testFolder + "/a b.mov"}
	if p, ok := readProject(root, testFolder); !ok || p != want {
		t.Fatalf("got %+v", p)
	}
}

func TestResolversInsideAndOutsideProject(t *testing.T) {
	root := t.TempDir()
	projectFixture(t, root)
	for _, c := range []struct {
		resolve func(string, string) string
		in, out string
	}{
		{scanFileFor, "scan/scan.json", "work/scan/r.json"},
		{findFileFor, "scan/find.json", "work/find/r.json"},
		{flagsFileFor, "flags.json", "work/flags/r.json"},
		{cutsDirFor, "cuts", "output/cuts/r"},
		{memesDirFor, "memes", memesDir},
	} {
		for file, want := range map[string]string{testVideo: testFolder + "/" + c.in, recordingsDir + "/r.mov": c.out} {
			if got := c.resolve(root, filepath.Join(root, file)); got != filepath.Join(root, want) {
				t.Errorf("%s: got %s, want %s", file, got, want)
			}
		}
	}
}

func TestBoardListsProjectsWithCounts(t *testing.T) {
	root := t.TempDir()
	dir := projectFixture(t, root)
	for _, name := range []string{"a", "b"} {
		os.WriteFile(filepath.Join(dir, "memes", name+".md"), []byte("clip: "+testVideo+"\n"), 0644)
	}
	os.MkdirAll(filepath.Join(root, reviewDir), 0755)
	os.WriteFile(filepath.Join(root, reviewDir, "a.mp4"), nil, 0644)
	memes := scanMemes(root)
	ft := scanFootage(root, memes)
	ft[0].Moments = []map[string]any{{"kind": "found"}, {"kind": "crash"}}
	ps := scanProjects(root, memes, ft)
	if len(ps) != 1 || ps[0].Drafts != 1 || ps[0].Rendered != 1 || ps[0].Moments != 1 || ft[0].Memes != 2 {
		t.Fatalf("board: %+v %+v", ps, ft)
	}
}
func TestBrokenProjectIsSkipped(t *testing.T) {
	root := t.TempDir()
	dir := projectFixture(t, root)
	for _, body := range []string{"name: X", "recording: ../x/r.mov"} {
		os.WriteFile(filepath.Join(dir, "project.yaml"), []byte(body), 0644)
		if len(scanProjects(root, nil, nil)) != 0 || len(scanFootage(root, nil)) != 0 {
			t.Fatalf("accepted %q", body)
		}
	}
}

// Recordings are gitignored, so a project pulled from git has its yaml and drafts but no video.
func TestProjectWithoutRecordingIsListedAsMissing(t *testing.T) {
	root := t.TempDir()
	dir := projectFixture(t, root)
	os.WriteFile(filepath.Join(dir, "memes/a.md"), []byte("clip: "+testVideo+"\n"), 0644)
	if ps := scanProjects(root, nil, nil); len(ps) != 1 || ps[0].Missing {
		t.Fatalf("with recording: %+v", ps)
	}
	os.Remove(filepath.Join(dir, "r.mov"))
	ps := scanProjects(root, scanMemes(root), nil)
	if len(ps) != 1 || !ps[0].Missing || ps[0].Name != "X" || ps[0].Drafts != 1 {
		t.Fatalf("without recording: %+v", ps)
	}
	if ft := scanFootage(root, nil); len(ft) != 0 {
		t.Fatalf("listed a missing recording as footage: %+v", ft)
	}
	s := &server{root: root}
	for _, a := range []action{{Do: "memes", Key: "x"}, {Do: "meme-render", Key: "a"}} {
		if _, err := s.act(a); err == nil || !strings.Contains(err.Error(), "recording missing") {
			t.Errorf("%s without a recording: %v", a.Do, err)
		}
	}
}
func TestProjectRecordingListedOnce(t *testing.T) {
	root := t.TempDir()
	dir := projectFixture(t, root)
	os.MkdirAll(filepath.Join(root, legacyVideos), 0755)
	if err := os.Symlink(dir, filepath.Join(root, legacyVideos, "gta6")); err != nil {
		t.Fatal(err)
	}
	if got := scanFootage(root, nil); len(got) != 1 || got[0].Project != "x" || got[0].File != testVideo {
		t.Fatalf("%+v", got)
	}
}
func TestUniqueMemeIDSpansProjects(t *testing.T) {
	root := t.TempDir()
	dir := projectFixture(t, root)
	os.MkdirAll(filepath.Join(root, memesDir), 0755)
	legacy := filepath.Join(root, memesDir, "x.md")
	os.WriteFile(legacy, nil, 0644)
	os.WriteFile(filepath.Join(dir, "memes/x.md"), nil, 0644)
	os.WriteFile(filepath.Join(dir, "memes/x-2.md"), nil, 0644)
	if memePath(root, "x") != legacy || uniqueMemeID(root, "x") != "x-3" {
		t.Fatal("id collision or lookup order")
	}
}
func TestFileAllowsProjectMedia(t *testing.T) {
	root := t.TempDir()
	dir := projectFixture(t, root)
	h := asApp((&server{root: root, token: testToken}).handler())
	for path, want := range map[string]int{"r.mov": 200, "scan/m01.jpg": 200, "scan/peek/x.png": 200, "cuts/c.mp4": 200, "project.yaml": 404, "flags.json": 404, "scan/scan.json": 404, "memes/x.md": 404, "cuts/a.jpg": 404} {
		file := filepath.Join(dir, path)
		os.MkdirAll(filepath.Dir(file), 0755)
		if _, err := os.Stat(file); os.IsNotExist(err) {
			os.WriteFile(file, nil, 0644)
		}
		w := httptest.NewRecorder()
		h.ServeHTTP(w, httptest.NewRequest("GET", "http://127.0.0.1/file/"+testFolder+"/"+path, nil))
		if w.Code != want {
			t.Errorf("%s: %d want %d", path, w.Code, want)
		}
	}
}

func TestBoardUnscannedProjectDuration(t *testing.T) {
	root := t.TempDir()
	projectFixture(t, root)
	file := filepath.Join(root, testVideo)
	s := &server{root: root, durs: map[string]float64{fmt.Sprintf("%s@%d", file, mtime(file)): 125}}
	ft := s.board()["footage"].([]Footage)[0]
	if ft.Duration != 125 || ft.Scanned {
		t.Fatalf("unscanned project duration = %v, scanned = %v", ft.Duration, ft.Scanned)
	}
}

func TestBoardUsesFirstMemePerID(t *testing.T) {
	root := t.TempDir()
	dir := projectFixture(t, root)
	for _, folder := range []string{filepath.Join(root, memesDir), filepath.Join(dir, "memes")} {
		if err := os.MkdirAll(folder, 0755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(folder, "same.md"), []byte("clip: r.mov\n"), 0644); err != nil {
			t.Fatal(err)
		}
	}
	got := scanMemes(root)
	if len(got) != 1 || got[0].Project != "" {
		t.Fatalf("expected legacy only, got %d", len(got))
	}
}

func TestProjectBackgroundCheck(t *testing.T) {
	root := t.TempDir()
	projectFixture(t, root)
	for _, name := range []string{storiesDir, scriptsDir} {
		folder := filepath.Join(root, name)
		if err := os.MkdirAll(folder, 0755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(folder, "story.md"), []byte("title: X\nbg: gta6\n---\nStory"), 0644); err != nil {
			t.Fatal(err)
		}
	}
	for _, check := range scan(root)[0].Checks {
		if check.Label == "bg gta6" {
			return
		}
	}
	t.Fatal("missing GTA background check")
}

func TestCompilationGoesStaleWithItsParts(t *testing.T) {
	root := t.TempDir()
	dir := projectFixture(t, root)
	write := func(path, body string) {
		t.Helper()
		if err := os.WriteFile(path, []byte(body), 0644); err != nil {
			t.Fatal(err)
		}
	}
	write(filepath.Join(dir, "memes", "a.md"), "clip: "+testVideo+"\nstart: 0\nend: 4\nspeed: 2\n---\n")
	write(filepath.Join(dir, "memes", "b.md"), "clip: "+testVideo+"\nstart: 1:00\nend: 1:05\n---\n")
	write(filepath.Join(dir, "memes", "all.md"), "parts: b, a  # play order\ntitle: both of them\nclip: "+testFolder+"/cuts/all.mp4\nstart: 0\nend: 61\n")
	os.MkdirAll(filepath.Join(root, reviewDir), 0755)
	video := filepath.Join(root, reviewDir, "all.mp4")
	write(video, "")
	old := time.Now().Add(-time.Hour)
	os.Chtimes(filepath.Join(dir, "memes", "all.md"), old, old)
	os.Chtimes(video, old.Add(time.Minute), old.Add(time.Minute))
	find := func() Meme {
		for _, m := range scanMemes(root) {
			if m.ID == "all" {
				return m
			}
		}
		t.Fatal("compilation missing")
		return Meme{}
	}
	m := find()
	if strings.Join(m.Parts, ",") != "b,a" || m.Seconds != 61 || m.Status != "stale" {
		t.Fatalf("compilation: %+v", m)
	}
	for _, name := range []string{"a.md", "b.md"} {
		os.Chtimes(filepath.Join(dir, "memes", name), old, old)
	}
	if m := find(); m.Status != "rendered" {
		t.Fatalf("status = %s, want rendered", m.Status)
	}
}

func TestMemePreviewAcceptsProjectCut(t *testing.T) {
	root := t.TempDir()
	projectFixture(t, root)
	cut := testFolder + "/cuts/all.mp4"
	os.MkdirAll(filepath.Join(root, testFolder, "cuts"), 0o755)
	if out, err := exec.Command("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10",
		"-f", "lavfi", "-i", "sine", "-t", "2", "-pix_fmt", "yuv420p", filepath.Join(root, cut)).CombinedOutput(); err != nil {
		t.Fatalf("ffmpeg: %v %s", err, out)
	}
	s := &server{root: root, durs: map[string]float64{}}
	got, err := s.act(action{Do: "meme-preview", Key: cut, Text: `{"t":0,"end":1}`})
	if err != nil || !strings.HasPrefix(got, "work/meme-preview/") {
		t.Fatalf("preview of a project cut: %q %v", got, err)
	}
	other := "elsewhere/all.mp4"
	os.MkdirAll(filepath.Join(root, "elsewhere"), 0o755)
	os.Link(filepath.Join(root, cut), filepath.Join(root, other))
	if _, err := s.act(action{Do: "meme-preview", Key: other, Text: `{"t":0,"end":1}`}); err == nil {
		t.Fatal("previewed a video outside recordings and project cuts")
	}
}

func TestCompilationNeedsRecordingOnlyForUnrenderedParts(t *testing.T) {
	root := t.TempDir()
	dir := projectFixture(t, root)
	for id, body := range map[string]string{
		"a": "clip: " + testVideo + "\n", "b": "clip: " + testVideo + "\n",
		"edit":  "clip: " + testFolder + "/cuts/edit.mp4\n",
		"fresh": "parts: a, b\n", "joined": "parts: a, b\nclip: " + testFolder + "/cuts/joined.mp4\n",
	} {
		if err := os.WriteFile(filepath.Join(dir, "memes", id+".md"), []byte(body), 0644); err != nil {
			t.Fatal(err)
		}
	}
	missing := func() map[string]bool {
		out := map[string]bool{}
		for _, m := range scanMemes(root) {
			out[m.ID] = m.MissingRecording
		}
		return out
	}
	if got := missing(); got["a"] || got["fresh"] || got["joined"] {
		t.Fatalf("recording present: %v", got)
	}
	os.Remove(filepath.Join(dir, "r.mov"))
	if got := missing(); !got["a"] || !got["edit"] || !got["fresh"] || !got["joined"] {
		t.Fatalf("recording absent: %v", got)
	}
	s := &server{root: root}
	for id, file := range map[string]string{"edit": "edit.mp4", "fresh": "r.mov", "joined": "r.mov"} {
		if _, err := s.act(action{Do: "meme-render", Key: id}); err == nil || !strings.Contains(err.Error(), "recording missing: put "+file) {
			t.Errorf("rendered %s without its recording: %v", id, err)
		}
	}
	os.MkdirAll(filepath.Join(dir, "cuts"), 0755)
	os.WriteFile(filepath.Join(dir, "cuts/edit.mp4"), nil, 0644)
	if missing()["edit"] {
		t.Fatal("an edit whose own video is here doesn't need the recording")
	}
	// Parts already rendered are joined as they are, so the compilation no longer needs the recording.
	for _, id := range []string{"a", "b"} {
		out := filepath.Join(root, "work/memes", id)
		os.MkdirAll(out, 0755)
		if err := os.WriteFile(filepath.Join(out, "final.mp4"), nil, 0644); err != nil {
			t.Fatal(err)
		}
	}
	if got := missing(); !got["a"] || got["fresh"] || got["joined"] {
		t.Fatalf("parts rendered: %v", got)
	}
}

func TestMergeMemesWritesCompilationPythonAccepts(t *testing.T) {
	root := t.TempDir()
	dir := projectFixture(t, root)
	for _, name := range []string{"a", "b", "c"} {
		os.WriteFile(filepath.Join(dir, "memes", name+".md"), []byte("clip: "+testVideo+"\nstart: 0\nend: 4\n---\n"), 0644)
	}
	s := &server{root: root, durs: map[string]float64{}}
	if _, err := s.act(action{Do: "meme-merge", Key: "c", Text: `["c","a","b"]`}); err != nil {
		t.Fatal(err)
	}
	draft := filepath.Join(dir, "memes", "c-merge.md")
	var merged Meme
	for _, m := range scanMemes(root) {
		if m.ID == "c-merge" {
			merged = m
		}
	}
	if strings.Join(merged.Parts, ",") != "c,a,b" || merged.Status != "new" || merged.Project != "x" {
		t.Fatalf("merged draft: %+v", merged)
	}
	for _, bad := range []string{`["a"]`, `["a","a"]`, `["a","nope"]`, `["a","c-merge"]`, `["a","../b"]`} {
		if _, err := s.act(action{Do: "meme-merge", Key: "a", Text: bad}); err == nil {
			t.Errorf("merged %s", bad)
		}
	}
	repo, _ := filepath.Abs("..")
	py := filepath.Join(repo, ".venv/bin/python")
	if _, err := os.Stat(py); err != nil {
		t.Skip("no storypipe virtual environment")
	}
	cmd := exec.Command(py, "-c", `
import sys
from storypipe import meme
ids = meme.compilation_parts(sys.argv[1])
print(",".join(f.stem for f in meme.check_parts(sys.argv[1], ids)), meme.is_draft(sys.argv[1]))
`, draft)
	cmd.Dir = repo
	out, err := cmd.CombinedOutput()
	if err != nil || strings.TrimSpace(string(out)) != "c,a,b False" {
		t.Fatalf("python read %q: %v", out, err)
	}
}
