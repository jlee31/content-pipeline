# Shorts Studio in Storydesk

Open **Clips** and choose a project with a recording. In **Moments**, click
**Cut by what's said in Shorts Studio**, or **Open Shorts Studio** before the
recording has any moments.

1. Set **In** and **Out** and click **Apply**. Use seconds or a time such
   as `0:51` to `3:21` for a 2 minute 30 second cut. Use **I** and **O** to
   mark the playhead outside text fields. **Play cut** plays the current
   source range. **Fast preview** shows the entire edited sequence.
2. Under **Transcript**, select an audio track. Track 1 is game or mixed
   audio. Track 2 mixes the isolated OBS mic with the game and uses the mic
   for transcription. **Transcribe locally** runs English speech recognition
   on the Mac. The first run may download the model. Check recognition
   against playback, especially with music and gunfire.
3. Find a phrase, or click a word and Shift-click the last word. Click a
   timestamp to select a line. **Use range** replaces the current cut.
   **Append** adds it to the end. Select one word to listen and change
   its time or text. Clear the text to omit the word. **Correct word**
   applies the change to this edit. **Snap to words** adjusts the cut
   boundaries only when requested.
4. **Clip picks** combines existing scan moments, dialogue and scene changes.
   Initial scores are local priorities. **Detect scenes** scans locally.
   Fast camera movement can look like a cut. **AI rank** rates candidates
   and explains the ratings. **Suggest 5 hooks** uses selected ranges.
   Those two optional actions send transcript and scan text to the displayed
   provider and can use account credits. They send no video frames.
5. Arrange up to 12 cuts totaling 180 seconds, each at least half a second.
   **Replay** duplicates the current cut. **Undo** restores previous cut
   lists. Under **Style & FX**, use a centered or offset crop, follow motion,
   or preserve the full width over a blurred background. Follow action
   estimates movement and can follow the wrong subject. Choose a grade,
   subtitle style and hook. Timed effects stay at their positions in the
   finished sequence when cuts move. Automatic punch-ins use audio peaks.
6. **Save to Edit** creates a new draft. Use **Open saved draft**
   for the standard editor. That player shows source footage. Choose
   **Change the cuts in Shorts Studio** to preview styles or change the cuts.
   Studio loads the original edit and suggests a new version name. Later
   changes to the text draft stay in the first file. Drafts with no hook
   or timed text may stay in Edit during batch rendering.

Keep the project's `cuts/` and `scan/` folders with the recording. A draft
uses the original recording for one cut or a joined MP4 for multiple cuts.
Studio saves the edit description beside the media and writes SRT when the
selection contains speech. New transcriptions preserve previous versions so
corrected edits can reopen. Fast previews in `work/meme-preview/` use software
encoding at up to 540 pixels wide. Final renders use the configured encoder
and retry with x264 if VideoToolbox cannot open. Nothing publishes from Studio.

## Source and credit

