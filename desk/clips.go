package main

import (
	"encoding/json"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
)

// Gameplay recordings (content/gta/recordings/ and its clips/, plus legacy videos/<game>/) and the captioned
// memes made from them (content/gta/unsorted/*.md -> output/review/<id>.mp4).

type Footage struct {
	Project   string           `json:"project"`
	File      string           `json:"file"` // root-relative
	Name      string           `json:"name"`
	Game      string           `json:"game"`
	Stem      string           `json:"stem"`
	Scanned   bool             `json:"scanned"`
	Duration  float64          `json:"duration"`
	Moments   []map[string]any `json:"moments"`
	Memes     int              `json:"memes"`
	Cuts      int              `json:"cuts"`
	Thumb     string           `json:"thumb,omitempty"`      // best moment's frame sheet
	Flags     []Flag           `json:"flags"`                // moments flagged by hand while watching
	FindQuery string           `json:"find_query,omitempty"` // last description search, including a miss
	Modified  int64            `json:"modified"`
}

// CCPresets maps a color-correction preset name to the ffmpeg video filter it applies. Keep in sync with
// storypipe/meme.py's CC_PRESETS -- Go uses these for the instant cc-preview cut, Python bakes the same
// filter into the final meme render.
var CCPresets = map[string]string{
	"natural": "eq=contrast=1.08:brightness=0.02:saturation=1.05",
	"punchy":  "eq=contrast=1.2:saturation=1.3:gamma=0.95",
	"warm":    "eq=contrast=1.1:saturation=1.15,colorbalance=rs=0.08:gs=0.02:bs=-0.08",
	"crisp":   "hqdn3d=4:6:6:6,unsharp=7:7:0.7:3:3:0,unsharp=3:3:1.0:3:3:0,eq=contrast=1.12:saturation=1.2,curves=all='0/0 0.06/0.035 0.5/0.53 1/1',colorbalance=rm=0.03:bm=-0.03:rh=0.03:bh=-0.04,vignette=PI/6",
	// ultra matches storypipe/meme.py: exposure 0.10, crushed blacks, red + blue highlights, sharpen/clarity.
	"ultra": "curves=preset=increase_contrast,exposure=exposure=0.10:black=0.04,selectivecolor=correction_method=absolute:reds=-0.35 0.05 0.25 0.04:whites=0.12 0 -0.2 0,format=gbrp,cas=strength=1,unsharp=7:7:0.9:7:7:0,unsharp=3:3:1.2:3:3:0",
}

// Flag is a moment the person marked in the player: work/flags/<stem>.json (storypipe/flags.py reads it).
type Flag struct {
	T      float64  `json:"t"`
	End    *float64 `json:"end"`
	Note   string   `json:"note"`
	Preset string   `json:"preset,omitempty"` // "", "natural", "punchy", "warm", "crisp", "ultra": bake this color correction in at render
	Size   int      `json:"size,omitempty"`   // caption font size in px; 0 uses config.yaml memes.size
}

// UnmarshalJSON reads the old `"cc": true/false` field (pre-preset flags) as the "natural" preset, so
// existing work/flags/<stem>.json files from before presets existed keep working without a manual edit.
func (f *Flag) UnmarshalJSON(b []byte) error {
	type alias Flag
	aux := struct {
		CC *bool `json:"cc"`
		*alias
	}{alias: (*alias)(f)}
	if err := json.Unmarshal(b, &aux); err != nil {
		return err
	}
	if aux.CC != nil && *aux.CC && f.Preset == "" {
		f.Preset = "natural"
	}
	return nil
}

