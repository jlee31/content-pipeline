package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

// songsDir is where the user drops whole songs. Storydesk imports each new one into musicDir
// (`storypipe sound` with no arguments, storypipe/sound.py sync) so it shows in the music picker.
const songsDir = "assets/music"

var songExts = map[string]bool{".mp3": true, ".m4a": true, ".wav": true, ".aac": true, ".flac": true, ".ogg": true}

// pendingSongs lists songs in songsDir that no imported sound's sidecar came from, like sound.pending.
func pendingSongs(root string) []string {
	used := map[string]bool{}
	for _, n := range names(filepath.Join(root, musicDir)) {
		if !strings.HasSuffix(n, ".json") {
			continue
		}
		var meta struct {
			URL string `json:"url"`
		}
		if b, err := os.ReadFile(filepath.Join(root, musicDir, n)); err == nil && json.Unmarshal(b, &meta) == nil {
			used[meta.URL] = true
		}
	}
	var out []string
	for _, n := range names(filepath.Join(root, songsDir)) {
		rel := songsDir + "/" + n
		if songExts[strings.ToLower(filepath.Ext(n))] && !used[rel] && !used[filepath.Join(root, rel)] {
			out = append(out, rel)
		}
	}
	return out
}

// Only the server ticker calls this. Require the same size and modification time
// on consecutive ticks, and pass those exact versions to the queued worker.
func (s *server) importSongs() {
	if s.busy("sound-import") {
		return
	}
	seen, tried := map[string]string{}, map[string]string{}
	args := []string{"sound"}
	for _, rel := range pendingSongs(s.root) {
		info, err := os.Stat(filepath.Join(s.root, rel))
		if err != nil || !info.Mode().IsRegular() || info.Size() == 0 {
			continue
		}
		version := fmt.Sprintf("%d:%d", info.Size(), info.ModTime().UnixNano())
		seen[rel] = version
		if s.songsTried[rel] == version {
			tried[rel] = version
		} else if s.songsSeen[rel] == version {
			tried[rel] = version
			args = append(args, "--settled-song", version+":"+rel)
		}
	}
	s.songsSeen, s.songsTried = seen, tried
	if len(args) > 1 {
		s.storypipe("Import new songs", "", "sound-import", args...)
	}
}
