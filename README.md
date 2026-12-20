# Logic Pro Harness

`cli-anything-logic-pro`: a CLI (built with the CLI-Anything methodology) that lets an agent drive real Logic Pro 11 on macOS — projects, tracks, MIDI, Apple Loops, Library patches, the mixer (volume, pan, sends to buses, plug-ins and their parameters), transport, bounce and audio verification — and whole songs from a one-line brief that can name a feeling ("heartbroken r&b", "hopeful house": the emotion picks the key, voice-led chord progression, tempo and voicing; each title gets its own key, chords, tempo, drum style and sounds within the genre), with transitions (cymbal swells, risers, filter sweeps) into each drop, drums from a Session Player Drummer style, an Apple drum pattern or one of 17 programmed genre grooves.

- Code and install: [`logic-pro/agent-harness`](logic-pro/agent-harness) (`pip install -e logic-pro/agent-harness`)
- Usage: [`cli_anything/logic_pro/README.md`](logic-pro/agent-harness/cli_anything/logic_pro/README.md), agent skill in [`SKILL.md`](logic-pro/agent-harness/skills/cli-anything-logic-pro/SKILL.md)
- Logic internals and hazards: [`LOGIC.md`](logic-pro/agent-harness/LOGIC.md)
- Speed: a 3-part song builds and verifies every part in ~110 s, plus ~32 s for the bounce (measured on Logic 12.4; LOGIC.md §7)
- Plan and progress: [`ROADMAP.md`](logic-pro/agent-harness/ROADMAP.md)
- Tests: [`TEST.md`](logic-pro/agent-harness/cli_anything/logic_pro/tests/TEST.md)

Requires macOS with Logic Pro 11, Accessibility and Automation permissions for the terminal, and an unlocked screen for GUI operations.

## License and trademarks

MIT, see [`LICENSE`](LICENSE). One file, the CLI-Anything REPL skin, is Apache-2.0; see
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

Not affiliated with, sponsored by or endorsed by Apple Inc. Logic Pro, Apple Loops, Drum Machine
Designer and Session Players are trademarks of Apple Inc. This project ships no Apple software,
sounds, loops, patterns or presets: it drives your own installed copy of Logic Pro through
macOS automation (AppleScript, Accessibility, MIDI) and reads your own sound library at runtime.
You need a licensed copy of Logic Pro to use it.