Storydesk adapts the MIT-licensed core of
[OpenShorts](https://github.com/mutonby/openshorts), copyright 2024 OpenShorts.
The [license](../../THIRD_PARTY/OpenShorts/LICENSE) and
[notice](../../THIRD_PARTY/OpenShorts/NOTICE) are included. The separately
licensed `cloud/` directory is excluded.

| OpenShorts source | Use in Storydesk |
| --- | --- |
| [clip_selection.py](https://github.com/mutonby/openshorts/blob/main/clip_selection.py) | Transcript windows, word snapping, duplicate removal and batching |
| [recut.py](https://github.com/mutonby/openshorts/blob/main/recut.py) | Cut list validation and retiming words on the edited sequence |
| [edit_builder.py](https://github.com/mutonby/openshorts/blob/main/edit_builder.py) | Seven timed effects and limits on overlapping zooms |
| [scene_detection.py](https://github.com/mutonby/openshorts/blob/main/scene_detection.py), [reframe_v2.py](https://github.com/mutonby/openshorts/blob/main/reframe_v2.py), [punch_in.py](https://github.com/mutonby/openshorts/blob/main/punch_in.py) | Merge short shots, send crop changes and find audio peaks |

Storydesk provides the project storage, editor, local motion analysis,
multi-track FFmpeg joins, speech rendering and provider integration.

## Test the board locally

`make check` runs Python and Go integration tests. Node runs the timeline tests.
Install jsdom 26 to also run the DOM tests and the embedded board workflow.
The latter serves real Go routes to the scripts, runs Python and FFmpeg on
synthetic media, then saves and reopens an isolated draft. The DOM tests stub
video playback. Verify WebKit playback separately in the Mac app.

```sh
deps=$(mktemp -d)
npm install --prefix "$deps" --ignore-scripts jsdom@26.1.0
NODE_PATH="$deps/node_modules" make check
(cd desk && NODE_PATH="$deps/node_modules" go test -race -count=1 ./...)
```

## Create drafts from the command line

Run from the repository root. Use a project slug from
`.venv/bin/python -m storypipe project list`.

```sh
# List three distinct candidates from a current scan without saving drafts.
.venv/bin/python -m storypipe.shorts duo-me-and-yejin-2 --limit 3

# Create an editable draft from a spoken phrase, plus a vertical test render.
.venv/bin/python -m storypipe.shorts duo-me-and-yejin-2 --query "what the hell" --caption "so much for sneaking in" --preview

# Make an editable draft from a known payoff time without rendering.
.venv/bin/python -m storypipe.shorts duo-me-and-yejin-2 --at 5:24 --caption "pretty sure we had the right of way" --save
```

Without a switch the command lists one pick. It reads existing Storydesk scan
scores and uses the local English transcript cache. The first transcription may
download the model. Phrase search and manual times work without a scan.
Use `--track 2` to search an isolated OBS microphone and mix it into the result.
Verify speech against playback, especially when the recording has game audio.

The default window starts two seconds before a match or peak and runs eight
seconds. Long phrases get extra room. OpenShorts adjusts the edges to nearby
word boundaries when possible and suppresses overlaps of at least 25% of
the shorter candidate. This applies within one run. For phrase matches, a
higher nearby scan score wins. No new AI score is generated.

Open **Clip to Edit** in the project for the saved drafts. The optional
software-encoded previews are under the project's `cuts/` directory.
Existing previews and edited drafts are protected from overwrites.
Previews do not enter Review or publish. Captions are optional and apply
to every result of the command.

The two selection helpers come from [OpenShorts clip_selection.py](https://github.com/mutonby/openshorts/blob/main/clip_selection.py).
See [license](../../THIRD_PARTY/OpenShorts/LICENSE) and [notice](../../THIRD_PARTY/OpenShorts/NOTICE).

## Make an ordered montage

Run `.venv/bin/python -m storypipe.recut duo-me-and-yejin-2` to browse
overlapping transcript windows. Combine source ranges and unique spoken
phrases in playback order. Repeat a range for a replay. The following
command prints the proposed edit without writing a draft.

```sh
.venv/bin/python -m storypipe.recut duo-me-and-yejin-2 \
  --cut '@what the hell' --cut 5:23-5:29
```

Add `--name getaway-replay --burn --preview` to export with editable
on-screen captions and a vertical preview. Use a new name for each version.
An ambiguous phrase lists match times so you can choose an explicit range.
Phrase cuts include 350 ms before and 450 ms after the phrase.
Explicit ranges stay exact unless you request `--snap` to follow nearby words.
Use 1–12 cuts, at least half a second each, up to 180 seconds total.

The joined source lives in the project's ignored `cuts/` directory. Keep it
alongside your draft. The draft points to this file, so changing cut order
requires a new export. The source retains audio tracks. Use `--track 2` for
a separate OBS microphone and to mix it into the vertical version.
When words are present, the command also exports SRT captions on the new
timeline. Review recognition errors in the draft before rendering. Editing
the SRT alone does not change the draft. Nothing is published.

The montage engine adapts [OpenShorts recut.py](https://github.com/mutonby/openshorts/blob/main/recut.py)
and the transcript windows from clip_selection.py. Storydesk uses software
encoding and maps all source audio tracks when joining segments.
