package main

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"
)

func TestServerBoardAndFiles(t *testing.T) {
	root := t.TempDir()
	for _, d := range []string{storiesDir, scriptsDir, reviewDir, "content/leetcode/two-sum/output"} {
		os.MkdirAll(filepath.Join(root, d), 0o755)
	}
	os.WriteFile(filepath.Join(root, storiesDir, "a.md"), []byte("My title\nbody"), 0o644)
	os.WriteFile(filepath.Join(root, "content/leetcode/two-sum/request.md"), []byte("# 1. Two Sum\n"), 0o644)
	os.WriteFile(filepath.Join(root, reviewDir, "x.jpg"), []byte("jpg"), 0o644)
	os.WriteFile(filepath.Join(root, "secret.yaml"), []byte("no"), 0o644)
	s := &server{root: root, slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}
	h := asApp(s.handler())

	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, httptest.NewRequest("GET", "http://127.0.0.1:7790/api/board", nil))
	var b struct {
		Version string
		Stories []storyJSON
		Leets   []leetJSON
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &b); err != nil {
		t.Fatal(err)
	}
	if b.Version == "" || b.Version != version {
		t.Error("board must report the running Storydesk build")
	}
	if len(b.Stories) != 1 || b.Stories[0].Status != "new" || b.Stories[0].Hook != "My title" {
		t.Fatalf("stories: %+v", b.Stories)
	}
	if len(b.Leets) != 1 || b.Leets[0].Title != "1. Two Sum" {
		t.Fatalf("leets: %+v", b.Leets)
	}

	for path, want := range map[string]int{"/file/output/review/x.jpg": 200, "/file/secret.yaml": 404, "/": 200} {
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, httptest.NewRequest("GET", "http://127.0.0.1:7790"+path, nil))
		if rec.Code != want {
			t.Errorf("%s: %d, want %d", path, rec.Code, want)
		}
	}

	rec = httptest.NewRecorder()
	up := httptest.NewRequest("POST", "http://127.0.0.1:7790/api/act", strings.NewReader(`{"do":"leet-upload","key":"two-sum"}`))
	up.Header.Set("Content-Type", "application/json")
	h.ServeHTTP(rec, up)
	if rec.Code != 409 { // not staged
		t.Errorf("upload of unstaged leet: %d", rec.Code)
	}
}

func TestLeetSlugMatchesPython(t *testing.T) {
	for q, want := range map[string]string{"853. Car Fleet": "car-fleet", "LeetCode 647: Palindromic Substrings": "palindromic-substrings"} {
		if got := leetSlug(q); got != want {
			t.Errorf("%q -> %q, want %q", q, got, want)
		}
	}
}

func TestScanClips(t *testing.T) {
	root := t.TempDir()
	for _, d := range []string{recordingsDir + "/clips", memesDir, reviewDir, "work/scan/rec"} {
		os.MkdirAll(filepath.Join(root, d), 0o755)
	}
	os.WriteFile(filepath.Join(root, "videos", "background.mp4"), nil, 0o644) // a story background, not footage
	os.WriteFile(filepath.Join(root, recordingsDir, "rec.mov"), nil, 0o644)
	os.WriteFile(filepath.Join(root, "work/scan", "rec.json"), []byte(`{"duration": 600, "moments": [
		{"start": 5, "end": 9, "score": 99},
		{"start": 10, "end": 20, "score": 12, "clip_score": 55, "sheet": "`+filepath.Join(root, "work/scan/rec/m01.jpg")+`"},
		{"start": 50, "end": 60, "score": 5, "clip_score": 82, "kind": "death", "sheet": "`+filepath.Join(root, "work/scan/rec/m02.jpg")+`"}]}`), 0o644)
	os.WriteFile(filepath.Join(root, memesDir, "a.md"), []byte("clip: content/gta/recordings/rec.mov\nstart: 0:50\nend: 1:00\nspeed: 0.5\ncaption: me when\n---\n2 | BRO\n"), 0o644)
	os.WriteFile(filepath.Join(root, memesDir, "b.md"), []byte("clip: content/gta/recordings/rec.mov\nstart: 10\nend: 20\n"), 0o644)
	os.WriteFile(filepath.Join(root, reviewDir, "b.mp4"), nil, 0o644)
	rec := filepath.Join(root, recordingsDir, "rec.mov")
	st, err := os.Stat(rec)
	if err != nil {
		t.Fatal(err)
	}
	sheet := filepath.Join(root, "work", "find", "rec", "match.jpg")
	os.MkdirAll(filepath.Dir(sheet), 0o755)
	os.WriteFile(sheet, nil, 0o644)
	os.WriteFile(filepath.Join(root, "work", "find", "rec.json"), []byte(fmt.Sprintf(
		`{"mtime":%d,"duration":600,"query":"cocaine under the sea","matches":[{"start":80,"end":200,"clip_reason":"swimming the seabed","sheet":%q}]}`,
		st.ModTime().UnixNano(), sheet)), 0o644)

	memes := scanMemes(root)
	if len(memes) != 2 || memes[0].Seconds != 20 || memes[0].Status != "new" || len(memes[0].Beats) != 1 || memes[1].Status != "rendered" {
		t.Fatalf("memes: %+v", memes)
	}
	ft := scanFootage(root, memes)
	if len(ft) != 1 || !ft[0].Scanned || ft[0].Memes != 2 || ft[0].Thumb != "work/scan/rec/m02.jpg" || len(ft[0].Moments) != 3 {
		t.Fatalf("footage: %+v", ft)
	}
	found := ft[0].Moments[2]
	if found["kind"] != "found" || found["query"] != "cocaine under the sea" || found["start"].(float64) != 80 || ft[0].FindQuery != "cocaine under the sea" {
		t.Fatalf("find: %+v", found)
	}
}

func TestFindMissKeepsTheDescription(t *testing.T) {
	root := t.TempDir()
	os.MkdirAll(filepath.Join(root, recordingsDir), 0o755)
	rec := filepath.Join(root, recordingsDir, "rec.mov")
	os.WriteFile(rec, nil, 0o644)
	st, err := os.Stat(rec)
	if err != nil {
		t.Fatal(err)
	}
	os.MkdirAll(filepath.Join(root, "work", "find"), 0o755)
	os.WriteFile(filepath.Join(root, "work", "find", "rec.json"), []byte(fmt.Sprintf(
		`{"mtime":%d,"duration":30,"query":"- timelapse --keep","matches":[]}`, st.ModTime().UnixNano())), 0o644)
	ft := scanFootage(root, nil)
	if len(ft) != 1 || ft[0].FindQuery != "- timelapse --keep" || len(ft[0].Moments) != 0 {
		t.Fatalf("miss: %+v", ft)
	}
}

