package main

import (
	"image/jpeg"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
	"time"
)

func TestThumbShowsAFrameOfTheRecording(t *testing.T) {
	if _, err := exec.LookPath("ffmpeg"); err != nil {
		t.Skip("ffmpeg not installed")
	}
	root := t.TempDir()
	for _, d := range []string{recordingsDir, "secrets"} {
		os.MkdirAll(filepath.Join(root, d), 0o755)
	}
	src := filepath.Join(root, recordingsDir, "test.mp4")
	gen := exec.Command("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=duration=3:size=640x360:rate=10", "-pix_fmt", "yuv420p", src)
	if out, err := gen.CombinedOutput(); err != nil {
		t.Skipf("couldn't make a test video: %v: %s", err, out)
	}
	b, _ := os.ReadFile(src)
	os.WriteFile(filepath.Join(root, "secrets/private.mp4"), b, 0o644)

	s := &server{root: root, thumbs: make(chan struct{}, 2), durs: map[string]float64{}, token: testToken}
	h := asApp(s.handler())
	get := func(path string) *httptest.ResponseRecorder {
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, httptest.NewRequest("GET", "http://127.0.0.1:7790"+path, nil))
		return rec
	}
	base := "/thumb/" + recordingsDir + "/test.mp4"
	plain := get(base + "?at=1")
	img, err := jpeg.Decode(plain.Body)
	if err != nil || img.Bounds().Dx() != 480 {
		t.Fatalf("plain frame: code %d, %v", plain.Code, err)
	}
	if rec := get(base + "?at=1&cc=warm"); rec.Code != 200 || rec.Body.String() == plain.Body.String() {
		t.Errorf("a color preset should give its own picture, got %d", rec.Code)
	}
	if n := len(names(filepath.Join(root, thumbsDir))); n != 2 {
		t.Errorf("want the two frames cached, got %d files", n)
	}
	// two long paths that start the same must not share a picture
	long := filepath.Join(recordingsDir, "a recording with quite a long name")
	os.WriteFile(filepath.Join(root, long+" one.mp4"), b, 0o644)
	os.WriteFile(filepath.Join(root, long+" two.mp4"), b, 0o644)
	at := time.Now()
	os.Chtimes(filepath.Join(root, long+" one.mp4"), at, at)
	os.Chtimes(filepath.Join(root, long+" two.mp4"), at, at)
	one, err1 := s.thumb(long+" one.mp4", 1, "")
	two, err2 := s.thumb(long+" two.mp4", 1, "")
	if err1 != nil || err2 != nil || one == two {
		t.Errorf("pictures shared between recordings: %s, %s (%v, %v)", one, two, err1, err2)
	}
	for path, want := range map[string]int{
		base + "?at=99":                       404, // past the end
		base + "?at=1&cc=nope":                404,
		base + "?at=-1":                       404,
		base:                                  400,
		"/thumb/secrets/private.mp4?at=1":     404, // outside the board's allowlist
		"/thumb/output/review/gone.mp4?at=1":  404,
		"/thumb/output/review/notes.txt?at=1": 404,
	} {
		if rec := get(path); rec.Code != want {
			t.Errorf("%s: %d, want %d", path, rec.Code, want)
		}
	}
}

func TestPublishModesReadTheRealConfig(t *testing.T) {
	got := publishModes("..")
	for key, want := range map[string]string{"youtube_privacy": "private", "tiktok_mode": "direct", "tiktok_privacy": "SELF_ONLY"} {
		if got[key] != want {
			t.Errorf("%s = %q, want %q (config.yaml publish:)", key, got[key], want)
		}
	}
	if n := len(publishModes(t.TempDir())); n != 0 {
		t.Errorf("no config.yaml should give no modes, got %d", n)
	}
}
