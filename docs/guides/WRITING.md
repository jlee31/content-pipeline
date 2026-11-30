# Writing rules for stories and scripts

Applies to every script in `content/reddit/scripts/` and to any original story written for the pipeline. These sit on top of
the format and length rules in `AGENTS.md`. The medium is a 45-70 second first-person voiceover: one
narrator, spoken aloud at 1.5x, over gameplay. Everything below serves one thing: the viewer keeps watching.

## Sound like a real person, not a writer

The viewer has to believe a real person typed this at 1am. Polished prose breaks that. Real posts have:

- **A life around the event.** Age, who they live with, how long at the job, who the people are to them,
  and why this one particular thing mattered ("I took this job because it's eight minutes from her
  school"). Two or three paragraphs of this before anything happens is the build-up; it's what makes the
  payoff land. Cut the context that doesn't raise the stakes, keep the context that does.
- **A before and an after.** How things were (the old manager who didn't care when you showed up), then
  the change. The story is the gap between them.
- **Stakes that are personal, not plot.** Not "he was unfair" but "I was doing drop-off alone that week."
- **Admissions.** "I signed it. I don't know why." "My hands were shaking in the car." "I'm not a
  confrontational person." Real people confess small weaknesses; writers don't.
- **Doubt at the end.** Someone in their life disagrees with them ("my ex thinks I should apologise").
  The narrator half-agrees. That's where the question comes from.
- **Plain comparisons or none.** "He looked up over the wall" not "like a meerkat". A clever image reads
  as written. One per story at most, and make it something a normal person would say.
- **Loose edges.** "Some background." "By the way." "Honestly." One slightly-too-long sentence. A detail
  that doesn't pay off. Not many, but a few, or it reads like a script.
- **Time words.** "In March." "Three weeks running." "That night." Real stories happen on a calendar.

## Voice

- One narrator, first person, guarded and a little sharp-tongued. They tell it like they're still annoyed.
- Dry humour and sarcasm live in the inner monologue, not in jokes. The narrator notices things and
  undercuts them ("She'd used the good printer.").
- Keep the voice consistent from hook to question. No shift into essay mode or therapy-speak at the end.
- The narrator doesn't admit the soft feelings out loud. Let them leak through what they notice and what
  they do, never through "I felt hurt".

## Length by playback speed

Measured on real renders (female voice; male reads ~8% slower, so take ~8% fewer words):

| `speed:` | words/sec | 45s | 60s (aim) | 70s |
| --- | --- | --- | --- | --- |
| 1.5 (default) | ~4.7 | 210 | 280 | 320 |
| 2 | ~6.4 | 290 | 380 | 450 |

A "full" 60-second story at 2x is ~380-400 words: ten to twelve short paragraphs, not six.

## Sentences (it's read by TTS)

- Short. One idea per sentence. Fragments are fine. "Fourteen hundred dollars. For the sandwiches."
- Strong nouns and verbs. Cut most adjectives and nearly all adverbs.
- Vary rhythm: punchy for conflict, one longer sentence when the narrator slows down to notice something.
- Quoted speech is fine, short, and tagged plainly ("she said"). No nested quotes, no dialogue tags with
  adverbs, nothing TTS will trip on.
- Numbers, money and ages as they should be spoken.

## Show, don't tell

- Emotion through body and object: a jaw working, a warm sheet of paper, a laugh that comes out of the nose.
  Never "I was furious" or "she was clearly upset".
- Ground every beat in a physical place using sound and touch first, sight second. One concrete detail per
  paragraph is enough; this isn't a novel.
- Backstory only as a half-sentence folded into the action ("She'd changed the locks the week he went into
  hospice, so there wasn't much to help with."). No "for context" paragraphs.
- Let people misread each other. Real conflict is two people answering different questions.

## Never

- Filler and generic phrasing: "I never thought this would happen to me", "little did I know",
  "to make matters worse", "I'm still processing".
- AI tropes: "they didn't know what to say", "something in their eyes", "a mix of emotions", "I realised
  in that moment", "the silence was deafening", "and honestly?", "let that sink in".
- AI punctuation and rhythm: no em or en dashes (use a period or a comma), no semicolons, no "It's not X, it's Y",
  no tidy groups of three, no rhetorical question-then-answer ("The worst part? She knew.").
- Words people don't say out loud: "delve", "navigate", "tapestry", "testament", "palpable", "unwavering",
  "a stark reminder", "in the grand scheme".
- Summarising an emotion that was already shown.
- Resolving the tension. The video ends with the question still open; the comments resolve it.
- Perfect, articulate dialogue. People hesitate, repeat themselves, say the wrong thing.
- Everyone sounding like the narrator. Give the other person a different rhythm: shorter, formal, whiny,
  whatever fits.
- Exposition in the first line. The hook starts mid-motion or on one vivid specific.
- Clichés and idioms. If you've heard the phrase before, replace it with what actually happened.

## Formats that work on Shorts (not just AITA)

Each has a shape the audience already knows; the hook names the format in the first line without saying it.

| Format | Hook leads with | Where the payoff goes |
| --- | --- | --- |
| **AITA / judge me** | the thing I did that sounds bad | the detail that complicates it; end on the question |
| **Malicious compliance** | the unreasonable rule, quoted | the rule-maker suffering from their own rule, last 10s |
| **Petty / pro revenge** | what they did to me, with a number | the plan landing; one line of their reaction |
| **Entitled parent / Karen** | the demand, in public | a bystander or employee shutting it down |
| **TIFU** | the one dumb decision | each paragraph makes it worse; the final cost |
| **Workplace / boss** | the boss's line | HR, the client, or the boss's boss finding out |
| **Wedding / family drama** | the ultimatum | who showed up, who didn't |
| **Caught cheating** | the receipt (text, photo, bank line) | the confrontation; nothing explicit |
| **Creepy encounter** | the first wrong detail | the moment they got out; never a real recent crime |

Revenge and compliance stories end on the consequence, then a short question ("Too far?", "Would you
have stayed late?"). The question is still required: it's what makes people comment.

## Shape

1. **Hook**: the most specific, shocking detail, in motion. Under 20 words. Numbers and stakes.
2. **Build-up**: two or three short paragraphs of life and context: who the narrator is, how things were
   before, why this matters to them. Then the change ("Dana left in March. We got Craig.").
3. **Escalation**: each paragraph raises it. The other person's worst line lands around two-thirds in.
4. **The turn**: one quiet detail that complicates things and that the narrator can't quite dismiss.
5. **Doubt + open ending**: someone disagrees with the narrator; one-line question the viewer has to
   pick a side on. Don't answer it.

Eight to twelve paragraphs at 2x, six to nine at 1.5x. Save the best line for late.

## Hard limits

No sexual or graphic content, nothing about a real tragedy happening now, nothing that targets an
identifiable private person. These get the video removed and the account flagged; skip the story instead.
(Some pasted style guides allow "any content" for private fiction. Not here: this is published.)

## Sample

The following is an original story written to these rules, ~265 words, fits 45-70s.

```
title: AITA for paying for exactly two sandwiches at my dad's funeral?
hook: My sister handed me a $1,400 invoice at our dad's funeral. For the sandwiches.
source: original
---
I'm 29. She's 34. We hadn't spoken in two years, and the first thing she said to me was "I need you to look at this" while the priest was still packing up.

The paper was warm from her hand. Itemised. Catering, folding chairs, a line that just said "flowers, your half." She'd used the good printer.

I laughed. Not a nice laugh. The kind that comes out of your nose. A man in a grey suit I didn't recognise turned around.

She said I hadn't helped with anything. True. She'd also changed the locks on dad's house the week he went into hospice, so there wasn't much to help with.

I told her I'd pay for the sandwiches. I ate two. I'd pay for two sandwiches. I pulled out a ten and put it on the folding table next to the guest book.

She didn't take it. She stood there with her jaw working like she was chewing something that wouldn't go down. Then she said, quiet, "He asked for you. At the end."

I don't know if that's true. She knows I don't know. That's the whole point of saying it.

I left the ten on the table. It's probably still there, or in the bin with the paper plates. She's texted me the invoice every morning since. Same photo. No words.

So am I the a-hole for paying for two sandwiches?
```

### Sample 2: malicious compliance, full 60s at 2x, written like a real poster

At 2x playback a full minute needs ~380-400 words (measured: 547 words = 85s at 2x, ~6.4 words/sec).

```
title: My manager wrote me up for being 4 minutes late the week my daughter had strep. Now I leave at exactly 5.
hook: My manager wrote me up for being four minutes late while my kid had strep. Now I leave at exactly five.
voice: male
speed: 2
source: original
---
Some background. I'm 34, divorced, I have my daughter half the week. I took this job four years ago because it's eight minutes from her school, and my old manager Dana didn't care when I showed up as long as the work got done. And it got done. I was the guy who stayed till seven fixing the Friday reports nobody else understood.

Dana left in March. We got Craig.

Craig is maybe 28, came from a bigger company, and the first thing he did was put a whiteboard by the kitchen that said ACCOUNTABILITY. I should have paid more attention.

The week my daughter had strep I was doing drop-off alone, pharmacy runs, the whole thing. One morning I badged in at 9:04. Four minutes. I'd been up since five. He called me into his office and slid a written warning across the desk. Didn't ask if everything was okay. Didn't ask anything. Just tapped where to sign.

I signed it. I don't know why. I think I was just tired.

That night I read my actual contract for the first time. Nine to five, thirty minute lunch, that's it. Nothing about staying late. Nothing about Friday reports.

So the next day I left at five. I was on a call with our biggest client and I said, "it's five, Craig can finish this up," put the phone on his desk and walked out. My hands were shaking in the car, honestly. I'm not a confrontational person.

I kept doing it. Five o'clock, every day. Stopped answering his texts at night. Stopped doing the Friday reports. Two other guys on my team started leaving at five too, which I didn't ask for and kind of made me feel worse.

The reports went out late three weeks running. The client called Craig's boss. Craig told him I had an attitude problem, so his boss pulled the badge logs for the whole floor. Craig's average arrival was 9:37.

He's "working from home" now. Nobody has said anything official to me.

My ex thinks I was childish and should apologise to Craig. My daughter's fine, by the way. But I keep thinking about signing that paper.

Was I wrong to make it this big?
```