func TestPythonRubricReviewAppearsInFootage(t *testing.T) {
	project, err := filepath.Abs("..")
	if err != nil {
		t.Fatal(err)
	}
	py := filepath.Join(project, ".venv", "bin", "python")
	if _, err := os.Stat(py); err != nil {
		t.Skip("no storypipe virtual environment")
	}
	root := t.TempDir()
	cmd := exec.Command(py, "-c", `
import json
import sys
from pathlib import Path
from storypipe import clip_review, llm, scan, scout

root, video_dir, memes_dir = map(Path, sys.argv[1:])
video = root / video_dir / "rec.mov"
video.parent.mkdir(parents=True)
video.touch()
cfg = {"work_dir": root / "work"}
sheet = cfg["work_dir"] / "scan/rec/moment.jpg"
sheet.parent.mkdir(parents=True)
sheet.touch()
candidate = dict(peak=20, start=17, end=27, sheet=str(sheet))
row = dict(peak=20, reason="Car flips.", must_flag=False, category="crash",
           angle="Show the flip", editing="Open on the turn", confidence="high",
           points=dict(entertainment=15, surprise=30, visual=12, payoff=15, shareability=10))
llm.ask = lambda *args, **kwargs: json.dumps([row])
scan.contact_sheet = lambda video, start, end, dest, **kw: Path(dest).touch()
data = clip_review.review(cfg, video, dict(duration=60, moments=[candidate]))
draft = root / memes_dir / "rec-20.md"
draft.parent.mkdir(parents=True)
moment, = data["moments"]
scout.write_meme(draft, video, moment["start"], moment["end"], score=moment["clip_score"])
`, root, recordingsDir, memesDir)
	cmd.Dir = project
	if out, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("python review failed: %v: %s", err, out)
	}
	memes := scanMemes(root)
	if len(memes) != 1 || memes[0].Score == nil || *memes[0].Score != 82 {
		t.Fatalf("memes: %+v", memes)
	}
	footage := scanFootage(root, memes)
	if len(footage) != 1 || len(footage[0].Moments) != 1 {
		t.Fatalf("footage: %+v", footage)
	}
	moment := footage[0].Moments[0]
	if moment["clip_score"] != float64(82) || moment["clip_reason"] != "Car flips." || moment["end"] != float64(30) {
		t.Fatalf("moment: %+v", moment)
	}
}

// A web page in the user's browser must not be able to drive the local server (uploads!), and a
// DNS-rebound hostname must not read the board.
func TestServerRefusesCrossSite(t *testing.T) {
	s := &server{root: t.TempDir(), slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}
	h := asApp(s.handler())
	req := func(method, host, ctype, origin string) int {
		r := httptest.NewRequest(method, "http://"+host+"/api/act", strings.NewReader(`{"do":"nope"}`))
		if method == "GET" {
			r = httptest.NewRequest(method, "http://"+host+"/api/board", nil)
		}
		if ctype != "" {
			r.Header.Set("Content-Type", ctype)
		}
		if origin != "" {
			r.Header.Set("Origin", origin)
		}
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, r)
		return rec.Code
	}
	for name, c := range map[string]struct {
		got, want int
	}{
		"app post":         {req("POST", "127.0.0.1:7790", "application/json", "http://127.0.0.1:7790"), 409},
		"localhost post":   {req("POST", "localhost:7790", "application/json", ""), 409},
		"text/plain post":  {req("POST", "127.0.0.1:7790", "text/plain", ""), 403},
		"cross-origin":     {req("POST", "127.0.0.1:7790", "application/json", "https://evil.example"), 403},
		"rebound host get": {req("GET", "evil.example:7790", "", ""), 403},
		"app get":          {req("GET", "127.0.0.1:7790", "", ""), 200},
	} {
		if c.got != c.want {
			t.Errorf("%s: %d, want %d", name, c.got, c.want)
		}
	}
}

func TestActRefusesSecondJobForSameCard(t *testing.T) {
	s := &server{root: t.TempDir(), slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}
	j := s.start("upload x", "x", "upload")
	if _, err := s.act(action{Do: "meme-upload", Key: "x"}); err == nil || !strings.Contains(err.Error(), "already") {
		t.Fatalf("second job on a busy card: %v", err)
	}
	s.finish(j, true)
	if _, err := s.act(action{Do: "meme-upload", Key: "x"}); err == nil || strings.Contains(err.Error(), "already") {
		t.Fatalf("after the job ended: %v", err)
	}
}

func TestBugFixes(t *testing.T) {
	root := t.TempDir()
	for _, d := range []string{storiesDir, scriptsDir, reviewDir, recordingsDir} {
		os.MkdirAll(filepath.Join(root, d), 0o755)
	}
	write := func(p, s string) { os.WriteFile(filepath.Join(root, p), []byte(s), 0o644) }
	write("content/reddit/stories/foo.md", "Foo\nbody")
	write("content/reddit/stories/foo-bar.md", "Foo bar\nbody")
	write("content/reddit/scripts/foo.md", "title: Why I hate C# so much\nhook: Issue #5 is bad\nvoice: male   # comment\n---\nbody")
	write("content/reddit/scripts/foo-bar.md", "title: Other\nsource: stories/foo-bar.md\n---\nbody")
	write("content/reddit/scripts/foo-bar-p2.md", "title: Other two\n---\nbody")

	rows := scan(root)
	byScript := map[string]Row{}
	for _, r := range rows {
		byScript[r.Script] = r
	}
	if r := byScript["foo.md"]; r.Stem != "foo" || r.Hook != "Issue #5 is bad" || r.ID != "why-i-hate-c-so-much" {
		t.Errorf("'#' handling: %+v", r) // the id matches Python's slugify of the full title
	}
	if byScript["foo-bar.md"].Stem != "foo-bar" || byScript["foo-bar-p2.md"].Stem != "foo-bar" {
		t.Errorf("foo claimed foo-bar's scripts: %+v", rows)
	}

	s := &server{root: root, slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}
	if _, err := s.act(action{Do: "posted", Key: "foo"}); err == nil {
		t.Error("posted ran on an unrendered story")
	}
	if plainID("all") == nil || plainID("") == nil || plainID("-x") == nil || plainID("foo") != nil {
		t.Error("plainID")
	}

	// a symlink out of the project isn't served; videos/.. isn't footage
	outside := filepath.Join(t.TempDir(), "secret.txt")
	os.WriteFile(outside, []byte("no"), 0o644)
	os.Symlink(outside, filepath.Join(root, reviewDir, "leak.mp4"))
	if s.safe("output/review/leak.mp4") != "" {
		t.Error("symlink escaped the project")
	}
	write("x.mp4", "")
	if _, err := s.act(action{Do: "scan", Key: "videos/../x.mp4"}); err == nil {
		t.Error("videos/../x.mp4 was accepted as footage")
	}
}

const testToken = "test-token-0123456789abcdef0123456789"

// asApp sends every request the way Storydesk.app does: with the app token.
func asApp(h http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		r.Header.Set("X-Storydesk-Token", testToken)
		h.ServeHTTP(w, r)
	})
}

func TestAppOnly(t *testing.T) {
	root := t.TempDir()
	os.MkdirAll(filepath.Join(root, reviewDir), 0o755)
	os.WriteFile(filepath.Join(root, reviewDir, "x.jpg"), []byte("jpg"), 0o644)
	h := (&server{root: root, slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}).handler()
	get := func(url string, set func(*http.Request)) int {
		r := httptest.NewRequest("GET", url, nil)
		if set != nil {
			set(r)
		}
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, r)
		return rec.Code
	}
	for _, path := range []string{"/", "/api/board", "/file/output/review/x.jpg"} {
		if c := get("http://127.0.0.1:7790"+path, nil); c != 403 { // a browser
			t.Errorf("browser %s: %d, want 403", path, c)
		}
	}
	if c := get("http://127.0.0.1:7790/api/board", func(r *http.Request) { r.AddCookie(&http.Cookie{Name: "storydesk", Value: testToken}) }); c != 200 {
		t.Errorf("app cookie: %d", c)
	}
	if c := get("http://127.0.0.1:7790/file/output/review/x.jpg?t="+testToken, nil); c != 200 {
		t.Errorf("media ?t=: %d", c)
	}
	if c := get("http://127.0.0.1:7790/api/board?t=wrong", nil); c != 403 {
		t.Errorf("wrong token: %d", c)
	}
}

