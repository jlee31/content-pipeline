package main

import (
	"encoding/json"
	"io/fs"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
)

// Gameplay recordings (videos/<game>/ and videos/<game>/clips/; the loose files in videos/ are story
// backgrounds) and the captioned memes made from them (memes/*.md -> review/<id>.mp4).

type Footage struct {
	File     string           `json:"file"` // root-relative
	Name     string           `json:"name"`
	Game     string           `json:"game"`
	Stem     string           `json:"stem"`
	Scanned  bool             `json:"scanned"`
	Duration float64          `json:"duration"`
	Moments  []map[string]any `json:"moments"`
	Memes    int              `json:"memes"`
	Cuts     int              `json:"cuts"`
	Thumb    string           `json:"thumb,omitempty"` // best moment's frame sheet
	Flags    []Flag           `json:"flags"`           // moments flagged by hand while watching
	Modified int64            `json:"modified"`
}

// Flag is a moment the person marked in the player: work/flags/<stem>.json (storypipe/flags.py reads it).
type Flag struct {
	T    float64  `json:"t"`
	End  *float64 `json:"end"`
	Note string   `json:"note"`
}

func flagsPath(root, stem string) string { return filepath.Join(root, "work", "flags", stem+".json") }

func readFlags(root, stem string) []Flag {
	out := []Flag{}
	if b, err := os.ReadFile(flagsPath(root, stem)); err == nil {
		json.Unmarshal(b, &out)
	}
	if out == nil {
		out = []Flag{}
	}
	return out
}

// writeFlags validates and saves the flags for a recording (sorted; ends before their start dropped).
func writeFlags(root, stem string, flags []Flag) error {
	clean := []Flag{}
	for _, f := range flags {
		if f.T < 0 || f.T != f.T {
			continue
		}
		if f.End != nil && *f.End <= f.T {
			f.End = nil
		}
		if len(f.Note) > 300 {
			f.Note = f.Note[:300]
		}
		f.Note = strings.TrimSpace(f.Note)
		clean = append(clean, f)
	}
	sort.Slice(clean, func(i, j int) bool { return clean[i].T < clean[j].T })
	p := flagsPath(root, stem)
	if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
		return err
	}
	b, _ := json.MarshalIndent(clean, "", "  ")
	return os.WriteFile(p, append(b, '\n'), 0o644)
}

type Meme struct {
	ID       string   `json:"id"`
	File     string   `json:"file"`
	Clip     string   `json:"clip"`
	Start    string   `json:"start"`
	End      string   `json:"end"`
	Caption  string   `json:"caption"`
	Beats    []string `json:"beats"`
	Seconds  float64  `json:"seconds"`
	Status   string   `json:"status"` // new | rendered | stale | posted
	Video    string   `json:"video,omitempty"`
	Thumb    string   `json:"thumb,omitempty"`
	Modified int64    `json:"modified"`
}

// clockSecs parses "751.5", "12:31.5" or "1:02:03".
func clockSecs(s string) float64 {
	t := 0.0
	for _, part := range strings.Split(strings.TrimSpace(s), ":") {
		v, _ := strconv.ParseFloat(part, 64)
		t = t*60 + v
	}
	return t
}

func scanMemes(root string) []Meme {
	posted := map[string]bool{}
	if b, err := os.ReadFile(filepath.Join(root, "posted.txt")); err == nil {
		for _, id := range strings.Fields(string(b)) {
			posted[id] = true
		}
	}
	var out []Meme
	for _, n := range names(filepath.Join(root, "memes")) {
		if !strings.HasSuffix(n, ".md") {
			continue
		}
		path := filepath.Join(root, "memes", n)
		b, _ := os.ReadFile(path)
		head, body, _ := strings.Cut(string(b), "\n---")
		m := Meme{ID: strings.TrimSuffix(n, ".md"), File: "memes/" + n, Beats: []string{}, Modified: mtime(path)}
		speed := 1.0
		for _, line := range strings.Split(head, "\n") {
			k, v, ok := strings.Cut(line, ":")
			if !ok {
				continue
			}
			v, _, _ = strings.Cut(v, "  #")
			v = strings.TrimSpace(v)
			switch strings.ToLower(strings.TrimSpace(k)) {
			case "clip":
				m.Clip = v
			case "start":
				m.Start = v
			case "end":
				m.End = v
			case "caption":
				m.Caption = v
			case "speed":
				if f, err := strconv.ParseFloat(v, 64); err == nil && f > 0 {
					speed = f
				}
			}
		}
		for _, line := range strings.Split(body, "\n") {
			if _, text, ok := strings.Cut(line, "|"); ok && strings.TrimSpace(text) != "" {
				m.Beats = append(m.Beats, strings.TrimSpace(line))
			}
		}
		m.Seconds = (clockSecs(m.End) - clockSecs(m.Start)) / speed
		video := filepath.Join(root, "review", m.ID+".mp4")
		switch {
		case posted[m.ID]:
			m.Status = "posted"
		case mtime(video) == 0:
			m.Status = "new"
		case m.Modified > mtime(video):
			m.Status = "stale"
		default:
			m.Status = "rendered"
		}
		if mtime(video) != 0 {
			m.Video = "review/" + m.ID + ".mp4"
			m.Modified = max(m.Modified, mtime(video))
			if mtime(filepath.Join(root, "review", m.ID+".jpg")) != 0 {
				m.Thumb = "review/" + m.ID + ".jpg"
			}
		}
		out = append(out, m)
	}
	return out
}

func scanFootage(root string, memes []Meme) []Footage {
	var files []string
	vids := filepath.Join(root, "videos")
	for _, game := range names(vids) {
		dir := filepath.Join(vids, game)
		if st, err := os.Stat(dir); err != nil || !st.IsDir() {
			continue
		}
		for _, sub := range []string{dir, filepath.Join(dir, "clips")} {
			for _, n := range names(sub) {
				if videoExtRe.MatchString(n) {
					files = append(files, filepath.Join(sub, n))
				}
			}
		}
	}
	out := []Footage{}
	for _, f := range files {
		rel, _ := filepath.Rel(root, f)
		stem := strings.TrimSuffix(filepath.Base(f), filepath.Ext(f))
		game := strings.Split(rel, string(os.PathSeparator))[1]
		ft := Footage{File: rel, Name: filepath.Base(f), Game: game, Stem: stem, Moments: []map[string]any{},
			Flags: readFlags(root, stem), Modified: mtime(f)}
		var sc struct {
			Duration float64          `json:"duration"`
			Moments  []map[string]any `json:"moments"`
		}
		if b, err := os.ReadFile(filepath.Join(root, "work", "scan", stem+".json")); err == nil && json.Unmarshal(b, &sc) == nil {
			ft.Scanned, ft.Duration = true, sc.Duration
			best := -1.0
			for _, m := range sc.Moments {
				if sheet, ok := m["sheet"].(string); ok {
					if r, err := filepath.Rel(root, sheet); err == nil {
						m["sheet"] = r
					}
					if score, _ := m["score"].(float64); score > best {
						best, ft.Thumb = score, m["sheet"].(string)
					}
				}
				ft.Moments = append(ft.Moments, m)
			}
		}
		for _, m := range memes {
			if filepath.Base(m.Clip) == ft.Name {
				ft.Memes++
			}
		}
		filepath.WalkDir(filepath.Join(root, "cuts", stem), func(p string, d fs.DirEntry, err error) error {
			if err == nil && !d.IsDir() && strings.HasSuffix(p, ".mp4") {
				ft.Cuts++
			}
			return nil
		})
		out = append(out, ft)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Modified > out[j].Modified })
	return out
}
