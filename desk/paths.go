package main

// Project layout, relative to the root. Keep in sync with config.yaml (TestPathsMatchConfig checks it).
const (
	projectsDir   = "content/gta/projects"
	storiesDir    = "content/reddit/stories" // raw Reddit posts (config.yaml stories_dir)
	scriptsDir    = "content/reddit/scripts" // rewritten scripts (scripts_dir)
	memesDir      = "content/gta/unsorted"      // meme clip files (memes.dir)
	recordingsDir = "content/gta/recordings" // OBS recordings (footage.gta6)
	reviewDir     = "output/review"          // finished videos (review_dir)
	cutsDir       = "output/cuts"            // raw clips (cuts_dir)
	soundsDir     = "assets/soundeffects"    // sound effects for meme cues
	trendingDir   = "assets/trending"        // trending sounds + manual.md
	leetDir       = "content/leetcode"       // narrated LeetCode videos, one folder per problem (storypipe/leet.py)
	musicDir      = "assets/sounds"          // imported background tracks + drop sidecars (sounds.dir)
	legacyVideos  = "videos"                 // pre-migration recordings folder, still read if present
)