func TestMemeDelete(t *testing.T) {
	root := t.TempDir()
	for _, d := range []string{memesDir, reviewDir, recordingsDir} {
		os.MkdirAll(filepath.Join(root, d), 0o755)
	}
	os.WriteFile(filepath.Join(root, memesDir, "bad-clip.md"), []byte("clip: content/gta/recordings/x.mp4\nstart: 0\nend: 8\n---\n"), 0o644)
	os.WriteFile(filepath.Join(root, reviewDir, "bad-clip.mp4"), []byte("x"), 0o644)
	os.WriteFile(filepath.Join(root, reviewDir, "bad-clip.jpg"), []byte("x"), 0o644)
	os.WriteFile(filepath.Join(root, reviewDir, "bad-clip.txt"), []byte("x"), 0o644)
	os.WriteFile(filepath.Join(root, "posted.txt"), []byte("bad-clip\nother-clip\n"), 0o644)

	s := &server{root: root, slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}
	if _, err := s.act(action{Do: "meme-delete", Key: "bad-clip"}); err != nil {
		t.Fatal(err)
	}
	for _, p := range []string{"content/gta/unsorted/bad-clip.md", "output/review/bad-clip.mp4", "output/review/bad-clip.jpg", "output/review/bad-clip.txt"} {
		if _, err := os.Stat(filepath.Join(root, p)); !os.IsNotExist(err) {
			t.Errorf("%s should be gone, err=%v", p, err)
		}
	}
	b, _ := os.ReadFile(filepath.Join(root, "posted.txt"))
	if strings.Contains(string(b), "bad-clip") || !strings.Contains(string(b), "other-clip") {
		t.Errorf("posted.txt = %q", b)
	}
	if _, err := s.act(action{Do: "meme-delete", Key: "bad-clip"}); err == nil {
		t.Error("deleting a gone meme should error, not silently no-op")
	}
}

func TestWriteFlagsCleansAndSorts(t *testing.T) {
	root := t.TempDir()
	bad, good := 5.0, 30.0
	if err := writeFlags(root, "rec", []Flag{{T: 20, End: &good, Note: " flip "}, {T: 10, End: &bad}, {T: -1}}); err != nil {
		t.Fatal(err)
	}
	got := readFlags(root, "rec")
	if len(got) != 2 || got[0].T != 10 || got[0].End != nil || got[1].Note != "flip" || *got[1].End != 30 {
		t.Fatalf("flags = %+v", got)
	}
}

// stubStorypipePython installs a fake .venv/bin/python that records provenance calls and,
// when flagWindow is non-empty, answers flag-window with that JSON array.
func stubStorypipePython(t *testing.T, root, flagWindow string) string {
	t.Helper()
	bin := filepath.Join(root, ".venv", "bin")
	if err := os.MkdirAll(bin, 0o755); err != nil {
		t.Fatal(err)
	}
	logPath := filepath.Join(root, "provenance.log")
	script := "#!/bin/sh\n"
	if flagWindow != "" {
		script += fmt.Sprintf(`[ "$3" = flag-window ] && { echo '%s'; exit 0; }`+"\n", flagWindow)
	}
	script += `[ "$3" = provenance ] && { echo "$@" >> "` + logPath + `"; echo "provenance: $4 -> $5"; exit 0; }` + "\n"
	script += "exit 1\n"
	if err := os.WriteFile(filepath.Join(bin, "python"), []byte(script), 0o755); err != nil {
		t.Fatal(err)
	}
	return logPath
}

func TestMemeMakeKeepsSelectedMoment(t *testing.T) {
	root := t.TempDir()
	clip := "content/gta/recordings/test.mp4"
	path := filepath.Join(root, clip)
	os.MkdirAll(filepath.Dir(path), 0o755)
	os.WriteFile(path, []byte("recording"), 0o644)
	logPath := stubStorypipePython(t, root, "")
	s := &server{root: root, durs: map[string]float64{fmt.Sprintf("%s@%d", path, mtime(path)): 100}}
	if _, err := s.act(action{Do: "meme-make", Key: clip, Text: `{"t":60,"end":96,"pad":true}`}); err != nil {
		t.Fatal(err)
	}
	got := scanMemes(root)
	if len(got) != 1 || got[0].Start != "60.00" || got[0].End != "96.00" {
		t.Fatalf("expected the selected range, got %+v", got)
	}
	b, _ := os.ReadFile(logPath)
	if !strings.Contains(string(b), "provenance") || !strings.Contains(string(b), "hand") {
		t.Fatalf("expected hand provenance, got %q", b)
	}
}

func TestMemeMakeFromFlag(t *testing.T) {
	root := t.TempDir()
	os.MkdirAll(filepath.Join(root, recordingsDir), 0o755)
	os.MkdirAll(filepath.Join(root, memesDir), 0o755)
	os.WriteFile(filepath.Join(root, recordingsDir, "test.mp4"), []byte("x"), 0o644)
	logPath := stubStorypipePython(t, root, "")
	// an sfx flag inside the chosen range (should fold into a beat line, offset from the clip's start)
	// and the triggering flag itself, at 20-28, with a "punchy" preset.
	writeFlags(root, "test", []Flag{{T: 22, Note: "sfx: vine-boom.mp3"}, {T: 20, End: f64(28), Note: "nice crash", Preset: "punchy"}})

	s := &server{root: root, slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}
	msg, err := s.act(action{Do: "meme-make", Key: "content/gta/recordings/test.mp4",
		Text: `{"t":20,"end":28,"note":"nice crash","preset":"punchy","size":80}`})
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(msg, "made ") {
		t.Fatalf("message = %q", msg)
	}
	matches, _ := filepath.Glob(filepath.Join(root, memesDir, "*.md"))
	if len(matches) != 1 {
		t.Fatalf("expected one meme file, got %v", matches)
	}
	b, _ := os.ReadFile(matches[0])
	body := string(b)
	for _, want := range []string{"cc: punchy", "clip: content/gta/recordings/test.mp4", "start: 20.00", "end: 28.00",
		"caption: nice crash", "size: 80", "2.00 | sfx: vine-boom.mp3"} {
		if !strings.Contains(body, want) {
			t.Errorf("missing %q in:\n%s", want, body)
		}
	}
	drafts := scanMemes(root)
	if len(drafts) != 1 || drafts[0].Status != "new" || len(s.jobs) != 0 {
		t.Fatalf("expected an unrendered draft and no render job, got %+v", drafts)
	}
	prov, _ := os.ReadFile(logPath)
	if !strings.Contains(string(prov), drafts[0].ID) || !strings.Contains(string(prov), "hand") {
		t.Fatalf("expected provenance for %s, got %q", drafts[0].ID, prov)
	}
	edited := strings.Replace(body, "caption: nice crash", "caption: edited", 1)
	if _, err := s.act(action{Do: "meme-save", Key: drafts[0].ID, Text: edited}); err != nil {
		t.Fatal(err)
	}
	drafts = scanMemes(root)
	if drafts[0].Caption != "edited" || drafts[0].Draft != edited {
		t.Fatalf("draft edit did not round trip: %+v", drafts[0])
	}
}

func f64(v float64) *float64 { return &v }

