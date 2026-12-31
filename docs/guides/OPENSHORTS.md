# Create Storydesk drafts from speech or scan results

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