// attachFinds adds description-search hits from work/find/<stem>.json. A hit is kept only while the
// recording's modification time still matches the search, so a replaced file does not keep old times.
func attachFinds(root, video string, ft *Footage) {
	var found struct {
		Mtime    int64            `json:"mtime"`
		Duration float64          `json:"duration"`
		Query    string           `json:"query"`
		Matches  []map[string]any `json:"matches"`
	}
	b, err := os.ReadFile(findFileFor(root, video))
	st, stErr := os.Stat(video)
	if err != nil || stErr != nil || json.Unmarshal(b, &found) != nil || found.Mtime != st.ModTime().UnixNano() {
		return
	}
	if ft.Duration == 0 {
		ft.Duration = found.Duration
	}
	ft.FindQuery = found.Query
	for _, m := range found.Matches {
		start, ok1 := m["start"].(float64)
		end, ok2 := m["end"].(float64)
		if !ok1 || !ok2 || end <= start {
			continue
		}
		m["kind"] = "found"
		if found.Query != "" {
			m["query"] = found.Query
		}
		if sheet, ok := m["sheet"].(string); ok {
			if rel, err := filepath.Rel(root, sheet); err == nil {
				m["sheet"] = rel
			}
			if ft.Thumb == "" {
				ft.Thumb = m["sheet"].(string)
			}
		}
		ft.Moments = append(ft.Moments, m)
	}
}

// initialClipRange shifts the thirty-second editing window inside the recording.
func initialClipRange(start, duration float64) (float64, float64) {
	length := 30.0
	if duration > 0 {
		length = min(length, duration)
		start = min(start, duration-length)
	}
	start = max(0, start)
	return start, start + length
}

// uniqueMemeID picks memes/<base>.md, or <base>-2, <base>-3, ... if it's taken.
func uniqueMemeID(root, base string) string {
	id := base
	for i := 2; ; i++ {
		if memePath(root, id) == "" {
			return id
		}
		id = fmt.Sprintf("%s-%d", base, i)
	}
}

// mergeMemes writes a compilation draft that plays ids in order (storypipe/meme.py compilation_parts).
// The parts must be single memes in one folder, like meme.py check_parts requires. The draft has no clip yet:
// rendering it joins the parts into the project's cuts/<id>.mp4 and fills in clip, start and end.
func mergeMemes(root string, ids []string) (string, error) {
	if len(ids) < 2 {
		return "", fmt.Errorf("pick at least two clips to merge")
	}
	dir, seen := "", map[string]bool{}
	for _, id := range ids {
		if err := plainID(id); err != nil || strings.ContainsAny(id, ",/\\#\n") {
			return "", fmt.Errorf("refusing id %q", id)
		}
		if seen[id] {
			return "", fmt.Errorf("%s is picked twice", id)
		}
		seen[id] = true
		path := memePath(root, id)
		if path == "" {
			return "", fmt.Errorf("no meme %q", id)
		}
		if dir == "" {
			dir = filepath.Dir(path)
		} else if filepath.Dir(path) != dir {
			return "", fmt.Errorf("%s is in another project", id)
		}
		b, err := os.ReadFile(path)
		if err != nil {
			return "", err
		}
		head, _, _ := strings.Cut(string(b), "\n---")
		for _, line := range strings.Split(head, "\n") {
			if k, _, ok := strings.Cut(line, ":"); ok && strings.EqualFold(strings.TrimSpace(k), "parts") {
				return "", fmt.Errorf("%s is already a merge", id)
			}
		}
	}
	id := uniqueMemeID(root, ids[0]+"-merge")
	body := "parts: " + strings.Join(ids, ", ") + "\ntitle: \ncaption: \n---\n"
	if err := os.WriteFile(filepath.Join(dir, id+".md"), []byte(body), 0o644); err != nil {
		return "", err
	}
	return id, nil
}

// memeMarkdown builds a memes/<id>.md body (storypipe/meme.py's format) for a flag turned into a clip
// straight from the Storydesk UI: sfx lines come from any sfx-noted flags that fall inside [start, end).
// preset, if set, bakes that color-correction look into the final render (storypipe/meme.py's "cc:" key).
func memeMarkdown(clipRel string, start, end float64, caption, preset string, size int, sfx []Flag) string {
	var b strings.Builder
	fmt.Fprintf(&b, "clip: %s\nstart: %.2f\nend: %.2f\ncaption: %s\n", clipRel, start, end, caption)
	if size > 0 {
		fmt.Fprintf(&b, "size: %d\n", size)
	}
	if preset != "" {
		fmt.Fprintf(&b, "cc: %s\n", preset)
	}
	b.WriteString("---\n")
	for _, f := range sfx {
		fmt.Fprintf(&b, "%.2f | %s\n", f.T-start, strings.TrimSpace(f.Note))
	}
	return b.String()
}