func TestMemeMakeNoEndUsesReviewedFlagRange(t *testing.T) {
	root := t.TempDir()
	os.MkdirAll(filepath.Join(root, recordingsDir), 0o755)
	os.WriteFile(filepath.Join(root, recordingsDir, "test.mp4"), []byte("x"), 0o644)
	stubStorypipePython(t, root, "[75,105]")
	s := &server{root: root}
	if _, err := s.act(action{Do: "meme-make", Key: "content/gta/recordings/test.mp4", Text: `{"t":120,"note":"crash"}`}); err != nil {
		t.Fatal(err)
	}
	got := scanMemes(root)
	if len(got) != 1 || got[0].Start != "75.00" || got[0].End != "105.00" {
		t.Fatalf("expected the located event before the flag, got %+v", got)
	}
}

func TestWriteFlagsRoundTripsPreset(t *testing.T) {
	root := t.TempDir()
	if err := writeFlags(root, "rec", []Flag{{T: 5, Note: "needs grading", Preset: "warm"}, {T: 9, Note: "fine"},
		{T: 12, Preset: "not-a-real-preset"}}); err != nil {
		t.Fatal(err)
	}
	got := readFlags(root, "rec")
	if len(got) != 3 || got[0].Preset != "warm" || got[1].Preset != "" || got[2].Preset != "" {
		t.Fatalf("flags = %+v", got) // an unknown preset name gets dropped, not saved as-is
	}
	b, err := os.ReadFile(flagsFileFor(root, "rec"))
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(b), `"preset": "warm"`) {
		t.Fatalf("expected preset:warm in saved JSON, got %s", b)
	}
}

func TestFlagMigratesLegacyCCBool(t *testing.T) {
	root := t.TempDir()
	os.MkdirAll(filepath.Join(root, "work", "flags"), 0o755)
	os.WriteFile(flagsFileFor(root, "rec"), []byte(`[{"t":5,"end":null,"note":"old flag","cc":true},{"t":9,"cc":false}]`), 0o644)
	got := readFlags(root, "rec")
	if len(got) != 2 || got[0].Preset != "natural" || got[1].Preset != "" {
		t.Fatalf("flags = %+v", got)
	}
}

// TestCCPresetsMatchPython guards the "the preview you saw is what gets published" guarantee: Go's
// CCPresets (cc-preview) and storypipe/meme.py's CC_PRESETS (the final render) are two independently
// maintained tables that must stay byte-identical, with nothing else enforcing that.
func TestCCPresetsMatchPython(t *testing.T) {
	root, err := filepath.Abs("..")
	if err != nil {
		t.Fatal(err)
	}
	py := filepath.Join(root, ".venv", "bin", "python")
	if _, err := os.Stat(py); err != nil {
		t.Skip("no .venv; run from a checkout with storypipe's venv set up")
	}
	cmd := exec.Command(py, "-c", "import sys; sys.path.insert(0, '.'); import json; from storypipe import meme; print(json.dumps(meme.CC_PRESETS))")
	cmd.Dir = root
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("python failed: %v: %s", err, out)
	}
	var pyPresets map[string]string
	if err := json.Unmarshal(out, &pyPresets); err != nil {
		t.Fatalf("bad python output: %s", out)
	}
	if len(pyPresets) != len(CCPresets) {
		t.Fatalf("Go has %d presets, Python has %d: %v vs %v", len(CCPresets), len(pyPresets), CCPresets, pyPresets)
	}
	for name, goFilter := range CCPresets {
		if pyPresets[name] != goFilter {
			t.Errorf("preset %q drifted: Go=%q Python=%q", name, goFilter, pyPresets[name])
		}
	}
}

func TestCCPreview(t *testing.T) {
	if _, err := exec.LookPath("ffmpeg"); err != nil {
		t.Skip("ffmpeg not installed")
	}
	root := t.TempDir()
	os.MkdirAll(filepath.Join(root, recordingsDir), 0o755)
	src := filepath.Join(root, recordingsDir, "test.mp4")
	gen := exec.Command("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=10",
		"-pix_fmt", "yuv420p", src)
	if out, err := gen.CombinedOutput(); err != nil {
		t.Skipf("couldn't make a test video: %v: %s", err, out)
	}

	s := &server{root: root, slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}
	msg, err := s.act(action{Do: "cc-preview", Key: "content/gta/recordings/test.mp4", Text: `{"t":0,"end":1,"preset":"punchy"}`})
	if err != nil {
		t.Fatal(err)
	}
	var out struct{ Original, Corrected string }
	if err := json.Unmarshal([]byte(msg), &out); err != nil {
		t.Fatalf("message not JSON: %q (%v)", msg, err)
	}
	for _, p := range []string{out.Original, out.Corrected} {
		if p == "" || mtime(filepath.Join(root, p)) == 0 {
			t.Errorf("missing preview file %q", p)
		}
	}
	if _, err := s.act(action{Do: "cc-preview", Key: "content/gta/recordings/test.mp4", Text: `{"t":0,"end":1,"preset":"ultra"}`}); err != nil {
		t.Fatal(err)
	}
	if _, err := s.act(action{Do: "cc-preview", Key: "content/gta/recordings/test.mp4", Text: `{"t":0,"end":1,"preset":"nope"}`}); err == nil {
		t.Error("unknown preset should error")
	}
}

func TestInstantToolsWorkWhileRecordingHasAJob(t *testing.T) {
	root := t.TempDir()
	os.MkdirAll(filepath.Join(root, recordingsDir), 0o755)
	os.WriteFile(filepath.Join(root, recordingsDir, "test.mp4"), []byte("x"), 0o644)
	stubStorypipePython(t, root, "")
	s := &server{root: root, slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}
	s.start("agent memes: test.mp4", "content/gta/recordings/test.mp4", "automemes")
	_, err := s.act(action{Do: "meme-make", Key: "content/gta/recordings/test.mp4", Text: `{"t":20,"end":28}`})
	if err != nil {
		t.Fatalf("meme-make blocked by the recording's automemes job: %v", err)
	}
}

func TestJobWithHugeOutputLineStillFinishes(t *testing.T) {
	root := t.TempDir()
	os.MkdirAll(filepath.Join(root, ".venv", "bin"), 0o755)
	script := "#!/bin/sh\nhead -c 2000000 /dev/zero | tr '\\\\0' x\necho\necho done\n"
	os.WriteFile(filepath.Join(root, ".venv", "bin", "python"), []byte(script), 0o755)
	s := &server{root: root, slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}
	j := s.storypipe("huge", "k", "batch")
	deadline := time.Now().Add(10 * time.Second)
	for s.keyBusy("k") {
		if time.Now().After(deadline) {
			t.Fatal("job with a >1MB output line never finished")
		}
		time.Sleep(20 * time.Millisecond)
	}
	if !j.OK {
		t.Fatalf("job failed: %v", j.Lines)
	}
}

