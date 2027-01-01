package main

import (
	"fmt"
	"log"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// Python owns project.yaml and all moves. The board uses root-relative paths.
type Project struct {
	Slug      string `json:"slug"`
	Name      string `json:"name"`
	Recording string `json:"recording"`
	Status    string `json:"status"`
	Created   string `json:"created"`
	Folder    string `json:"folder"`
	Video     string `json:"video"`
	Moments   int    `json:"moments"`
	Drafts    int    `json:"drafts"`
	Rendered  int    `json:"rendered"`
	Posted    int    `json:"posted"`
	Missing   bool   `json:"missing"` // recordings stay out of git, so a pulled project may have only its drafts
}

func readProject(root, folderRel string) (Project, bool) {
	if filepath.Dir(folderRel) != projectsDir || filepath.Clean(folderRel) != folderRel {
		return Project{}, false
	}
	b, err := os.ReadFile(filepath.Join(root, folderRel, "project.yaml"))
	if err != nil {
		return Project{}, false
	}
	p := Project{Slug: filepath.Base(folderRel), Folder: folderRel, Status: "active"}
	for _, line := range strings.Split(string(b), "\n") {
		k, v, _ := strings.Cut(line, ":")
		v = strings.TrimSpace(v)
		switch k {
		case "name":
			p.Name = v
		case "recording":
			p.Recording = v
		case "status":
			p.Status = v
		case "created":
			p.Created = v
		}
	}
	if !videoExtRe.MatchString(p.Recording) || filepath.Base(p.Recording) != p.Recording {
		return Project{}, false
	}
	if p.Name == "" {
		p.Name = p.Slug
	}
	p.Video = filepath.Join(folderRel, p.Recording)
	st, err := os.Stat(filepath.Join(root, p.Video))
	p.Missing = err != nil || !st.Mode().IsRegular()
	return p, true
}

func loadProjects(root string) []Project {
	out := []Project{}
	dirs, _ := os.ReadDir(filepath.Join(root, projectsDir))
	for _, dir := range dirs {
		if !dir.IsDir() {
			continue
		}
		p, ok := readProject(root, filepath.Join(projectsDir, dir.Name()))
		if !ok {
			log.Printf("Skipping broken project %q: check project.yaml", dir.Name())
			continue
		}
		out = append(out, p)
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].Created > out[j].Created })
	return out
}

// needsRecording refuses work that has to read a recording this computer doesn't have.
func (p Project) needsRecording() error {
	if p.Missing {
		return fmt.Errorf("recording missing: put %s in %s", p.Recording, p.Folder)
	}
	return nil
}

func scanProjects(root string, memes []Meme, footage []Footage) []Project {
	projects := loadProjects(root)
	bySlug := make(map[string]*Project, len(projects))
	for i := range projects {
		bySlug[projects[i].Slug] = &projects[i]
	}
	for _, ft := range footage {
		if p := bySlug[ft.Project]; p != nil {
			for _, m := range ft.Moments {
				if m["kind"] != "found" {
					p.Moments++
				}
			}
		}
	}
	for _, m := range memes {
		if p := bySlug[m.Project]; p != nil {
			switch m.Status {
			case "new", "stale":
				p.Drafts++
			case "rendered":
				p.Rendered++
			case "posted":
				p.Posted++
			}
		}
	}
	return projects
}

func projectOf(root, videoAbs string) *Project {
	folder, err := filepath.Rel(root, filepath.Dir(videoAbs))
	if err != nil || filepath.Dir(folder) != projectsDir {
		return nil
	}
	if p, ok := readProject(root, folder); ok && p.Recording == filepath.Base(videoAbs) {
		return &p
	}
	return nil
}

func projectPath(root, videoAbs, inside, legacy string) string {
	if p := projectOf(root, videoAbs); p != nil {
		return filepath.Join(root, p.Folder, inside)
	}
	return filepath.Join(root, legacy)
}
func videoStem(video string) string {
	return strings.TrimSuffix(filepath.Base(video), filepath.Ext(video))
}
func scanFileFor(root, videoAbs string) string {
	return projectPath(root, videoAbs, "scan/scan.json", filepath.Join("work/scan", videoStem(videoAbs)+".json"))
}
func findFileFor(root, videoAbs string) string {
	return projectPath(root, videoAbs, "scan/find.json", filepath.Join("work/find", videoStem(videoAbs)+".json"))
}
func flagsFileFor(root, videoAbs string) string {
	return projectPath(root, videoAbs, "flags.json", filepath.Join("work/flags", videoStem(videoAbs)+".json"))
}
func cutsDirFor(root, videoAbs string) string {
	return projectPath(root, videoAbs, "cuts", filepath.Join(cutsDir, videoStem(videoAbs)))
}
func memesDirFor(root, videoAbs string) string { return projectPath(root, videoAbs, "memes", memesDir) }

// Keep legacy precedence, then project slug order, even for orphaned drafts.
func memeFiles(root string) []string {
	dirs := []string{filepath.Join(root, memesDir)}
	for _, slug := range names(filepath.Join(root, projectsDir)) {
		dirs = append(dirs, filepath.Join(root, projectsDir, slug, "memes"))
	}
	var out []string
	for _, dir := range dirs {
		entries, _ := os.ReadDir(dir)
		for _, entry := range entries {
			if strings.HasPrefix(entry.Name(), ".") && strings.Contains(entry.Name(), ".editor-") {
				continue
			}
			if !entry.IsDir() && strings.HasSuffix(entry.Name(), ".md") {
				out = append(out, filepath.Join(dir, entry.Name()))
			}
		}
	}
	return out
}
func memePath(root, id string) string {
	for _, path := range memeFiles(root) {
		if filepath.Base(path) == id+".md" {
			return path
		}
	}
	return ""
}

func projectMedia(rel string) bool {
	if !strings.HasPrefix(rel, projectsDir+"/") || filepath.Clean(rel) != rel {
		return false
	}
	_, file, ok := strings.Cut(strings.TrimPrefix(rel, projectsDir+"/"), "/")
	if !ok {
		return false
	}
	switch {
	case strings.HasPrefix(file, "scan/"):
		return reactionExtRe.MatchString(file)
	case strings.HasPrefix(file, "cuts/"):
		return videoExtRe.MatchString(file)
	default:
		return !strings.Contains(file, "/") && videoExtRe.MatchString(file)
	}
}