func readFlags(root, video string) []Flag {
	out := []Flag{}
	if b, err := os.ReadFile(flagsFileFor(root, video)); err == nil {
		json.Unmarshal(b, &out)
	}
	if out == nil {
		out = []Flag{}
	}
	return out
}

// writeFlags validates and saves the flags for a recording (sorted; ends before their start dropped).
func writeFlags(root, video string, flags []Flag) error {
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
		if _, ok := CCPresets[f.Preset]; !ok {
			f.Preset = ""
		}
		if f.Size != 0 && (f.Size < 36 || f.Size > 160) {
			f.Size = 0
		}
		clean = append(clean, f)
	}
	sort.Slice(clean, func(i, j int) bool { return clean[i].T < clean[j].T })
	p := flagsFileFor(root, video)
	if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
		return err
	}
	b, _ := json.MarshalIndent(clean, "", "  ")
	return os.WriteFile(p, append(b, '\n'), 0o644)
}

// TrendingSound is a sound bite in trending/ (vine-boom.mp3, etc.) the person can drag onto a
// footage timeline to mark "put this sound here" for the meme they write next.
type TrendingSound struct {
	Name string `json:"name"` // display name, e.g. "vine boom"
	File string `json:"file"` // root-relative path, e.g. "assets/soundeffects/vine-boom.mp3"
}

var soundExtRe = regexp.MustCompile(`(?i)\.(mp3|wav|m4a|ogg)$`)
var reactionExtRe = regexp.MustCompile(`(?i)\.(png|jpe?g|gif|webp)$`)

const reactionDir = "assets/reactions"

func scanReactions(root string) []TrendingSound {
	out := []TrendingSound{}
	for _, n := range names(filepath.Join(root, reactionDir)) {
		if reactionExtRe.MatchString(n) {
			stem := strings.TrimSuffix(n, filepath.Ext(n))
			out = append(out, TrendingSound{Name: strings.ReplaceAll(stem, "-", " "), File: reactionDir + "/" + n})
		}
	}
	return out
}

