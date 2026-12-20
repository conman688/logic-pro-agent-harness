# Hip hop and R&B: the brief (the user's guide, 2026-12-12)

The user's research brief for the hip hop and R&B focus (ROADMAP Phase H), kept as they gave it.
**Drake and Kanye West are the guides:** every beat should be worthy of them. File links to
another checkout were rewritten as repo paths, and the audit in section 4 was checked against
`main` at `c76af02` (notes in *[checked: …]*).

---

## 1. What Else an LLM Must Understand Beyond Your Baseline

You already nailed the foundation: **chorus, dope beat/drum sounds, 808s, sub/EDM bass, buildup, and room for vocals/rap**. What turns a beat loop with those parts into an emotional, replayable record are **9 additional pillars**:

1. **Motif, Topline & Counter-Melody (Call-and-Response):** A 2–4 bar rhythmic/melodic motif that anchors identity, paired with a register-separated counter-melody (e.g., chords `C3–C4`, counter-pluck `C4–C5`, vocal `C4–E5`) that answers in the *gaps* between vocal phrases rather than playing nonstop.
2. **The 4-Bar / 8-Bar Micro-Evolution Rule:** Great producers never loop 8 identical bars. Every 4 bars needs a turnaround (suspended chord, drum fill, open hat, 808 octave jump/glide); every 8 bars (`Verse A -> B`, `Chorus A -> B`) needs an orchestration change (add a shaker/arp/harmony pad, or drop kick/bass for 2 beats at bar 5/9 to refresh the listener's ear).
3. **Contrast Architecture & Ear Candy:** Impact comes from *contrast in bandwidth, density, and stereo width*, not just volume. Thinning sub-bass and low-passing synths in the pre-chorus makes the chorus 808 feel twice as heavy. Narrow mono-ish verses exploding into wide choruses create emotional lift. Ear candy (reverse reverb swells, panned percussion hits, tape stops, one-bar mutes) rewards repeat listens.
4. **Asymmetric Pocket & Micro-Timing (Not Uniform Swing):** Human bounce comes from *per-piece* timing offsets and note-off shapes—not uniform random jitter. Trap quantizes kicks tight, nudges claps ±5–10 ms, uses pitched 32nd/triplet hi-hat rolls, and **truncates 808 note-offs** before claps/rests so the silence creates bounce. Neo-soul/boom-bap drags snares (+10–25 ms) behind a locked kick.
5. **Harmonic Color, Voice Leading & Tension/Release:** Plain triads (`i VI III VII`) sound like stock loops. Emotion lives in extensions (`maj7`, `m9`, `add9`, `sus2`, `7sus4`, `m11`), modal interchange (`iv6`, `bVI`, `bVII`, `bII`, Lydian `II`), **slash-chord inversions** (`I/3`, `V/7`) for smooth stepwise basslines, pedal points, and *harmonic rhythm acceleration* (1 chord/bar in verse -> 2 chords/bar in pre-chorus).
6. **Band-Stacked Sound Design & Texture:** Modern low end and leads are layered by frequency band: sub-808 (`<100 Hz` mono) + saturated mid-bass grit (`200–700 Hz` for phone speakers); punchy kick transient + sub tail; wide detuned chorus stack + mono core lead; subtle vinyl/room/noise beds gluing sterile MIDI together.
7. **Transitions, Strategic Silences & Beat Switches:** Beyond a 1-bar snare roll + riser: 1–4 beat *dead silence* or vocal-only pickup before the drop, downbeat sub-impact/crash to anchor Bar 1 of the chorus, HPF sweep removing sub (`<150 Hz`) across the buildup, reverse-piano/vocal swells, and mid-song **beat switches** (tempo/key/timbre pivot).
8. **Vocal-Pocket Architecture (Frequency + Rhythm):**
   - *Frequency pocket:* High-pass non-bass tracks (`100–180 Hz`), cut `250–450 Hz` boxiness on keys/pads, carve a `1–3.5 kHz` presence pocket on midrange instruments (or duck them via vocal sidechain), and leave `>8 kHz` air open.
   - *Rhythmic pocket:* Leave rhythmic holes between chord stabs and drum hits so a rapper or singer isn't fighting 16th-note clutter.
9. **Dynamic Mix, Low-End Separation & Translation:** Mono sub (`<100–120 Hz`), kick-vs-808 separation (3–6 dB sidechain ducking or rhythmic pocket offset), harmonic saturation on bass so it translates on small speakers, HPF'd reverb/delay returns (`>250 Hz` so reverb never muddies bass), and target loudness (`-9` to `-6 LUFS` trap/EDM, `-10` to `-8 LUFS` pop).

---

## 2. What Makes Drake & Kanye West Records Work

### Drake (Noah "40" Shebib, Boi-1da, Metro Boomin, Tay Keith)
- **40's "Underwater" Aesthetic (*Take Care*, *Nothing Was the Same*):** Heavy low-pass filtering (`400–900 Hz`, `12–24 dB/oct`) or sample-rate reduction (`~10–16 kHz`) on Rhodes, pads, and background vocal samples. It strips `1–5 kHz` presence out of the music so Drake's intimate, close-mic vocal sits forward with zero masking, bathed in dark reverb (wet signal LPF'd `<2 kHz`, `30–60 ms` pre-delay).
- **Negative Space & Tempo-Pocketed Bounce:** 80–95 BPM or half-time 115–145 BPM. Dry punchy kick + crisp rim/clap + sparse hats leaving vast empty air; sustained sub/808 holding roots/5ths/octaves cleanly below `120 Hz` while `200 Hz–3 kHz` stays open for conversational rap cadences and sing-rap hooks.
- **Club / Trap Bounce (Boi-1da / Metro / Tay Keith):** Half-time 130–155 BPM with off-beat snare/rim syncopations, saturated/clipped 808s with **tight note-off truncation** (silence between 808 hits = bounce), and 2-bar minimalist bell/piano ostinatos (2–4 notes max, leaving `>75%` of the spectrum open).
- **Beat Switches (*"Tuscan Leather"*, *"0 to 100"*, *"Sicko Mode"*):** Mid-track structural reset (~1:30–2:30) using a hard cut, tape stop, or filtered bridge to pivot into a new tempo/feel, shifted key (`+1`/`+3` semitones or relative mode), and swapped drum/bass palette.

### Kanye West (Across 5 Eras)
- ***The College Dropout* / *Late Registration* (Soul Chop + Orchestral Lift):** 82–95 BPM, heavy MPC swing (`56–62%`). Pitched-up soul vocals/horns (`+4` to `+9` semitones) chopped on off-beats so the sample *is* the hook motif, grounded by dusty boom-bap drums and (*Late Registration*) live strings/brass answering the chop in choruses.
- ***Graduation* (Stadium Synth-Rap):** 100–130 BPM, straighter grid, stomping arena drums (*"Stronger"*, *"Can't Tell Me Nothing"*), wide detuned analog saw/brass stacks, octave-doubled arps, and anthemic chant hooks.
- ***808s & Heartbreak* (Emotional Minimalism):** Stripped to raw long-decay TR-808 sub + dry 808 rim/clap/taiko percussion, cold stereo Juno/string pads, sparse minor piano ostinato, and dry Auto-Tuned vocals in a huge empty space—*subtraction* creates the emotional ache.
- ***My Beautiful Dark Twisted Fantasy* (Maximalist Baroque Architecture):** Contrapuntal 8-bar stacking (*"Runaway"*: solo E5 piano -> vocoder -> strings -> drums; *"All of the Lights"*: brass + choir + sub + orchestral hits) with deliberate dissonance (tritones, `bII`, distortion) resolving into massive orchestral swells and long instrumental codas.
- ***Yeezus* (Shock-Cut Textural Contrast):** Harsh industrial saw/square distortion and clipped 808s violently juxtaposed against dry warm soul samples or solo vocal lines (*"On Sight"*, *"New Slaves"*, *"Bound 2"*), proving abrupt contrast hits harder than polite transitions.

*(These are production techniques and aesthetics to learn from. The harness writes original beats in
these styles; it never copies a song's melody, chords-plus-arrangement, or samples.)*

---

## 3. Concrete Recipes to Evoke the 5 Emotions

| Emotion | Harmony & Voicing | Rhythm / BPM / Pocket | Timbre & Sound Design | Arrangement Arc & Mix/FX |
|---|---|---|---|---|
| **Hype** | Natural minor, Phrygian (`i–bII–i–bVII`), or Dorian/Mixolydian stadium (`i–bVI–bVII`, `I–bVII–IV`); power-chord/octave riffs, avoid muddy low-mid 3rds | 135–155 BPM half-time trap (tight kick, pushed clap `+5ms`, pitched 32nd/triplet hat rolls, truncated 808s) or 124–130 BPM EDM 4-on-floor | Clipped/saturated 808 (`100–300 Hz` grit) + click kick; aggressive brass/saw lead + dark bell/arp ostinato | 4-bar hook tease -> tight verse -> 4–8 bar escalating build (HPF sweeping sub out) -> 1–2 beat silence -> explosive drop + crash/impact; heavy kick->bass sidechain, `-8` to `-6 LUFS` |
| **Sadness** | Aeolian/harmonic-minor (`i9–VImaj7–iv7–V7`, `i(add9)–i/VII–i/bVII–VI`, `iiø7–V7–i9`); descending lament bass; open sparse voicings; unresolved `V7sus4` | 65–88 BPM (or 115–135 half-time); behind-the-beat snare/rim (`+10–20ms`), minimal closed hats, sparse breathing kick | Felt/muted upright piano, low-passed Rhodes, solo cello/strings, warm long-decay sub-808 with soft transient | Solo piano/pad intro -> stripped verse (hold back sub/drums first 4 bars) -> emotional chorus swell -> empty outro; LPF automation (`500–1200 Hz`), dark plate/hall (`2.5–4s`, wet LPF `<2 kHz`), tape flutter |
| **Hope** | Ionian or Lydian (`#4` wonder via `II` or `Imaj7#11`); off-tonic starts (`IVmaj7–V7sus4–Iadd9–vi7`, `vi7–IVmaj7–Iadd9–V`); open `add9`/`sus2`/`maj7`, ascending top line, pedal bass | 95–124 BPM; forward-pushing pocket (`50–54%` swing), clean punchy kick, 8th/16th shaker/tambourine entering in chorus | Bright acoustic/pop piano, warm analog pad, plucked arp, round sub/synth bass, airy shimmer layer | Filtered pluck/piano verse -> rising pre-chorus bass + opening LPF -> wide chorus with octave-doubled lead; automated LPF opening, chorus stereo expansion, bright `1/4`/`1/8` delay throws |
| **Longing** | Major w/ borrowed `iv6`/`ivmaj7` (`Imaj7–IVmaj7–iv6–Imaj7`), deceptive cadences (`IVmaj7–V7–iii7–vi7`), or Dorian vamp (`i9–IV13`); unresolved `sus2`/`sus4` & `I/3` bass | 75–105 BPM (swung 16ths `54–58%` or slow 6/8); gentle cross-stick/rim, soft muffled kick, spacious phrasing | Warm Rhodes/Wurlitzer, chorus clean guitar or distant vocal chop, breathy pad with slow LFO filter drift | Hazy filtered intro -> restrained verse -> pre-chorus hanging on `V7sus4` -> blooming chorus without harsh drop; dotted-8th filtered delay throws, underwater LPF sweeps, reverse-reverb swells |
| **Love** | Warm major / neo-soul (`ii9–V13–Imaj9–IVmaj9`, `Imaj9–I7/3–IVmaj7–iv6`); close-voiced 7ths/9ths/11ths/13ths; melodic root–5th–3rd bass with glides | 70–96 BPM; laid-back pocket (`56–62%` swing), ghost snares, behind-the-beat snap/clap, brushed hats | Lush Rhodes, warm sine/triangle sub, fingerpicked/chorus guitar, warm vocal/string pad, crisp snap + soft kick | Intimate keys/guitar intro -> warm pocketed verse -> lush wide chorus -> soulful bridge turnaround -> fade outro; subtle tape saturation, stereo chorus, silky plate (`1.5–2.2s`), cut `250–350 Hz` mud |

---

## 4. Audit of `Logic-Pro-Harness` (`c76af02`): What Works vs. What's Missing

### What Already Works Well
- Reliable Logic Pro 12.4 automation across AppleScript (`core/project.py`), Accessibility/HID (`core/tracks.py`, `core/library.py`, `core/audio.py`), read-only `.logicx` binary inspection (`core/projectdata.py`), and virtual Mackie Control over CoreMIDI (`core/mcu.py`, `core/mix.py`) supporting faders, pan, mute/solo, bus sends, and insert FX knobs.
- Solid music-theory foundations in `core/theory.py` (`voice_lead` with low-interval mud guard `MUD_BELOW = 60` and top-voice smoothness `TOP_WEIGHT = 1.5`) and `E1` harmonic progressions in `core/emotion.py`, plus `SOUNDING_SHIFT` fixing Logic's `-24` semitone 808 patch offset (`core/song.py`).
- Per-stem audibility verification (`audio verify`) and `D6`/`D18` foundations (markers, 1-bar snare builds, Drummer/Step-Sequencer/grid drum sources).

### Critical Bugs & Mismatches Found Today
1. **`hype` is misclassified as `angry`:** `core/emotion.py` aliases `"hype"` under `"angry"`, forcing hype prompts into Phrygian/gothic progressions (`i bII i VII`, `i iv VI V7`) instead of uplifting/trap/stadium energy (`euphoric` lacks `"hype"`). `"longing"` only maps to major-mode `"nostalgic"`, missing minor/Dorian longing. *[checked: true]*
2. **All melodic/harmonic tracks collapse into ONE `Keys` track:** Although `genres/*.yaml` define `keys`, `lead`, `pad`, `pluck`, `strings`, and `guitar`, `brief()` collapses `CHORD_PARTS` into a single `"Keys"` role and renders it as block chords (`keys_bar`). Every generated song has **zero lead melody, zero counter-melody, and zero pad/arp layering**. *[checked: true]*
3. **YAML section names break `DEFAULT_PLAY` & `LIFT_SECTIONS`:** `pop.yaml` (`pre`), `rnb.yaml` (`pre`), `house.yaml` (`break`), `techno.yaml` (`groove`, `break`, `peak`), `cinematic.yaml` (`climax`, `resolve`), `lo-fi.yaml` (`a`, `b`), and `rock.yaml` (`solo`) use section names absent from `DEFAULT_PLAY` and `LIFT_SECTIONS`. As a result, `pre` and `break` fall back to playing **all** `ROLES` instead of pulling back, while `peak`/`climax` never get lift or transition treatment. *[checked: true; for this focus it is rnb's `pre`]*
4. **Vocal pocket is actively flooded:** `VOICE_RANGE = (55, 77)` (`core/theory.py`) sits straight inside the `200 Hz–3.5 kHz` vocal pocket, and lifts duplicate every chord note `+12` semitones (`core/song.py`), creating dense 6–8 note blocks with zero EQ carving or panning. *[checked: true]*
5. **Genre & groove bugs:** `part_notes()` hardcodes `0.0` timing humanization; `GROOVES["trap"]["kick"]` (steps `0, 7, 10`) clashes with `BASS_STYLES["trap"]` (`0, 10` / `0, 6, 14`); `boom-bap.yaml` references `Deep Dembow Beat`; `edm` aliases to 124 BPM House (`house.yaml`) with no dedicated `edm` / `future-bass` profile; `PROGRESSIONS` in `theory.py` still defaults `trap`/`hip hop`/`house` to `i VI III VII`; and melodic `.pattern` files resolved by `genres.py` are ignored by `song.brief()`. *[checked: timing 0, dembow pattern in boom-bap and trap's first progression `i VI III VII` true]*
6. **Transitions & `song.build` gaps:** `_cut_before` (`CUT_BEATS = 0.5`) triggers only before `drop`, never `hook`/`chorus`; downbeat crashes/impacts are banned (`_drop_layered_crashes`); `build_bar` is always a 1-bar snare ramp even in 8-bar builds; and `song.build()` sets only faders—never calling `mix_set --pan`, `mix_send`, or `fx add`/`fx set`. *[checked: true]*

### Missing Producer & DAW Capabilities (Across Harness & Skills)

1. **808s, Bass & Modern Drums (`core/midi.py`, `core/patterns.py`, `core/library.py`):**
   - **No 808 glides/portamento:** `_note_track()` lacks `pitchwheel` (`0xE0`) and portamento CCs; `sequence_notes()` and `truncate_overlaps()` prevent legato note overlaps needed by mono synths.
   - **DMD pad mixing blocked:** `library.load_sound()` and `audio.verify()` call `collapse_track_stacks()`, hiding Drum Machine Designer sub-tracks so `mix.track_strips()` cannot EQ/pan/saturate individual kick, snare, hat, or 808 pads.
   - **No pitched hi-hat rolls or asymmetric pocket:** Fixed GM `DRUM_NAMES` (`hat=42`), uniform random `humanize()` (blurs kick/snare punch), and single-bar `BASS_STYLES`/`KEYS_STYLES`.
   - **No EDM multi-layer bass:** Cannot stack mono sub + wide/gritty mid-bass + sidechain pump.
2. **Mixing, Sidechain, Automation & Sound Design (`core/mix.py`, `core/mcu.py`, `core/loops.py`):**
   - **No sidechain routing:** MCU pages (`P1–P8`) cannot open Logic's plug-in Side Chain dropdown, blocking kick->808 ducking, EDM pumping, and vocal->music ducking.
   - **No DAW automation or reverb/delay throws:** Only MIDI CC11/CC74 ramps on `fx` tracks exist (and `create_midi` doesn't expose `Control`, while many patches ignore CC74). No filter sweeps on instruments, no send-level throws, no track volume rides, no pan automation.
   - **No synth/sampler control or preset loading:** `mcu.py` cannot inspect the Software Instrument slot (Alchemy/Quick Sampler/Retro Synth glide, filter cutoff, ADSR), cannot overwrite/bypass/remove existing patch inserts (`insert_plugin` refuses occupied slots), cannot load `.pst`/`.acp` presets, and cannot route track outputs to group buses.
   - **Audio loops & sampling:** On Logic 12.4, imported audio loops ignore project BPM, and `D5` (transient slicing / sample-flipping) and Flex Time/Pitch are unimplemented.
3. **Closed-Loop Listening (`core/analysis.py` / `D11`):**
   - `core/analysis.py` collapses stereo to mono (`_mono`), lumps `250–2000 Hz` into one `low_mid` bin, and splits `presence` at `2000 Hz`—so the LLM **cannot detect `200–500 Hz` mud, `1–4 kHz` vocal-pocket masking, kick-vs-808 low-end clash/pitch mismatch, sub mono compatibility, or LUFS/true-peak loudness**. Furthermore, `audio.verify()` checks pre-fader stems and never runs `section_energy()` (which only checks a `>= 1.0 dB` RMS bump).
4. **Teaching the LLM (`SKILL.md`):**
   - `skills/cli-anything-logic-pro/SKILL.md` is a pure CLI syntax/hazard manual. When Claude/Codex builds a custom song via `midi create` + `mix` + `fx`, it teaches **zero** songwriting, motif/counter-melody construction, 4/8-bar variation, vocal-pocket EQ carving, stereo width, or emotional recipes (its `midi create` example even models plain block triads + root bass).

---

## 5. Prioritized Improvement Plan for the Repo

1. **Immediate Quick Wins (Pure Python, High Musical Payoff):**
   - **Fix `emotion.py` & `theory.py`:** Move `"hype"` from `angry` to `euphoric`/new `"hype"` entry; add minor/Dorian `"longing"`; add slash chords (`I/3`, `V/7`) and `11`/`m11`/`13`/`maj7#11`; replace `i VI III VII` defaults in `theory.py`; expand `emotion.plan()` beyond 4 harmony scalars to emit **groove pocket, drum density, register/cutoff brightness, and dynamic arc**.
   - **Fix `song.py` & `genres/*.yaml` bugs:** Add `pre`, `break`, `climax`, `peak`, `groove`, `resolve`, `a`, `b`, `solo` to `DEFAULT_PLAY` & `LIFT_SECTIONS`; fix `boom-bap.yaml` pattern name; stop collapsing `lead`/`pad`/`pluck`/`strings` into one `Keys` track; separate trap kick vs. 808 hit placement; replace `+12` lift chord-block doubling with register-aware layering; add `edm.yaml` and `future-bass.yaml` + a `drake_underwater` / `soul_chop` / `808s_minimal` preset family.
   - **4/8-Bar Variation & Vocal Pocket in `song.py`:** Add section-specific harmonic turnarounds (Verse != Chorus != Bridge), 4/8-bar drum fills/dropouts, pre-chorus sub dropouts, `_cut_before` before `hook`/`chorus`, per-piece asymmetric micro-timing (clap/snare pocket, truncated 808 tails), and a `vocal_pocket` option that lowers chord top notes/density in verses.
2. **Close the Core DAW Production Gaps:**
   - Add `pitchwheel` (808 glides), legato overlap option, and `Control` (CC) exposure to `midi.create_midi()`.
   - Wire `song.build()` to apply **panning, reverb/delay `mix_send` buses (HPF'd >250 Hz), and stock Channel EQ / Compressor / Saturation / Limiter** templates per role (`Vocal Pocket EQ`, `Mono Sub`, `Wide Pad`).
   - Solve **DMD stack expansion** during mixing (so kick/snare/hat/808 pads get individual EQ/saturation/levels), **sidechain routing** (kick->808, music->vocal), **plugin slot replace/bypass**, and **automation / reverb throws**.
3. **Upgrade Closed-Loop Listening (`analysis.py` -> `ROADMAP.md` `D11`):**
   - Add stereo L/R correlation & `<120 Hz` mono check, ITU-R BS.1770 LUFS-I & dBTP, `200–500 Hz` mud band, `1–4 kHz` vocal-pocket masking score (music energy vs. vocal headroom), kick/808 fundamental pitch check, and dynamic section contrast scoring—then feed those measurements back into `audio verify` and bounce checks.
4. **Rewrite `SKILL.md` into a CLI + Producer Playbook:**
   - Keep the CLI & hazard guardrails, and add a dedicated **Producer Playbook** section encoding the 9 pillars, Drake/Kanye arrangement & vocal-pocket patterns, concrete EQ/compression/send recipes, and the 5 emotional blueprints (**Hype, Sadness, Hope, Longing, Love**) so Claude/Codex knows *what* to build when composing manually outside `song brief`.
