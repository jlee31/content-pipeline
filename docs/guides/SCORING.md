# GTA 6 Clip Scoring & Prioritization

This document defines which moments from the GTA 6 gameplay should be prioritized for TikTok and YouTube shorts.

The goal is to identify moments with the highest potential for virality, entertainment, audience retention, and engagement.

**Important:** Do not simply flag gameplay because something happened. Evaluate how entertaining, surprising, visually interesting, and shareable the moment actually is.

The automatic scan score in storypipe/scan.py is a loudness-and-motion prefilter for finding busy seconds. It is not this rubric. This document is for a person or for automemes looking at frame sheets.

## 1. Core Scoring Philosophy

Prioritize clips that have one or more of these characteristics:

- **Random Bugs:** Something surprising, unpredictable, or absurd happens. For example random objects flying away.
- **Funny:** Something genuinely humorous happens, especially involving NPC behavior or unexpected interactions.
- **Chaotic:** Multiple things happen in quick succession, creating entertaining chaos.
- **Dramatic:** There is tension, danger, conflict, or a satisfying payoff.
- **Relatable:** The situation creates an emotion or experience viewers can immediately understand.
- **Spectacular:** Something visually impressive, outrageous, or unusual happens.
- **Engaging:** The moment makes viewers curious about what happens next.

A mundane event should not receive a high score simply because it belongs to an interesting category. Context, execution, and payoff matter.

## 2. High-Priority Events (Must Flag for Review)

The following events should ALWAYS be flagged for manual review, regardless of their initial score.

### Sexual Appeal
- NPCs or people in bikinis
- Strip club scenes
- Intimate scenes between Lucia and Jason

### Vehicle Chaos
- Major car crashes or spectacular collisions.
- Hitting pedestrians, objects, or other vehicles.
- Losing control of a vehicle.
- Vehicle explosions or chain-reaction crashes.
- Unexpected consequences of driving.
- NPCs reacting dramatically to driving behavior.

### Combat & Violence
- Fights with NPCs or other characters.
- Shootouts and gunfights.
- Unexpectedly bad shooting or constantly missing shots.
- Getting attacked, overwhelmed, or unexpectedly killed.
- Accidental violence or collateral damage.

### NPC Reactions & Interactions
- NPCs getting angry at, confronting, or chasing the player.
- NPCs behaving unexpectedly or irrationally.
- Funny dialogue or unusual NPC interactions.
- NPCs panicking, screaming, running away, or reacting dramatically.
- Unexpected interactions between NPCs.
- NPCs escalating a situation beyond what the player intended.

### Police & Law Enforcement
- Police chases.
- Escaping police in unexpected ways.
- Escalating wanted levels.
- Police responding disproportionately to minor actions.
- Unexpected police behavior or interactions.

### Unexpected & Unscripted Moments
- Glitches, bugs, or physics oddities.
- Unexpected ragdoll physics.
- Unusual character animations.
- Random events that create an entertaining situation.
- Unexpected chain reactions.
- Anything that is difficult to predict or recreate.

## 3. Weighted Scoring System

Score every potential clip from 0–100 using the following criteria.

| Criterion | Weight |
|---|---:|
| Entertainment / Humor | 20 |
| Surprise / Unexpectedness | 40 |
| Visual Impact / Spectacle | 15 |
| Story / Narrative / Payoff | 15 |
| Shareability / Engagement Potential | 10 |
| **Total** | **100** |

## 4. Additional Scoring Considerations

Apply these considerations when determining the final score.

### Positive Multipliers / Bonuses
These characteristics can justify prioritizing an otherwise moderately entertaining event:

- Multiple unexpected events occurring in quick succession.
- An NPC reaction that makes an already entertaining situation even funnier.
- A situation escalating far beyond the player's intentions.
- An unexpected ending or reversal.
- A particularly memorable player reaction or commentary.
- A rare or unusual gameplay interaction.

Do not award arbitrary bonuses for simply having multiple events. The combination must improve entertainment value.

### Negative Considerations
Reduce priority when:

- The event is difficult to understand without extensive context.
- The moment is visually uninteresting.
- The event has no meaningful payoff.
- There is excessive dead air.
- The same type of event happens repeatedly throughout the recording.
- The clip requires too much explanation to be entertaining.
- The interesting moment is too brief to make a standalone clip.

## 5. Priority Classification

Assign every candidate clip a priority based on its final score.

| Score | Priority | Action |
|---|---|---|
| 90–100 | Exceptional | Highest-priority editing queue |
| 80–89 | Very High | Prioritize for editing |
| 70–79 | High | Flag for editing consideration |
| 55–69 | Medium | Save for potential compilation or secondary content |
| 40–54 | Low | Archive; generally do not edit |
| 0–39 | Very Low | Ignore unless manually requested |

**Important:** All Must-Flag events in Section 2 should be surfaced for manual review, even when their scores are below 55.

## 6. Clip Selection & Boundaries

When identifying a potential clip:

- Capture enough footage before the event to establish context.
- Include the complete event and its payoff.
- Include reactions immediately following the event when relevant.
- Avoid excessive setup, dead air, and unrelated gameplay.
- Prefer clips that make sense independently of the full recording.
- Do not cut off an event before its most entertaining moment.
- Avoid selecting multiple overlapping clips that capture essentially the same moment unless they have distinct entertainment value.

The clip should ideally have a clear hook, entertaining central moment, and satisfying ending.

Do not enforce a fixed duration if doing so would damage the context or payoff.

## 7. Output Requirements

For every flagged clip, provide:

1. **Start timestamp:** Where the clip should begin.
2. **End timestamp:** Where the clip should end.
3. **Duration:** Total clip length.
4. **Event category:** Crash, combat, NPC interaction, police chase, unexpected event, etc.
5. **Description:** What happened, including relevant context.
6. **Entertainment angle:** Why someone would find this entertaining.
7. **Score:** Overall score out of 100.
8. **Priority:** Exceptional, Very High, High, Medium, Low, or Very Low.
9. **Editing suggestion:** Potential hook, caption, zoom, sound effect, or other editing opportunity.
10. **Confidence:** How confident you are that this is a worthwhile clip.

## 8. Important Instructions

- Evaluate the actual footage, not just the event category.
- Do not inflate scores simply because an event involves violence, crashes, or explosions.
- Prioritize genuine entertainment over the quantity of clips.
- Prefer unique, memorable moments over repetitive gameplay.
- Do not invent dialogue, reactions, or events that are not present in the footage.
- When uncertain whether a moment is entertaining, flag it for manual review rather than automatically discarding it.
- A high score indicates potential, not a guarantee of virality.