// fakePipeline makes a project whose .venv/bin/python fakes `llm-env` (pointing at a fake claude that prints
// claudeOut) and `make --text <script>` (rendering <secs> seconds into output/review/<id>.mp4).
func fakePipeline(t *testing.T, script, claudeOut string, secs ...string) (string, *server) {
	root := t.TempDir()
	for _, d := range []string{".venv/bin", storiesDir, scriptsDir, reviewDir, "work"} {
		os.MkdirAll(filepath.Join(root, d), 0o755)
	}
	os.WriteFile(filepath.Join(root, storiesDir, "s.md"), []byte("Title\nA story body.\n"), 0o644)
	os.WriteFile(filepath.Join(root, scriptsDir, "s.md"), []byte(script), 0o644)
	os.WriteFile(filepath.Join(root, "claude-out.txt"), []byte(claudeOut), 0o644)
	os.WriteFile(filepath.Join(root, "fakeclaude"), []byte("#!/bin/sh\ncat \"$(dirname \"$0\")/claude-out.txt\"\n"), 0o755)
	os.WriteFile(filepath.Join(root, "secs.txt"), []byte(strings.Join(secs, "\n")+"\n"), 0o644)
	py := `#!/bin/sh
cd "$(dirname "$0")/../.."
[ "$3" = llm-env ] && { printf '{"cli":"%s/fakeclaude","args":[],"set":{},"unset":[]}' "$PWD"; exit 0; }
[ "$3" = make ] || exit 1
id=$(sed -n 's/^id: *//p' "$5"); secs=$(head -1 secs.txt); sed '1d' secs.txt >secs.tmp && mv secs.tmp secs.txt
mkdir -p "work/$id"; echo "{\"duration\": $secs}" > "work/$id/words.json"; echo v > "output/review/$id.mp4"
echo "rendered $id"
`
	os.WriteFile(filepath.Join(root, ".venv/bin/python"), []byte(py), 0o755)
	os.WriteFile(filepath.Join(root, reviewDir, "t1.mp4"), []byte("old"), 0o644)
	os.Chtimes(filepath.Join(root, reviewDir, "t1.mp4"), time.Now().Add(time.Hour), time.Now().Add(time.Hour))
	return root, &server{root: root, slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}
}

func waitJob(t *testing.T, s *server, key string) *Job {
	deadline := time.Now().Add(20 * time.Second)
	for s.keyBusy(key) {
		if time.Now().After(deadline) {
			t.Fatal("job never finished")
		}
		time.Sleep(20 * time.Millisecond)
	}
	return s.jobs[len(s.jobs)-1]
}

func TestStatsRefreshesStaleReportOnce(t *testing.T) {
	root := t.TempDir()
	bin := filepath.Join(root, ".venv", "bin")
	if err := os.MkdirAll(bin, 0o755); err != nil {
		t.Fatal(err)
	}
	py := `#!/bin/sh
[ "$3" = stats ] || exit 1
case "$4" in
  --json) echo '{"rows":[{"item_id":"short"}],"last_pulled":"2020-01-01T00:00:00Z"}';;
  pull) echo pull >> pulls;;
  *) exit 1;;
esac
`
	if err := os.WriteFile(filepath.Join(bin, "python"), []byte(py), 0o755); err != nil {
		t.Fatal(err)
	}
	s := &server{root: root}
	msg, err := s.act(action{Do: "stats"})
	if err != nil || !strings.Contains(msg, `"item_id":"short"`) {
		t.Fatalf("stats report = %q, %v", msg, err)
	}
	if j := waitJob(t, s, "youtube-stats"); !j.OK {
		t.Fatalf("refresh failed: %v", j.Lines)
	}
	if _, err := s.act(action{Do: "stats"}); err != nil {
		t.Fatal(err)
	}
	if pulls, err := os.ReadFile(filepath.Join(root, "pulls")); string(pulls) != "pull\n" || err != nil {
		t.Fatalf("expected one refresh, got %q, %v", pulls, err)
	}
}

func TestStatsEnterRunsPython(t *testing.T) {
	root := t.TempDir()
	bin := filepath.Join(root, ".venv", "bin")
	if err := os.MkdirAll(bin, 0o755); err != nil {
		t.Fatal(err)
	}
	py := `#!/bin/sh
[ "$3" = stats ] && [ "$4" = enter ] || exit 1
echo "$@" > entered
echo stored
`
	if err := os.WriteFile(filepath.Join(bin, "python"), []byte(py), 0o755); err != nil {
		t.Fatal(err)
	}
	s := &server{root: root}
	msg, err := s.act(action{Do: "stats-enter", Text: `{"item_id":"clip","platform":"instagram","views":12}`})
	if err != nil || msg != "stored" {
		t.Fatalf("stats enter = %q, %v", msg, err)
	}
	got, err := os.ReadFile(filepath.Join(root, "entered"))
	if err != nil || !strings.Contains(string(got), "--item clip") || !strings.Contains(string(got), "--platform instagram") {
		t.Fatalf("python args = %q, %v", got, err)
	}
}

func TestStatsShowsPythonError(t *testing.T) {
	root := t.TempDir()
	bin := filepath.Join(root, ".venv", "bin")
	if err := os.MkdirAll(bin, 0o755); err != nil {
		t.Fatal(err)
	}
	py := "#!/bin/sh\necho 'sqlite3.DatabaseError: malformed database' >&2\nexit 1\n"
	if err := os.WriteFile(filepath.Join(bin, "python"), []byte(py), 0o755); err != nil {
		t.Fatal(err)
	}
	s := &server{root: root}
	if _, err := s.act(action{Do: "stats"}); err == nil || !strings.Contains(err.Error(), "malformed database") {
		t.Fatalf("expected Python diagnostic, got %v", err)
	}
}

func TestReviseARenderedStoryRendersItBackIntoReview(t *testing.T) {
	words := strings.Repeat("word ", 260)
	old := "title: T\nhook: Old hook here.\nid: t1\nsource: " + storiesDir + "/s.md\n---\n" + words + "\n\nWould you?\n"
	revised := "title: T\nhook: New punchier hook.\nid: t1\nsource: " + storiesDir + "/s.md\n---\n" + words + "\n\nWould you?"
	root, s := fakePipeline(t, old, revised, "90", "58") // first render too long, second in range
	msg, err := s.act(action{Do: "revise", Key: "s", Text: "punchier hook"})
	if err != nil || !strings.Contains(msg, "re-render") {
		t.Fatalf("revise on a rendered story: %q %v", msg, err)
	}
	j := waitJob(t, s, "s")
	if !j.OK {
		t.Fatalf("job failed: %v", j.Lines)
	}
	b, _ := os.ReadFile(filepath.Join(root, scriptsDir, "s.md"))
	if !strings.Contains(string(b), "New punchier hook") {
		t.Errorf("script not revised:\n%s", b)
	}
	if v, _ := os.ReadFile(filepath.Join(root, reviewDir, "t1.mp4")); string(v) != "v\n" {
		t.Errorf("review video not replaced: %q", v)
	}
	if last := j.Lines[len(j.Lines)-1]; !strings.Contains(last, "58.0s, back in review") {
		t.Errorf("last line = %q, lines %v", last, j.Lines)
	}
}

func TestRerenderAHandEditNeverRewritesIt(t *testing.T) {
	script := "title: T\nhook: My own words.\nid: t1\n---\nshort\n"
	root, s := fakePipeline(t, script, "title: SHOULD NOT BE USED", "20")
	os.Chtimes(filepath.Join(root, scriptsDir, "s.md"), time.Now().Add(2*time.Hour), time.Now().Add(2*time.Hour)) // stale
	if _, err := s.act(action{Do: "rerender", Key: "s"}); err != nil {
		t.Fatal(err)
	}
	j := waitJob(t, s, "s")
	b, _ := os.ReadFile(filepath.Join(root, scriptsDir, "s.md"))
	if !j.OK || string(b) != script {
		t.Fatalf("ok=%v script=%q lines=%v", j.OK, b, j.Lines)
	}
}

