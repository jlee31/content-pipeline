# Clip rankings

Rules the ranker notebook (`docs/research/clip_ranker_cl.ipynb`) uses to score every second of a recording.
Edit this file, then re-run the notebook from the "Score" cell. No code changes, no re-processing.

One `## <rule name>` section per rule, then `key: value` lines:

- `weight:` how much the rule adds to a second's score. Negative = penalty. Default 1.
- `clip:` what it looks like, phrases separated by `|`. CLIP compares every frame to them
  (and to the baseline). Describe the frame plainly, like a photo caption.
- `words:` what someone says, separated by `|`. Whisper transcribes your mic track when the recording has one
  (OBS Audio Track 2), otherwise the whole mix, NPCs included.
  A trailing `*` matches any ending (`fuck*` hits fuck, fucking, fucked).
- `motion:` one or more of, separated by `|`:
  - `spike`: the whole frame suddenly changes a lot (impact, explosion, hard cut)
  - `local`: something moves much faster than the camera (ragdoll, a car flying past)
  - `upward`: something moves up the screen fast, relative to the camera (launched, flying)
  - `silent`: a local motion spike with no sound spike (glitchy physics)
  - `still`: almost nothing moves or the screen is black (menus, loading, standing around)
- `audio:` `spike` (sudden jump in volume) and/or `loud`
- `track:` `launched`: a person or car rises more than its own height within ~1s once camera motion is
  removed (ragdolled, launched, flying glitch). Slow, so it only checks the `TRACK_TOP` best candidates.
- `match:` `any` (default: the strongest detector counts) or `all` (every detector must fire)

`## baseline` is special: its phrases describe normal, boring gameplay. A `clip:` rule fires only when a
frame looks more like the rule than like any baseline phrase.

## baseline
clip: a car driving down a city street | a person walking on a sidewalk | a view of buildings and a road | a car parked on the street | a highway with traffic | a dark street at night | a person standing in a dark yard at night | a car driving on a road at night

## physics bug
weight: 5
clip: a person flying high through the air | a car flying in the sky | a car stuck on top of a building | a body stuck inside a wall | a person floating in the air
motion: upward | silent
track: launched

## crash
weight: 4
clip: a car crash | a badly wrecked car | two cars colliding | a car flipped upside down

## impact
weight: 3
motion: spike
audio: spike
match: all

## explosion
weight: 4
clip: an explosion | a big fireball | a car on fire | thick black smoke rising

## fighting
weight: 3
clip: two people fighting | a person punching someone | a man lying on the ground being kicked

## police chaos
weight: 3
clip: police cars chasing a car | police officers pointing guns | a police helicopter overhead

## wasted
weight: 2
clip: red text on screen that says wasted | a red game over screen

## swearing
weight: 3
words: fuck* | shit* | bitch* | damn* | hell no | what the

## reaction
weight: 3
words: bro | nah | no way | oh my god | let's go | lmao | yo | what

## menus
weight: -8
clip: a video game menu screen | a video game map screen | a black loading screen

## dead air
weight: -5
motion: still
