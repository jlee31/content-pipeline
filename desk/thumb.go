package main

import (
	"fmt"
	"hash/fnv"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

// Pictures for clips that haven't been rendered yet: one frame of the recording, optionally with a color
// preset applied, so the board can show what a clip looks like before a render makes its .jpg.

const thumbsDir = "work/thumbs"

// thumb cuts one 480px-wide frame at `at` seconds, caching it per file version, time and preset.
func (s *server) thumb(rel string, at float64, preset string) (string, error) {
	source := s.safe(rel)
	if source == "" || !videoExtRe.MatchString(rel) || !boardFile(rel) || mtime(source) == 0 {
		return "", fmt.Errorf("no video %q", rel)
	}
	filter, known := CCPresets[preset]
	if preset != "" && !known {
		return "", fmt.Errorf("unknown preset %q", preset)
	}
	if !(at >= 0) { // also refuses NaN
		return "", fmt.Errorf("bad time")
	}
	dir := filepath.Join(s.root, thumbsDir)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return "", err
	}
	path := fnv.New64a() // the slug is cut short, so two recordings in one project can share it
	path.Write([]byte(rel))
	name := fmt.Sprintf("%s-%x-%d-%.2f", slugify(rel), path.Sum64(), mtime(source), at)
	vf := "scale=480:-2"
	if preset != "" {
		name += "-" + preset
		vf = filter + ",scale=480:-2"
	}
	dest := filepath.Join(dir, name+".jpg")
	if mtime(dest) != 0 {
		return dest, nil
	}
	s.thumbs <- struct{}{} // a page of cards asks for many at once: cut two at a time
	defer func() { <-s.thumbs }()
	if mtime(dest) != 0 {
		return dest, nil
	}
	if err := ffmpegTo(dest, "-v", "error", "-y", "-ss", fmt.Sprintf("%.2f", at), "-i", source,
		"-frames:v", "1", "-vf", vf, "-q:v", "4"); err != nil {
		return "", err
	}
	if st, err := os.Stat(dest); err != nil || st.Size() == 0 { // a time past the end succeeds with no frame
		os.Remove(dest)
		return "", fmt.Errorf("no frame at %.2f", at)
	}
	return dest, nil
}

func (s *server) serveThumb(w http.ResponseWriter, r *http.Request) {
	at, err := strconv.ParseFloat(r.URL.Query().Get("at"), 64)
	if err != nil {
		http.Error(w, "at must be a time in seconds", http.StatusBadRequest)
		return
	}
	path, err := s.thumb(strings.TrimPrefix(r.URL.Path, "/thumb/"), at, r.URL.Query().Get("cc"))
	if err != nil {
		http.NotFound(w, r)
		return
	}
	http.ServeFile(w, r, path)
}

// publishModes reads the publish: block of config.yaml, so Post can say what each button really does.
func publishModes(root string) map[string]string {
	out := map[string]string{}
	b, err := os.ReadFile(filepath.Join(root, "config.yaml"))
	if err != nil {
		return out
	}
	inside, platform := false, ""
	for _, line := range strings.Split(string(b), "\n") {
		text, _, _ := strings.Cut(line, "#")
		k, v, ok := strings.Cut(strings.TrimSpace(text), ":")
		if !ok {
			continue
		}
		switch indent := len(line) - len(strings.TrimLeft(line, " ")); {
		case indent == 0:
			inside = k == "publish"
		case inside && indent == 2:
			platform = k
		case inside && indent == 4 && (k == "privacy" || k == "mode"):
			out[platform+"_"+k] = strings.Trim(strings.TrimSpace(v), `"'`)
		}
	}
	return out
}