func TestMemeDeleteLogsSkipForRanker(t *testing.T) {
	root := t.TempDir()
	os.MkdirAll(filepath.Join(root, memesDir), 0o755)
	os.WriteFile(filepath.Join(root, memesDir, "meh.md"), []byte("clip: content/gta/recordings/x.mp4\nstart: 1:00\nend: 1:12.5\ncaption: me when\n---\n"), 0o644)
	os.WriteFile(filepath.Join(root, memesDir, "comp.md"), []byte("clip: work/compile/a.mp4\nstart: 0\nend: 8\n---\n"), 0o644)
	os.WriteFile(filepath.Join(root, memesDir, "undone.md"), []byte("clip: content/gta/recordings/x.mp4\nstart: 30\nend: 38\n---\n"), 0o644)
	s := &server{root: root, slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}
	for _, id := range []string{"meh", "comp"} {
		if _, err := s.act(action{Do: "meme-delete", Key: id}); err != nil {
			t.Fatal(err)
		}
	}
	// Undo right after "Add to Edit" takes the draft back; it isn't an opinion about the moment.
	if _, err := s.act(action{Do: "meme-delete", Key: "undone", Text: "undo"}); err != nil {
		t.Fatal(err)
	}
	b, err := os.ReadFile(filepath.Join(root, rankEventsFile))
	if err != nil {
		t.Fatal(err)
	}
	lines := strings.Split(strings.TrimSpace(string(b)), "\n")
	var ev RankEvent
	if len(lines) != 1 || json.Unmarshal([]byte(lines[0]), &ev) != nil {
		t.Fatalf("want one event (compiled and undone clips don't count), got %q", b)
	}
	if ev.Event != "meme-delete" || ev.Video != "content/gta/recordings/x.mp4" || ev.T != 60 || ev.End == nil || *ev.End != 72.5 || ev.Label != 0 || ev.Note != "me when" {
		t.Fatalf("event = %+v", ev)
	}
}

func TestRankLabel(t *testing.T) {
	root := t.TempDir()
	os.MkdirAll(filepath.Join(root, recordingsDir), 0o755)
	os.WriteFile(filepath.Join(root, recordingsDir, "rec.mp4"), []byte("x"), 0o644)
	s := &server{root: root, slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}
	msg, err := s.act(action{Do: "rank-label", Key: "content/gta/recordings/rec.mp4", Text: `{"t":12.5,"label":1}`})
	if err != nil || msg != "kept for the ranker" {
		t.Fatalf("msg=%q err=%v", msg, err)
	}
	if _, err := s.act(action{Do: "rank-label", Key: "content/gta/recordings/rec.mp4", Text: `{"t":3,"label":2}`}); err == nil {
		t.Error("label 2 should be rejected")
	}
	if _, err := s.act(action{Do: "rank-label", Key: "content/gta/recordings/../x.mp4", Text: `{"t":3,"label":0}`}); err == nil {
		t.Error("paths outside the recordings should be rejected")
	}
	b, _ := os.ReadFile(filepath.Join(root, rankEventsFile))
	if !strings.Contains(string(b), `"event":"label","video":"content/gta/recordings/rec.mp4","t":12.5,"label":1`) {
		t.Fatalf("events = %s", b)
	}
}

func TestAutomemesScoreFloor(t *testing.T) {
	root := t.TempDir()
	projectFixture(t, root)
	os.MkdirAll(filepath.Join(root, ".venv", "bin"), 0o755)

	os.WriteFile(filepath.Join(root, ".venv", "bin", "python"), []byte("#!/bin/sh\nprintf '%s\n' \"$@\" > argv.txt\n"), 0o755)
	s := &server{root: root, slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}
	tooHigh := 101
	if _, err := s.act(action{Do: "automemes", Key: testVideo, MinScore: &tooHigh}); err == nil || !strings.Contains(err.Error(), "0 to 100") {
		t.Fatalf("101 should be rejected, err=%v jobs=%d", err, len(s.jobs))
	}
	if len(s.jobs) != 0 {
		t.Fatal("an invalid score started a job")
	}
	zero := 0
	msg, err := s.act(action{Do: "automemes", Key: testVideo, MinScore: &zero})
	if err != nil || !strings.Contains(msg, "score 0 or higher") {
		t.Fatalf("msg=%q err=%v", msg, err)
	}
	deadline := time.Now().Add(5 * time.Second)
	for s.keyBusy(testVideo) {
		if time.Now().After(deadline) {
			t.Fatal("automemes job never finished")
		}
		time.Sleep(20 * time.Millisecond)
	}
	b, err := os.ReadFile(filepath.Join(root, "argv.txt"))
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(b), "--min-score\n0\n") || !strings.Contains(string(b), "--drafts-only\n") {
		t.Fatalf("argv = %q", b)
	}
}

func TestYouTubeActionsRejectUnknownAccounts(t *testing.T) {
	s := &server{root: t.TempDir(), slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}
	for _, do := range []string{"youtube-status", "youtube-login"} {
		for _, acct := range []string{"../x", "STORIES", "tiktok"} {
			if _, err := s.act(action{Do: do, Text: acct}); err == nil || !strings.Contains(err.Error(), "unknown YouTube account") {
				t.Errorf("%s %q: %v", do, acct, err)
			}
		}
	}
	if _, err := s.act(action{Do: "youtube-login", Text: ""}); err == nil {
		t.Error("youtube-login with no account should fail")
	}
}

func TestYouTubeLoginRefusesSecondSignIn(t *testing.T) {
	s := &server{root: t.TempDir(), slots: make(chan struct{}, 3), durs: map[string]float64{}, token: testToken}
	j := s.start("youtube sign-in gta", "youtube-gta", "youtube-login")
	defer s.finish(j, true)
	if _, err := s.act(action{Do: "youtube-login", Text: "gta"}); err == nil || !strings.Contains(err.Error(), "already") {
		t.Fatalf("second sign-in: %v", err)
	}
}

func projectPipeline(t *testing.T) (string, *server) {
	t.Helper()
	root, s := fakePipeline(t, "", "")
	if err := os.WriteFile(filepath.Join(root, ".venv/bin/python"), []byte("#!/bin/sh\nprintf '%s\\n' \"$@\" > argv.txt\necho progress\necho result\n"), 0755); err != nil {
		t.Fatal(err)
	}
	os.MkdirAll(filepath.Join(root, recordingsDir), 0755)
	os.WriteFile(filepath.Join(root, recordingsDir, "new.mov"), []byte("recording"), 0644)
	return root, s
}

func TestProjectNewRunsPython(t *testing.T) {
	root, s := projectPipeline(t)
	projectFixture(t, root)
	for _, tc := range []struct {
		a    action
		argv string
	}{
		{action{Do: "project-new", File: recordingsDir + "/new.mov", Text: "night drive"}, "new\n" + recordingsDir + "/new.mov\n--name\nnight drive"},
		{action{Do: "project-new", File: recordingsDir + "/new.mov"}, "new\n" + recordingsDir + "/new.mov"},
		{action{Do: "project-rename", Key: "x", Text: "night drive"}, "rename\nx\nnight drive"},
		{action{Do: "project-archive", Key: "x"}, "archive\nx"},
		{action{Do: "project-unarchive", Key: "x"}, "unarchive\nx"},
		{action{Do: "project-delete", Key: "x"}, "delete\nx"},
	} {
		msg, err := s.act(tc.a)
		b, _ := os.ReadFile(filepath.Join(root, "argv.txt"))
		if err != nil || msg != "result" || string(b) != "-m\nstorypipe\nproject\n"+tc.argv+"\n" {
			t.Fatalf("%+v: msg=%q err=%v argv=%q", tc.a, msg, err, b)
		}
	}
	for _, kind := range []string{"scan", "automemes", "cuts"} {
		j := s.start(kind, recordingsDir+"/new.mov", kind)
		if _, err := s.act(action{Do: "project-new", File: j.Key}); err == nil {
			t.Fatal("moved a busy file")
		}
		s.finish(j, true)
	}
	if _, err := s.act(action{Do: "project-new", File: reviewDir + "/t1.mp4"}); err == nil {
		t.Fatal("moved a render")
	}
	for _, key := range []string{"x", projectsDir + "/x/memes/a.md"} {
		j := s.start("busy", key, "memes")
		if _, err := s.act(action{Do: "project-delete", Key: "x"}); err == nil {
			t.Fatalf("deleted a project with a running job on %s", key)
		}
		s.finish(j, true)
	}
	if _, err := s.act(action{Do: "project-delete", Key: "../x"}); err == nil {
		t.Fatal("deleted outside projects")
	}
}