func scanTrending(root string) []TrendingSound {
	out := []TrendingSound{}
	seen := map[string]bool{}
	for _, dir := range []string{soundsDir, trendingDir} {
		for _, n := range names(filepath.Join(root, dir)) {
			if !soundExtRe.MatchString(n) || seen[n] {
				continue
			}
			seen[n] = true
			stem := strings.TrimSuffix(n, filepath.Ext(n))
			out = append(out, TrendingSound{Name: strings.ReplaceAll(stem, "-", " "), File: dir + "/" + n})
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out
}

// MusicTrack is a background track imported by `storypipe sound` (assets/sounds/<name>.m4a + .json).
// Name is what a meme's `sound:` line takes; Drop is the beat drop in seconds into the track.
type MusicTrack struct {
	Name  string  `json:"name"`
	Title string  `json:"title"`
	File  string  `json:"file"`
	Drop  float64 `json:"drop"`
	Len   float64 `json:"length"`
}

func scanMusic(root string) []MusicTrack {
	out := []MusicTrack{}
	for _, n := range names(filepath.Join(root, musicDir)) {
		if !strings.HasSuffix(n, ".m4a") {
			continue
		}
		stem := strings.TrimSuffix(n, ".m4a")
		var meta struct {
			Title string  `json:"title"`
			Start float64 `json:"start"`
			End   float64 `json:"end"`
			Drop  float64 `json:"drop"`
		}
		b, err := os.ReadFile(filepath.Join(root, musicDir, stem+".json"))
		if err != nil || json.Unmarshal(b, &meta) != nil {
			continue // meme.py refuses a sound without its sidecar, so don't offer it
		}
		out = append(out, MusicTrack{Name: stem, Title: meta.Title, File: musicDir + "/" + n, Drop: meta.Drop, Len: meta.End - meta.Start})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out
}

type Meme struct {
	Project          string   `json:"project"`
	ID               string   `json:"id"`
	File             string   `json:"file"`
	Clip             string   `json:"clip"`
	Start            string   `json:"start"`
	End              string   `json:"end"`
	Caption          string   `json:"caption"`
	Draft            string   `json:"draft"`
	Beats            []string `json:"beats"`
	Parts            []string `json:"parts,omitempty"` // compilation: other meme ids joined end to end (storypipe/meme.py run_compilation)
	Seconds          float64  `json:"seconds"`
	Score            *int     `json:"score,omitempty"` // rubric score copied onto the meme so posts can be compared with it
	Status           string   `json:"status"`          // new | rendered | stale | posted
	Video            string   `json:"video,omitempty"`
	Thumb            string   `json:"thumb,omitempty"`
	Modified         int64    `json:"modified"`
	Recorded         []string `json:"recorded,omitempty"`
	MissingPlatforms []string `json:"missing_platforms,omitempty"`
	DetailsMissing   bool     `json:"details_missing,omitempty"`
	MissingRecording bool     `json:"missing_recording,omitempty"` // rendering needs a project video this computer lacks
}

// rampDelta is how many seconds a draft's `ramp: 3-5 0.5x, 9-10 2x` ranges add to the clip
// (negative when they speed it up). storypipe/ramp.py validates the ranges when the meme renders.
func rampDelta(ramps string) float64 {
	delta := 0.0
	for _, item := range strings.Split(ramps, ",") {
		fields := strings.Fields(item)
		if len(fields) != 2 {
			continue
		}
		a, b, ok := strings.Cut(fields[0], "-")
		rate, err := strconv.ParseFloat(strings.TrimSuffix(strings.ToLower(fields[1]), "x"), 64)
		if !ok || err != nil || rate <= 0 {
			continue
		}
		span := clockSecs(b) - clockSecs(a)
		delta += span/rate - span
	}
	return delta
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
	seen := map[string]bool{}
	for _, path := range memeFiles(root) {
		n := filepath.Base(path)
		if seen[n] {
			continue
		}
		seen[n] = true
		rel, _ := filepath.Rel(root, path)
		b, _ := os.ReadFile(path)
		head, body, _ := strings.Cut(string(b), "\n---")
		m := Meme{ID: strings.TrimSuffix(n, ".md"), File: rel, Beats: []string{}, Draft: string(b), Modified: mtime(path)}
		if filepath.Dir(rel) != memesDir {
			m.Project = filepath.Base(filepath.Dir(filepath.Dir(rel)))
		}
		speed, ramps := 1.0, ""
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
			case "parts":
				for _, id := range strings.Split(v, ",") {
					if id = strings.TrimSpace(id); id != "" {
						m.Parts = append(m.Parts, id)
					}
				}
			case "speed":
				if f, err := strconv.ParseFloat(v, 64); err == nil && f > 0 {
					speed = f
				}
			case "ramp":
				ramps = v
			case "score":
				if n, err := strconv.Atoi(v); err == nil {
					m.Score = &n
				}
			}
		}
		for _, line := range strings.Split(body, "\n") {
			if _, text, ok := strings.Cut(line, "|"); ok && strings.TrimSpace(text) != "" {
				m.Beats = append(m.Beats, strings.TrimSpace(line))
			}
		}
		m.Seconds = (clockSecs(m.End) - clockSecs(m.Start) + rampDelta(ramps)) / speed
		video := filepath.Join(root, reviewDir, m.ID+".mp4")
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
			m.Video = reviewDir + "/" + m.ID + ".mp4"
			m.Modified = max(m.Modified, mtime(video))
			if mtime(filepath.Join(root, reviewDir, m.ID+".jpg")) != 0 {
				m.Thumb = reviewDir + "/" + m.ID + ".jpg"
			}
		}
		out = append(out, m)
	}
	compilations(root, out)
	missingRecordings(root, out)
	return out
}

// compilations marks a compilation stale when one of its parts (same folder) has a newer draft or render.
func compilations(root string, memes []Meme) {
	byKey := map[string]Meme{}
	for _, m := range memes {
		byKey[filepath.Dir(m.File)+"/"+m.ID] = m
	}
	for i, m := range memes {
		if m.Parts == nil {
			continue
		}
		video := mtime(filepath.Join(root, reviewDir, m.ID+".mp4"))
		for _, id := range m.Parts {
			part, ok := byKey[filepath.Dir(m.File)+"/"+id]
			if !ok {
				continue
			}
			if m.Status == "rendered" && part.Modified > video {
				memes[i].Status = "stale"
			}
		}
	}
}

