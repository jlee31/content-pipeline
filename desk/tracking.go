package main

import (
	"encoding/json"
	"os"
	"path/filepath"
)

// postTracking is written by storypipe.handpost.sync_tracking. Storydesk only reads it.
type postTracking struct {
	Intended []string                    `json:"intended"`
	Todo     []string                    `json:"todo"`
	Items    map[string]postTrackingItem `json:"items"`
}

type postTrackingItem struct {
	Recorded       []string                  `json:"recorded"`
	Missing        []string                  `json:"missing"`
	DetailsMissing bool                      `json:"details_missing"`
	Posts          map[string]map[string]any `json:"posts"`
}

func readPostTracking(root string) postTracking {
	out := postTracking{Items: map[string]postTrackingItem{}}
	b, err := os.ReadFile(filepath.Join(root, "work", "post-tracking.json"))
	if err != nil {
		return out
	}
	_ = json.Unmarshal(b, &out)
	if out.Items == nil {
		out.Items = map[string]postTrackingItem{}
	}
	return out
}

func applyStoryTracking(row *storyJSON, track postTracking) {
	if row.ID == "" {
		return
	}
	item, ok := track.Items[row.ID]
	if !ok {
		return
	}
	row.Recorded = item.Recorded
	row.MissingPlatforms = item.Missing
	row.DetailsMissing = item.DetailsMissing
}

func applyMemeTracking(meme *Meme, track postTracking) {
	item, ok := track.Items[meme.ID]
	if !ok {
		return
	}
	meme.Recorded = item.Recorded
	meme.MissingPlatforms = item.Missing
	meme.DetailsMissing = item.DetailsMissing
}