func TestScanOutsideProjectRefused(t *testing.T) {
	_, s := projectPipeline(t)
	for _, do := range []string{"scan", "cuts", "automemes", "cuts-flags", "automemes-flags", "find-clips", "find", "flag-edit"} {
		if _, err := s.act(action{Do: do, Key: recordingsDir + "/new.mov", Text: "jump"}); err == nil || err.Error() != "Start a project for this recording first" {
			t.Fatalf("%s: %v", do, err)
		}
	}
}

func TestFlagEditStartsRecordedProjectJob(t *testing.T) {
	root, s := projectPipeline(t)
	projectFixture(t, root)
	a := action{Do: "flag-edit", Key: testVideo, Notes: "- Make F1 a ten-second timelapse\nThen cut to F2"}
	if _, err := s.act(a); err == nil || !strings.Contains(err.Error(), "flags") {
		t.Fatalf("accepted a recording without flags: %v", err)
	}
	if err := writeFlags(root, filepath.Join(root, testVideo), []Flag{{T: 1}, {T: 5}}); err != nil {
		t.Fatal(err)
	}
	if _, err := s.act(a); err != nil {
		t.Fatal(err)
	}
	if j := waitJob(t, s, testVideo); !j.OK || j.Kind != "flag-edit" {
		t.Fatalf("%+v", j)
	}
	b, _ := os.ReadFile(filepath.Join(root, "argv.txt"))
	if want := "-m\nstorypipe\nflag-edit\n" + testVideo + "\n--notes=" + a.Notes + "\n"; string(b) != want {
		t.Fatalf("got %q, want %q", b, want)
	}
}

func TestScanInsideProjectStarts(t *testing.T) {
	root, s := projectPipeline(t)
	projectFixture(t, root)
	if _, err := s.act(action{Do: "scan", Key: testVideo}); err != nil {
		t.Fatal(err)
	}
	if j := waitJob(t, s, testVideo); !j.OK || j.Kind != "scan" {
		t.Fatalf("%+v", j)
	}
	b, _ := os.ReadFile(filepath.Join(root, "argv.txt"))
	if string(b) != "-m\nstorypipe\nscan\n"+testVideo+"\n" {
		t.Fatalf("%q", b)
	}
}

func waitKind(t *testing.T, s *server, kind string) {
	t.Helper()
	deadline := time.Now().Add(20 * time.Second)
	for s.busy(kind) {
		if time.Now().After(deadline) {
			t.Fatal("job never finished")
		}
		time.Sleep(20 * time.Millisecond)
	}
}

func TestRenderMemesRequiresProject(t *testing.T) {
	root, s := projectPipeline(t)
	dir := projectFixture(t, root)
	if err := os.Rename(dir, filepath.Join(root, projectsDir, "--force")); err != nil {
		t.Fatal(err)
	}
	for _, key := range []string{"", ":unsorted", "missing", "../x", "--force"} {
		if _, err := s.act(action{Do: "memes", Key: key}); err == nil {
			waitKind(t, s, "memes")
			t.Fatalf("accepted render without a valid project: %q", key)
		}
	}
	if len(s.jobs) != 0 {
		t.Fatal("invalid project queued a render")
	}
}

func TestRenderOneProjectPassesItsSlug(t *testing.T) {
	root, s := projectPipeline(t)
	projectFixture(t, root)
	if _, err := s.act(action{Do: "memes", Key: filepath.Base(testFolder)}); err != nil {
		t.Fatal(err)
	}
	waitKind(t, s, "memes")
	b, _ := os.ReadFile(filepath.Join(root, "argv.txt"))
	if string(b) != "-m\nstorypipe\nmemes\n"+filepath.Base(testFolder)+"\n" {
		t.Fatalf("%q", b)
	}
	if s.jobs[0].Key != filepath.Base(testFolder) {
		t.Fatalf("render job has project key %q", s.jobs[0].Key)
	}
}

func TestPostAllInProjectPostsOnlyItsRenderedMemes(t *testing.T) {
	root, s := projectPipeline(t)
	dir := projectFixture(t, root)
	os.MkdirAll(filepath.Join(root, memesDir), 0755)
	for path, id := range map[string]string{filepath.Join(dir, "memes", "mine.md"): "mine", filepath.Join(dir, "memes", "draft.md"): "",
		filepath.Join(root, memesDir, "legacy.md"): "legacy"} {
		os.WriteFile(path, []byte("clip: "+testVideo+"\nstart: 0\nend: 8\n---\n"), 0644)
		if id != "" {
			os.WriteFile(filepath.Join(root, reviewDir, id+".mp4"), []byte("v"), 0644)
			os.Chtimes(filepath.Join(root, reviewDir, id+".mp4"), time.Now().Add(time.Hour), time.Now().Add(time.Hour))
		}
	}
	if _, err := s.act(action{Do: "posted-all", Key: filepath.Base(testFolder)}); err != nil {
		t.Fatal(err)
	}
	waitKind(t, s, "posted")
	b, _ := os.ReadFile(filepath.Join(root, "argv.txt"))
	if string(b) != "-m\nstorypipe\nposted\nmine\n" {
		t.Fatalf("%q", b)
	}
}

func TestBoardGivesNewFootageItsLength(t *testing.T) {
	root, s := projectPipeline(t)
	p := filepath.Join(root, recordingsDir, "new.mov")
	s.durs[fmt.Sprintf("%s@%d", p, mtime(p))] = 452
	for _, ft := range s.board()["footage"].([]Footage) {
		if ft.Project == "" && ft.Duration != 452 {
			t.Fatalf("%+v", ft)
		}
	}
}

// TestPythonSoundAppearsInMusicPicker feeds a real `storypipe sound` import (download stubbed with a
// generated tone) through scanMusic, so the picker's name/drop/length match what meme.py will read.
func TestPythonSoundAppearsInMusicPicker(t *testing.T) {
	project, err := filepath.Abs("..")
	if err != nil {
		t.Fatal(err)
	}
	py := filepath.Join(project, ".venv", "bin", "python")
	if _, err := os.Stat(py); err != nil {
		t.Skip("no storypipe virtual environment")
	}
	root := t.TempDir()
	cmd := exec.Command(py, "-c", `
import subprocess
import sys
from pathlib import Path
from storypipe import meme, sound

root = Path(sys.argv[1])
sound.ROOT = root
def download(url, dest):
    src = dest / "src.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=220:d=20", str(src)], check=True)
    return src, "Phonk Test Song"
sound.download = download
cfg = {"sounds": {"dir": sys.argv[2]}}
sound.fetch(cfg, "https://example.invalid/v", 4, 16, name="phonk-test", drop=9.5)
assert sound.info(cfg, "phonk-test")["drop"] == 5.5
`, root, musicDir)
	cmd.Dir = project
	if out, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("python sound import failed: %v: %s", err, out)
	}
	os.WriteFile(filepath.Join(root, musicDir, "orphan.m4a"), nil, 0o644) // no sidecar: meme.py would reject it
	got := scanMusic(root)
	want := MusicTrack{Name: "phonk-test", Title: "Phonk Test Song", File: musicDir + "/phonk-test.m4a", Drop: 5.5, Len: 12}
	if len(got) != 1 || got[0] != want {
		t.Fatalf("music = %+v, want [%+v]", got, want)
	}
}

