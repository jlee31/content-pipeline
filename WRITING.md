# Writing rules for stories and scripts

Applies to every script in `scripts/` and to any original story written for the pipeline. These sit on top of
the format and length rules in `CLAUDE.md`. The medium is a 45–70 second first-person voiceover: one
narrator, spoken aloud at 1.5x, over gameplay. Everything below serves one thing: the viewer keeps watching.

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

A "full" 60-second story at 2x is ~380–400 words: ten to twelve short paragraphs, not six.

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
2. **Where we are**: one or two sentences, grounded in a place and a sound.
3. **Escalation**: each paragraph raises it. The other person's worst line lands around two-thirds in.
4. **The turn**: one quiet detail that complicates things and that the narrator can't quite dismiss.
5. **Open ending**: a one-line question the viewer has to pick a side on. Don't answer it.

Six to nine paragraphs. Save the best line for late.

## Hard limits

No sexual or graphic content, nothing about a real tragedy happening now, nothing that targets an
identifiable private person. These get the video removed and the account flagged; skip the story instead.
(Some pasted style guides allow "any content" for private fiction. Not here: this is published.)

## Sample

The following is an original story written to these rules, ~265 words, fits 45–70s.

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

### Sample 2: malicious compliance, full 60s at 2x

At 2x playback a full minute needs ~380-400 words (measured: 547 words = 85s at 2x, ~6.4 words/sec).

```
title: My manager wrote me up for being 4 minutes late, so I started leaving at exactly 5:00
hook: My manager wrote me up for being four minutes late. So I started leaving at exactly five, mid-call.
voice: male
speed: 2
source: original
---
I'd been there four years. Never missed a deadline, never asked for a raise, fixed everyone's printer. Then we got a new manager, Craig, who bought a badge scanner and a whiteboard that said ACCOUNTABILITY in capital letters.

He pulled me into the glass office over being at my desk at 9:04. Four minutes. I'd been in the building since 8:40, in the kitchen, un-jamming the printer he'd jammed. He didn't ask. He slid a write-up across the table and tapped where I should sign. The pen was chained to the desk like at a bank.

So I read the handbook. All forty pages. On the clock.

Turns out my contract says nine to five, a thirty minute lunch, and that company devices are for company hours. Nothing about Friday reports. Nothing about printers.

Next morning I was in my chair at 8:59. At five I stood up mid-sentence on a client call, said "my shift's over, Craig will take it from here," and put the phone down on his desk. His head came up over the partition like a meerkat.

By Thursday I'd stopped answering his texts after five. Stopped covering the Friday reports, which were, technically, his. Stopped fixing the printer. It jammed on Monday. It stayed jammed. People started walking to the third floor to print, and they walked past his office to do it.

Two guys from accounts started leaving at five too. Nobody said anything. We'd just all stand up at once like a flock of birds.

The client called Craig's boss, not Craig. Asked why the only person who knew their account had hung up on them, and why the Friday numbers were two weeks late. Craig said I had an attitude problem. His boss asked him to forward the write-up.

Then he asked for the badge logs. All of them. Everyone's. Craig's average arrival time, it turned out, was 9:37. On Fridays, 10:15.

The whiteboard's gone. Craig is "working from home for a bit." The printer works again. I still leave at five on the dot, and so does half the floor. Yesterday his boss walked past my desk at 4:58, looked at the clock, looked at me, and said "fair."

Would you have gone back to staying late?
```
