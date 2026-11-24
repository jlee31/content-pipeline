package main

import (
	"encoding/json"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestServerBoardAndFiles(t *testing.T) {
	root := t.TempDir()
	for _, d := range []string{"stories", "scripts", "review", "animations/two-sum/output"} {
		os.MkdirAll(filepath.Join(root, d), 0o755)
	}
	os.WriteFile(filepath.Join(root, "stories", "a.md"), []byte("My title\nbody"), 0o644)
	os.WriteFile(filepath.Join(root, "animations/two-sum/request.md"), []byte("# 1. Two Sum\n"), 0o644)
	os.WriteFile(filepath.Join(root, "review", "x.jpg"), []byte("jpg"), 0o644)
	os.WriteFile(filepath.Join(root, "secret.yaml"), []byte("no"), 0o644)
	s := &server{root: root, slots: make(chan struct{}, 3), durs: map[string]float64{}}
	h := s.handler()

	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, httptest.NewRequest("GET", "http://127.0.0.1:7790/api/board", nil))
	var b struct {
		Stories []storyJSON
		Leets   []leetJSON
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &b); err != nil {
		t.Fatal(err)
	}
	if len(b.Stories) != 1 || b.Stories[0].Status != "new" || b.Stories[0].Hook != "My title" {
		t.Fatalf("stories: %+v", b.Stories)
	}
	if len(b.Leets) != 1 || b.Leets[0].Title != "1. Two Sum" {
		t.Fatalf("leets: %+v", b.Leets)
	}

	for path, want := range map[string]int{"/file/review/x.jpg": 200, "/file/secret.yaml": 404, "/": 200} {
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
	for _, d := range []string{"videos/gta6/clips", "memes", "review", "work/scan/rec"} {
		os.MkdirAll(filepath.Join(root, d), 0o755)
	}
	os.WriteFile(filepath.Join(root, "videos", "background.mp4"), nil, 0o644) // a story background, not footage
	os.WriteFile(filepath.Join(root, "videos/gta6", "rec.mov"), nil, 0o644)
	os.WriteFile(filepath.Join(root, "work/scan", "rec.json"), []byte(`{"duration": 600, "moments": [
		{"start": 10, "end": 20, "score": 2, "sheet": "`+filepath.Join(root, "work/scan/rec/m01.jpg")+`"},
		{"start": 50, "end": 60, "score": 5, "kind": "death", "sheet": "`+filepath.Join(root, "work/scan/rec/m02.jpg")+`"}]}`), 0o644)
	os.WriteFile(filepath.Join(root, "memes", "a.md"), []byte("clip: videos/gta6/rec.mov\nstart: 0:50\nend: 1:00\nspeed: 0.5\ncaption: me when\n---\n2 | BRO\n"), 0o644)
	os.WriteFile(filepath.Join(root, "memes", "b.md"), []byte("clip: videos/gta6/rec.mov\nstart: 10\nend: 20\n"), 0o644)
	os.WriteFile(filepath.Join(root, "review", "b.mp4"), nil, 0o644)

	memes := scanMemes(root)
	if len(memes) != 2 || memes[0].Seconds != 20 || memes[0].Status != "new" || len(memes[0].Beats) != 1 || memes[1].Status != "rendered" {
		t.Fatalf("memes: %+v", memes)
	}
	ft := scanFootage(root, memes)
	if len(ft) != 1 || !ft[0].Scanned || ft[0].Memes != 2 || ft[0].Thumb != "work/scan/rec/m02.jpg" || len(ft[0].Moments) != 2 {
		t.Fatalf("footage: %+v", ft)
	}
}

// A web page in the user's browser must not be able to drive the local server (uploads!), and a
// DNS-rebound hostname must not read the board.
func TestServerRefusesCrossSite(t *testing.T) {
	s := &server{root: t.TempDir(), slots: make(chan struct{}, 3), durs: map[string]float64{}}
	h := s.handler()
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
	s := &server{root: t.TempDir(), slots: make(chan struct{}, 3), durs: map[string]float64{}}
	j := s.start("upload x", "x", "upload")
	if _, err := s.act(action{Do: "meme-upload", Key: "x"}); err == nil || !strings.Contains(err.Error(), "already") {
		t.Fatalf("second job on a busy card: %v", err)
	}
	s.finish(j, true)
	if _, err := s.act(action{Do: "meme-upload", Key: "x"}); err == nil || strings.Contains(err.Error(), "already") {
		t.Fatalf("after the job ended: %v", err)
	}
}
