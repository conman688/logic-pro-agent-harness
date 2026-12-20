# Listening log (ROADMAP E6)

What the user felt on a listen, next to what the song was built to make them feel. The banks in
`core/emotion.py` are tuned from these reactions, not from `verify`. Songs are sent blind: the user
is not told the intended emotion until they have answered for every song in the batch.

| Date | Song | Built as | Spec | What the user felt | Hit? |
|---|---|---|---|---|---|
| 2026-12-12 | Copper Wire (`~/Music/Logic/Copper-Wire/`) | heartbroken | rnb, 88 BPM, E minor, iiø7 V7 i9 VImaj7 ("lonely ii-V"), open voicing, Classic Suitcase Mk IV, Solid Soul Electric Bass, Drummer Modern Motown (Motown Revisited) | "like I'm in a jazz club bobbing my head", chill, "driving down my favorite road listening. I love it." | No (chill/cool, not sad), but loved |
| 2026-12-12 | Field Notes (`~/Music/Logic/Field-Notes/`) | hopeful | pop, 110 BPM, C major, vi7 IVmaj7 Iadd9 V, open voicing, Amplified Piano, Retro Crunch bass, Drummer Synthpop (Hollywood Haze), swell + riser + sweep | "I like it. It's more simple than the other one but I'm sure other people would like it. It's a bit too repetitive for my taste. The drums are really good." Asked again: "it makes me happy but it's just not my taste". | Near (happy, built as hopeful) |
| 2026-12-12 | Room 214 (`~/Music/Logic/Room-214/`) | dark | lo-fi, 80 BPM, A minor, i VI iv V7, close voicing, Dark Lo-Fi Piano, Solid Soul Electric Bass, Drummer Boom Bap (Dusty Fingers) | "chill and kind of sad, which I love"; builds nicely, lots of room for a singer, liked the drop at ~1:00 (B section, bar 21); "not a lot of progression", "good but too simple, too repetitive". The loop at ~1:30 "sounds absolutely horrendous", then "just disappears". | Near (sad/chill, built as dark) |

## Blind auditions (H5)

Two takes, one decision. The key file in the folder says which is which; it is opened after the
answer, and the row is filled in then.

| Date | Pair | Brief | Decision | Changed / fixed | Keep (A, B, both, neither) | Emotion heard | Where | Words |
|---|---|---|---|---|---|---|---|---|
| 2026-12-19 | Answer Late A / B (`~/Music/Logic/Answer-Late/`) | heartbroken r&b, 78 BPM, E minor, 8-bar hook | phrasing (A `layered`, B `answer`) | motif / drums, bass, keys, pad, counter | **B** (`answer`) | not asked yet | | "Keep B" |
| 2026-12-19 | Half Light A / B (`~/Music/Logic/Half-Light/`) | the Answer Late B hook without its pad, 78 BPM, E minor, 8 bars | voicing (A `close`, B `open`) | keys / drums, bass, motif, counter | **A** (`close`) | not given | | "Keep A" |

## What the reactions say

- **Copper Wire:** the minor ii-V with a 9th and maj7 on a Rhodes-style piano and a Motown groove
  reads as cool jazz, not heartbreak. The head-nod groove and the warm piano probably outweigh the
  minor key. Heartbreak may need a slower tempo, sparser drums (E3: sparse for heartbreak), and
  chords that hang unresolved or fall (iv–i, a bVI that never resolves) rather than a jazz cadence.
  The "chill drive" feeling is worth keeping as its own emotion.
- **Field Notes:** "makes me happy" (built as hopeful: close), liked but "not my taste", "too
  repetitive" and simpler than Copper Wire. One 4-chord loop for the whole song with the same voicing
  is the likely cause: E4 (shape: sparse verses, parts entering, a breakdown) and E5 (a melody)
  should break the repetition; a chorus that changes chords (or lifts to IV/V) would help too.
  The Drummer Synthpop groove on Hollywood Haze was "really good".
- **Room 214:** "chill and kind of sad" for a song built as dark: the minor i VI iv V7 and slow
  tempo landed near, sadness rather than menace. The hated sound is the placed Apple Loop "Dusty
  Springs Wobbly Tines" (tagged A minor, 80 BPM): it plays once, bars 29-37 (1:24-1:48), then
  stops, because `song build` places a loop once for its own length. Its chroma has A# 0.13 and
  C# 0.07 (a wobbling, detuned tape EP), which rub against the song's A, B and the E7's G#; verify's
  key check passed it (scale share ≥ 0.6) because that check asks "mostly in A minor", not "fits
  these chords". Copper Wire and Field Notes also carry a one-shot loop (2 bars near the end).

## Batch 1 summary (2026-12-12, E1 harmony and voicing)

| Built as | Felt | |
|---|---|---|
| heartbroken | chill, jazz club, driving (loved) | miss: groove and warm EP read as cool, not sad |
| hopeful | happy (not their taste) | near |
| dark | chill, kind of sad (loved the mood) | near: sad rather than dark |

Repeated across all three: **too simple, too repetitive** (one 4-chord loop all song) and the one-shot
loop that appears and vanishes. The harmony moves the mood in the right direction, but on its own it
cannot make a feeling. Groove, sound, shape (E4) and melody (E5) are needed for that.

## Batch 2 (2026-12-12, H1 quick musical fixes)

Built as: Glass Ceiling (hype trap, C minor, `i bII i VII`, 157 BPM), Paper Crown (heartbroken
rnb, E minor, `i9 VImaj7 iv7 V7`, 72 BPM), Tin Roof (longing boom bap, Bb major,
`IVmaj7 V7 iii7 vi7`, 87 BPM). Sent blind.

The user: "i like them all. however i cant help but notice the simple chords and no accompanying
instruments ... it doesnt sound like drake or kanyes instrumentals." No per-song feeling given.

Reading: liked, but every song is still drums + bass + one block-chord Keys track. What is missing
is arrangement, not harmony: a motif, a counter line, a pad, ear candy, layers that enter and leave
(H2, H5).