// missingRecordings marks memes that can't render because their project was pulled without its videos: the recording,
// or an edit in cuts/ that the draft uses as its clip. A compilation needs them only for parts that storypipe/meme.py join_parts would render again.
func missingRecordings(root string, memes []Meme) {
	absent := map[string]bool{}
	for _, p := range loadProjects(root) {
		if p.Missing {
			absent[p.Slug] = true
		}
	}
	if len(absent) == 0 {
		return
	}
	needs := map[string]bool{}
	for i, m := range memes {
		memes[i].MissingRecording = m.Parts == nil && absent[m.Project] && m.Clip != "" && mtime(filepath.Join(root, m.Clip)) == 0
		cached := mtime(filepath.Join(root, "work/memes", m.ID, "final.mp4"))
		if memes[i].MissingRecording && (cached == 0 || cached < mtime(filepath.Join(root, m.File))) {
			needs[filepath.Dir(m.File)+"/"+m.ID] = true
		}
	}
	for i, m := range memes {
		for _, id := range m.Parts {
			if needs[filepath.Dir(m.File)+"/"+id] {
				memes[i].MissingRecording = true
			}
		}
	}
}

func scanFootage(root string, memes []Meme) []Footage {
	type rec struct{ path, game, project string }
	var files []rec
	seen := map[string]bool{} // videos/gta6 may be a symlink to the recordings folder: list each file once
	add := func(dir, game string) {
		for _, sub := range []string{dir, filepath.Join(dir, "clips")} {
			for _, n := range names(sub) {
				if !videoExtRe.MatchString(n) {
					continue
				}
				p := filepath.Join(sub, n)
				real, err := filepath.EvalSymlinks(p)
				if err != nil {
					continue
				}
				if !seen[real] {
					seen[real] = true
					files = append(files, rec{p, game, ""})
				}
			}
		}
	}
	for _, p := range loadProjects(root) {
		if p.Missing {
			continue
		}
		video := filepath.Join(root, p.Video)
		if real, err := filepath.EvalSymlinks(video); err == nil && !seen[real] {
			seen[real] = true
			files = append(files, rec{video, "gta6", p.Slug})
		}
	}
	add(filepath.Join(root, recordingsDir), "gta6")
	vids := filepath.Join(root, legacyVideos)
	for _, game := range names(vids) {
		if st, err := os.Stat(filepath.Join(vids, game)); err == nil && st.IsDir() {
			add(filepath.Join(vids, game), game)
		}
	}
	out := []Footage{}
	for _, r := range files {
		f, game := r.path, r.game
		rel, _ := filepath.Rel(root, f)
		stem := strings.TrimSuffix(filepath.Base(f), filepath.Ext(f))
		ft := Footage{Project: r.project, File: rel, Name: filepath.Base(f), Game: game, Stem: stem, Moments: []map[string]any{},
			Flags: readFlags(root, f), Modified: mtime(f)}
		var sc struct {
			Duration float64          `json:"duration"`
			Moments  []map[string]any `json:"moments"`
		}
		if b, err := os.ReadFile(scanFileFor(root, f)); err == nil && json.Unmarshal(b, &sc) == nil {
			ft.Scanned, ft.Duration = true, sc.Duration
			best := -1.0
			for _, m := range sc.Moments {
				score, ok := m["clip_score"].(float64)
				if !ok {
					continue
				}
				if sheet, ok := m["sheet"].(string); ok {
					if r, err := filepath.Rel(root, sheet); err == nil {
						m["sheet"] = r
					}
					if score > best {
						best, ft.Thumb = score, m["sheet"].(string)
					}
				}
				ft.Moments = append(ft.Moments, m)
			}
		}
		attachFinds(root, f, &ft)
		for _, m := range memes {
			if m.Project == ft.Project && filepath.Base(m.Clip) == ft.Name {
				ft.Memes++
			}
		}
		filepath.WalkDir(cutsDirFor(root, f), func(p string, d fs.DirEntry, err error) error {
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