func TestDialoguePreviewSendsDraftAndRecording(t *testing.T) {
	root, s := projectPipeline(t)
	projectFixture(t, root)
	py := "#!/bin/sh\nprintf '%s\\n' \"$@\" > argv.txt\ncat > stdin.txt\necho work/meme-preview/dialogue-abc.mp4\n"
	os.WriteFile(filepath.Join(root, ".venv/bin/python"), []byte(py), 0o755)
	draft := "start: 1\nend: 3\n---\n0.25 | M: What are you doing...\n"
	msg, err := s.act(action{Do: "meme-dialogue-preview", Key: testFolder + "/r.mov", Text: draft})
	argv, _ := os.ReadFile(filepath.Join(root, "argv.txt"))
	stdin, _ := os.ReadFile(filepath.Join(root, "stdin.txt"))
	if err != nil || msg != "work/meme-preview/dialogue-abc.mp4" || string(argv) != "-m\nstorypipe\nmeme-dialogue-preview\n"+testFolder+"/r.mov\n" || string(stdin) != draft {
		t.Fatalf("msg=%q err=%v argv=%q stdin=%q", msg, err, argv, stdin)
	}
	os.WriteFile(filepath.Join(root, ".venv/bin/python"), []byte("#!/bin/sh\necho 'F at 2s overlaps the previous line.' >&2\nexit 1\n"), 0o755)
	if _, err := s.act(action{Do: "meme-dialogue-preview", Key: testFolder + "/r.mov", Text: draft}); err == nil || err.Error() != "F at 2s overlaps the previous line." {
		t.Fatalf("python error not shown: %v", err)
	}
	if _, err := s.act(action{Do: "meme-dialogue-preview", Key: "config.yaml", Text: draft}); err == nil {
		t.Fatal("previewed a file that is not a recording")
	}
}

func TestInstallerStopsOnlyIdleServer(t *testing.T) {
	s := &server{root: t.TempDir(), token: testToken, stop: make(chan struct{})}
	h := s.handler()
	request := func(method, path, token string) int {
		rec := httptest.NewRecorder()
		r := httptest.NewRequest(method, "http://127.0.0.1:7790"+path, strings.NewReader("{}"))
		r.Header.Set("Content-Type", "application/json")
		r.Header.Set("X-Storydesk-Token", token)
		h.ServeHTTP(rec, r)
		return rec.Code
	}
	const stop = "/api/stop-if-idle"
	if request("POST", stop, "") != 403 || request("GET", stop, testToken) != 405 {
		t.Fatal("shutdown must require an authenticated POST")
	}
	// A concurrent action may be about to start a job, before it appears on the board.
	body, writer := io.Pipe()
	action := httptest.NewRequest("POST", "http://127.0.0.1:7790/api/act", body)
	action.Header.Set("Content-Type", "application/json")
	action.Header.Set("X-Storydesk-Token", testToken)
	finished := make(chan struct{})
	go func() {
		h.ServeHTTP(httptest.NewRecorder(), action)
		body.Close()
		close(finished)
	}()
	// Write returns once the handler has started reading this unfinished action.
	if _, err := writer.Write([]byte("{")); err != nil {
		t.Fatal(err)
	}
	code := request("POST", stop, testToken)
	writer.Close()
	<-finished
	if code != 409 {
		t.Fatalf("shutdown while admitting an action returned %d", code)
	}
	job := s.start("Busy", "clip", "scan")
	if code := request("POST", stop, testToken); code != 409 {
		t.Fatalf("busy shutdown returned %d", code)
	}
	s.finish(job, true)
	if code := request("POST", stop, testToken); code != 204 {
		t.Fatalf("idle shutdown returned %d", code)
	}
	select {
	case <-s.stop:
	default:
		t.Fatal("idle server did not signal shutdown")
	}
	if code := request("POST", "/api/act", testToken); code != 503 {
		t.Fatalf("accepted a new action during shutdown: %d", code)
	}
}

func TestCancelKillsRunningJob(t *testing.T) {
	root, s := fakePipeline(t, "", "")
	// sleep in a child, so the kill must reach the whole process group for the job to end
	if err := os.WriteFile(filepath.Join(root, ".venv/bin/python"), []byte("#!/bin/sh\necho started\nsleep 30 &\nwait\n"), 0755); err != nil {
		t.Fatal(err)
	}
	j := s.storypipe("memes", "", "memes", "memes")
	for i := 0; i < 100; i++ {
		s.mu.Lock()
		n := len(j.Lines)
		s.mu.Unlock()
		if n > 0 {
			break
		}
		time.Sleep(20 * time.Millisecond)
	}
	if _, err := s.act(action{Do: "cancel", Text: strconv.Itoa(j.ID)}); err != nil {
		t.Fatal(err)
	}
	deadline := time.Now().Add(5 * time.Second)
	for {
		s.mu.Lock()
		running := j.Running
		s.mu.Unlock()
		if !running {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("job still running after cancel")
		}
		time.Sleep(20 * time.Millisecond)
	}
	if j.OK || !j.Canceled {
		t.Fatalf("ok=%v canceled=%v", j.OK, j.Canceled)
	}
	if _, err := s.act(action{Do: "cancel", Text: strconv.Itoa(j.ID)}); err == nil {
		t.Fatal("canceled a finished job")
	}
	if _, err := s.act(action{Do: "cancel", Text: "999"}); err == nil {
		t.Fatal("canceled a missing job")
	}
}

func TestFullDraftPreviewRange(t *testing.T) {
	if _, err := exec.LookPath("ffmpeg"); err != nil {
		t.Skip("ffmpeg not installed")
	}
	root := t.TempDir()
	key := filepath.Join(recordingsDir, "long.mp4")
	if err := os.MkdirAll(filepath.Join(root, recordingsDir), 0o755); err != nil {
		t.Fatal(err)
	}
	if out, err := exec.Command("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=64x36:rate=1:duration=210", filepath.Join(root, key)).CombinedOutput(); err != nil {
		t.Fatalf("%v: %s", err, out)
	}
	s := &server{root: root, slots: make(chan struct{}, 3), durs: map[string]float64{}}
	for _, kind := range []string{"meme-preview", "cc-preview"} {
		msg, err := s.act(action{Do: kind, Key: key, Text: `{"t":51,"end":201,"preset":"punchy"}`})
		if err != nil {
			t.Fatal(err)
		}
		paths := []string{msg}
		if kind == "cc-preview" {
			var pair struct{ Original, Corrected string }
			if err := json.Unmarshal([]byte(msg), &pair); err != nil {
				t.Fatal(err)
			}
			paths = []string{pair.Original, pair.Corrected}
		}
		for _, path := range paths {
			if got := s.duration(filepath.Join(root, path)); got != 150 {
				t.Errorf("%s duration = %v, want 150", path, got)
			}
		}
	}
}
