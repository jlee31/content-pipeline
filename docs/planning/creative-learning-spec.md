Storydesk Creative Learning — Product Spec
Status: Proposal
Purpose: Help Storydesk learn from published videos and guide the next creative choice—especially hooks, captions, and pacing—using the channel’s own performance data.

1. Problem
Storydesk can already show YouTube performance and retention alongside creative details from scripts and meme files. But it’s hard to answer the practical questions creators have: Which kinds of hooks keep people watching? Which caption styles work for this kind of clip? Where does pacing lose viewers? What should I try next?

The product should turn performance history into a visible learning loop: observe → identify a pattern → suggest a test → measure the result.

2. Goals
Surface which creative patterns are associated with stronger results.
Make useful, evidence-backed suggestions for the next story or meme.
Keep story and GTA meme performance comparisons separate.
Make sample size, uncertainty, and supporting examples visible.
Let creators record whether they tried a suggestion and review the outcome.
3. Non-goals
Automatically rewrite or publish content.
Promise that a hook or caption will go viral.
Treat correlation as proof that a creative choice caused a result.
Combine unlike formats into one leaderboard.
Train a complex predictive model before the channel has enough comparable videos.
4. Intended user experience
Add a Learn view within Storydesk’s existing Stats area.

A. What’s working
Show patterns in separate sections for Reddit stories and GTA memes, such as:

Hook or caption patterns associated with stronger results.
Pacing ranges and retention shapes.
The number of comparable videos behind each pattern.
Representative videos, so the creator can inspect the examples.
A confidence indicator and a clear “not enough data yet” state.
A pattern card should say something specific, for example:

“Among 12 public GTA memes, short lowercase ‘when…’ captions had higher 7-day views than other caption styles. Evidence is limited; see examples.”

It should not imply that the caption alone caused the result.

B. Video-level learning
Selecting a video should show its creative inputs next to its performance:

Story: spoken/card hook, word count, voice, narration speed, background, and length.
Meme: top caption, timed beats, clip length, layout, speed, audio, and color treatment when present.
Performance: views, engaged views, average viewed, 3-second watch ratio, and the retention curve, when available.
C. Next test
Offer one or more suggestions relevant to the selected format, with:

What to try.
Why it’s being suggested.
The examples and sample size behind the suggestion.
An option to mark it tried, not relevant, or not used.
The creator remains in control of the actual writing and editing.

5. Measurement
Primary outcome: views within a consistent period after publication, initially 7 days where snapshot data supports it.

Supporting quality signals: engaged views, average view percentage, 3-second watch ratio, and audience-retention curve where available.

Comparison rules:

Compare within format, account, and platform; don’t compare Reddit stories directly against GTA memes.
Prefer videos with similar age at measurement. If the required snapshots are missing, mark the comparison incomplete rather than treating lifetime views as equivalent.
Show the number of videos and data availability alongside every aggregate.
Keep views and retention visible together: reach and watch-through are related but distinct signals.
6. Learning and recommendation approach
Initial release: transparent analysis
Use the existing video features and YouTube statistics to surface descriptive patterns and examples. Keep categories simple and interpretable; avoid presenting a small-sample ranking as a reliable winner.

Later release: candidate ranking
Once there is enough comparable history, rank candidate hooks or captions against relevant past videos. Start with a simple, explainable model, evaluated on newer videos it did not learn from. Show uncertainty and evidence with every recommendation. If evidence is weak, say so and suggest a test rather than a “best” option.

This is a ranking and learning aid, not an autonomous content generator.

7. Data requirements
The system needs to link each published video to:

Its format, account, publication time, and video age at each measurement.
Its available creative inputs from the script or meme file.
Historical performance snapshots and retention data.
Any recommendation shown and whether the creator tried it.
The existing Stats infrastructure already collects YouTube snapshots and retention data, and extracts several story and meme features. The key additions for this product are richer pacing signals, a way to track recommendation feedback, and comparisons at consistent video ages.

8. Acceptance criteria
The first release is successful when a creator can:

See separate learning summaries for stories and GTA memes.
Open a pattern and inspect the underlying examples and sample size.
See relevant creative inputs beside each video’s performance and retention.
Understand when a result is low-confidence or missing comparable data.
Mark a suggestion as tried or not used and later review its outcome.
Get no recommendation presented as a guarantee or causal conclusion.
9. Risks and safeguards
Small or uneven sample sizes: label evidence strength, show counts, and avoid confident rankings.
Different reach or audience conditions: compare videos at similar ages and within format/account.
Misleading attribution: present associations and examples, not causal claims.
Missing analytics: show the missing-data state; don’t silently substitute incomparable metrics.
Over-optimizing one metric: keep views and retention signals visible together.
Scope assumption: YouTube is the initial data source because Storydesk already pulls its metrics. TikTok and other platforms can be added later with their own metric definitions and comparison rules.
