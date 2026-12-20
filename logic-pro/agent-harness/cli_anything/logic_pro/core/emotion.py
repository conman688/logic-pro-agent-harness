"""Emotion words -> harmony (E1): the mode, progression, tempo and voicing a feeling asks for.

A brief such as "heartbroken r&b" or "hopeful house" names a feeling. The genre still decides
the drums, sounds and tempo range; the emotion decides the harmony inside it: major or minor,
which chords and how they move, where in the genre's tempo range the song sits, and whether
the chords are voiced close (intimate) or open (wide, airy). An emotion may also rule out
genre sounds that fight it (``avoid_sounds``, whole words in sound names): the user heard the Soul Organ
under Stay Close's love-song chords as "off" (2026-12-15), so romantic avoids organs.

The banks are curated from common practice, not measured: 7th and 9th chords for warmth, a
dominant (V7) for the pull home, the minor iv borrowed into major for bittersweet, the bII
for menace, the major II (lydian) for wonder, suspensions for longing. Every progression says
why it fits (``why``). The plain i VI III VII triad loop is left out on purpose: the user found
the song built on it (Two Step Lights, 2026-12-12) generic. Whether a song moves anyone is the
listener's call; ROADMAP E1 logs what the user felt.
"""

from __future__ import annotations

from cli_anything.logic_pro.core import theory

EMOTIONS: dict[str, dict] = {
    "heartbroken": {
        "aliases": ["sad", "heartbreak", "melancholy", "melancholic", "lonely", "grief", "crying",
                    "tears", "blue", "hurt"],
        "mode": "minor", "tempo": 0.15, "voicing": "open",
        "progressions": [
            {"name": "lament", "romans": "i9 VImaj7 iv7 V7",
             "why": "falls through warm 7ths to a dominant that aches to resolve"},
            {"name": "lament bass", "romans": "i9 V/3 i7/7 VImaj7",
             "why": "the bass falls by half steps (A G# G F in A minor) under the chords: a lament"},
            {"name": "minor drift", "romans": "i7 iv9 VImaj7 V7sus4",
             "why": "ends suspended: the question is never answered"},
            {"name": "falling", "romans": "VImaj7 V7 i9 i9",
             "why": "a slow fall onto a minor 9th that is held"},
        ]},
    "hopeful": {
        "aliases": ["hope", "uplifting", "optimistic", "inspiring", "inspired", "brighter", "sunrise"],
        "mode": "major", "tempo": 0.55, "voicing": "open",
        "progressions": [
            {"name": "rising", "romans": "IVmaj7 V7sus4 Iadd9 vi7",
             "why": "climbs from IV through a suspension to a bright, open I"},
            {"name": "axis in colour", "romans": "Iadd9 V vi7 IVmaj7",
             "why": "the most familiar pop loop, softened with added 9ths and 7ths"},
            {"name": "climb", "romans": "vi7 IVmaj7 Iadd9 V",
             "why": "starts in the shadow of vi and walks up into the light"},
            {"name": "wonder", "romans": "Imaj7#11 IVmaj7 vi7 V7sus4",
             "why": "the raised 4th on home sounds like wonder, then climbs to a hanging V"},
        ]},
    "nostalgic": {
        "aliases": ["nostalgia", "bittersweet", "memories", "wistful", "reminiscing", "throwback"],
        "mode": "major", "tempo": 0.35, "voicing": "close",
        "progressions": [
            {"name": "minor iv", "romans": "Imaj7 IVmaj7 iv6 Imaj7",
             "why": "the major IV turns minor: the sound of looking back"},
            {"name": "royal road", "romans": "IVmaj7 V7 iii7 vi7",
             "why": "rises to V, then sinks to the minor chords instead of home"},
            {"name": "borrowed", "romans": "Imaj7 iii7 IVmaj7 iv7",
             "why": "warm major 7ths shaded by a borrowed minor iv"},
        ]},
    "euphoric": {
        "aliases": ["euphoria", "ecstatic", "joyful", "joy", "happy", "celebration", "celebratory",
                    "festival"],
        "mode": "major", "tempo": 0.85, "voicing": "open",
        "progressions": [
            {"name": "anthem", "romans": "vi7 IVmaj7 Iadd9 Vsus4",
             "why": "the anthem loop held open on a suspended V that wants the next bar"},
            {"name": "axis lift", "romans": "Iadd9 V vi7 IVmaj9",
             "why": "bright and familiar, with a 9th on top for shimmer"},
            {"name": "big climb", "romans": "IV V vi7 Iadd9",
             "why": "three steps up, then home in full"},
        ]},
    "romantic": {
        "aliases": ["love", "sensual", "intimate", "tender", "sexy", "smooth", "lovesick"],
        "mode": "major", "tempo": 0.3, "voicing": "close", "avoid_sounds": ["Organ"],
        "progressions": [
            {"name": "neo-soul ii-V", "romans": "ii7 V7 Imaj7 IVmaj7",
             "why": "Slow Burn's progression (the user's favourite): a jazz ii-V into soft major 7ths"},
            {"name": "slow jam", "romans": "Imaj9 vi9 ii9 V7sus4",
             "why": "9th chords all the way round, leaning on a suspended V"},
            {"name": "late night", "romans": "IVmaj9 iii7 vi9 ii9",
             "why": "drifts down by fifths through 9ths, never quite landing"},
            {"name": "neo-soul 13", "romans": "ii9 V13 Imaj9 IVmaj9",
             "why": "a 13th on the V and 9ths all round: lush, close and warm"},
            {"name": "walk-up", "romans": "Imaj9 I7/3 IVmaj7 iv6",
             "why": "home turns dominant over its 3rd and walks to IV, then the minor iv sighs"},
        ]},
    "dark": {
        "aliases": ["sinister", "menacing", "evil", "ominous", "haunting", "eerie", "creepy",
                    "gritty", "shadowy"],
        "mode": "minor", "tempo": 0.5, "voicing": "close",
        "progressions": [
            {"name": "phrygian", "romans": "i bII VII i",
             "why": "the bII a half step above home: the classic sound of menace"},
            {"name": "harmonic minor", "romans": "i VI iv V7",
             "why": "the raised leading tone of V7 gives a cold, gothic pull"},
            {"name": "shadow", "romans": "i7 bIImaj7 i7 V7",
             "why": "home shadowed by the bII, then the dominant's threat"},
        ]},
    "tense": {
        "aliases": ["anxious", "anxiety", "nervous", "suspense", "urgent", "paranoid", "uneasy",
                    "restless"],
        "mode": "minor", "tempo": 0.7, "voicing": "close",
        "progressions": [
            {"name": "diminished pull", "romans": "i ii°7 V7 i",
             "why": "a diminished 7th winds the spring before the dominant"},
            {"name": "half step", "romans": "i bII i ii°",
             "why": "rocks against the half step above, never at rest"},
            {"name": "minor ii-V", "romans": "i iiø7 V7 V7",
             "why": "hangs on the dominant for two bars"},
        ]},
    "triumphant": {
        "aliases": ["epic", "victorious", "heroic", "powerful", "anthemic", "confident", "motivated",
                    "victory"],
        "mode": "minor", "tempo": 0.65, "voicing": "open",
        "progressions": [
            {"name": "heroic", "romans": "VI VII i i",
             "why": "two major chords stride up into a held minor home"},
            {"name": "march", "romans": "i VI VII VII",
             "why": "sets out from home and stands on the VII"},
            {"name": "rally", "romans": "iv VI VII i",
             "why": "builds chord by chord to the downbeat of home"},
        ]},
    "peaceful": {
        "aliases": ["calm", "relaxed", "serene", "gentle", "mellow", "soothing", "tranquil"],
        "mode": "major", "tempo": 0.2, "voicing": "open",
        "progressions": [
            {"name": "floating", "romans": "Imaj7 IVmaj7 Imaj7 IVmaj7",
             "why": "two major 7ths breathing in and out"},
            {"name": "open sky", "romans": "Isus2 vi7 IVmaj7 IVmaj7",
             "why": "a suspended home that never needs to resolve"},
            {"name": "still water", "romans": "Imaj9 IVmaj9 vi9 IVmaj9",
             "why": "9th chords moving by small steps"},
        ]},
    "dreamy": {
        "aliases": ["ethereal", "floating", "magical", "wonder", "spacey", "hazy", "surreal"],
        "mode": "major", "tempo": 0.35, "voicing": "open",
        "progressions": [
            {"name": "lydian", "romans": "Imaj7 II7 IVmaj7 Imaj7",
             "why": "the major II brings in the raised 4th: the sound of wonder"},
            {"name": "lydian float", "romans": "Imaj9 II7 Imaj9 II7",
             "why": "rocks between home and the lydian II"},
            {"name": "drift", "romans": "vi9 IVmaj7 Imaj7 II7",
             "why": "ends on the lydian II, hanging in the air"},
        ]},
    "angry": {
        "aliases": ["aggressive", "rage", "furious", "intense", "fierce"],
        "mode": "minor", "tempo": 0.9, "voicing": "close",
        "progressions": [
            {"name": "stomp", "romans": "i bII i VII",
             "why": "home pushed by the half step above"},
            {"name": "grind", "romans": "i i VI V7",
             "why": "holds home, then the dominant hits hard"},
            {"name": "riot", "romans": "i iv VI V7",
             "why": "falls and rises through the minor key to a raw dominant"},
        ]},
    # H1 (HIPHOP_RNB.md §3, 2026-12-12): hype is energy, not anger; longing is not nostalgia
    "hype": {
        "aliases": ["hyped", "turnt", "lit", "energetic", "banger", "bouncy"],
        "mode": "minor", "tempo": 0.85, "voicing": "close",
        "progressions": [
            {"name": "phrygian trap", "romans": "i bII i VII",
             "why": "the half step above home: the menace a trap banger runs on"},
            {"name": "stadium", "romans": "i i VI VII",
             "why": "holds home for two bars, then climbs bVI to bVII: arena size"},
            {"name": "two-chord bounce", "romans": "i VI i VI",
             "why": "two chords and space: room for the 808 and the rapper"},
        ]},
    "longing": {
        "aliases": ["yearning", "missing", "pining", "aching"],
        "mode": "major", "tempo": 0.35, "voicing": "open",
        "progressions": [
            {"name": "borrowed iv", "romans": "Imaj7 IVmaj7 iv6 Imaj7",
             "why": "the IV turns minor: wanting what is gone"},
            {"name": "deceptive", "romans": "IVmaj7 V7 iii7 vi7",
             "why": "the V promises home and lands on the minor chords instead"},
            {"name": "hanging", "romans": "Iadd9 I/3 IVmaj7 V7sus4",
             "why": "the bass climbs to the 3rd, then hangs on a suspended V that never lands"},
        ]},
    # the E1 listen (2026-12-12): Copper Wire, built heartbroken on the minor ii-V, felt "jazz
    # club, chill, driving down my favorite road" (loved), so that progression is chill
    "chill": {
        "aliases": ["chilled", "laid-back", "laidback", "cruising", "cruise", "cool", "vibey"],
        "mode": "minor", "tempo": 0.3, "voicing": "open",
        "progressions": [
            {"name": "late-night ii-V", "romans": "iiø7 V7 i9 VImaj7",
             "why": "the minor ii-V lands home and drifts off: Copper Wire, which felt like a drive"},
            {"name": "dorian vamp", "romans": "i9 IV9 i9 IV9",
             "why": "the major IV of dorian: cool and unhurried, never pressing"},
            {"name": "smoke", "romans": "i9 VImaj9 iv9 i9",
             "why": "9th chords drifting down and back home"},
        ]},
}

TEMPO_JITTER = 2   # BPM either side of an emotion's place in the range, by seed

_WORDS = {w: name for name, e in EMOTIONS.items() for w in (name, *e["aliases"])}


def find(words: list[str]) -> tuple[str | None, list[str]]:
    """The first emotion word in ``words`` (a brief's leftover words) and the words without it."""
    for i, w in enumerate(words):
        name = _WORDS.get(w.lower().strip(",.!;/:"))
        if name:
            return name, words[:i] + words[i + 1:]
    return None, list(words)


def _relative(key: str, mode: str) -> str:
    tonic, own = theory.key_spelling(key)
    pc = (tonic + 3) % 12 if own == "minor" else (tonic - 3) % 12
    name = theory.note_name(pc, f"{theory._SHARP_NAMES[pc]} {mode}")
    return f"{name} {mode}"


DIATONIC_FALLBACK = {"major": "I V vi IV", "minor": "i VI III VII"}


def plan(profile: dict, name: str, seed: int = 1) -> dict:
    """The harmony for emotion ``name`` inside genre ``profile``: key (the genre's first usual key
    in the emotion's mode, else the relative of its first), progression (seed 1 = the emotion's
    first), tempo (the emotion's place in the genre's range, +-TEMPO_JITTER by seed), voicing
    and the sound-name substrings it avoids."""
    if name not in EMOTIONS:
        raise ValueError(f"unknown emotion {name!r}; one of {sorted(EMOTIONS)}")
    e = EMOTIONS[name]
    common = profile.get("key", {}).get("common") or ["C minor"]
    same = [k for k in common if theory.key_spelling(k)[1] == e["mode"]]
    key = same[0] if same else _relative(common[0], e["mode"])
    bank = e["progressions"]
    note = None
    if profile.get("diatonic"):   # pop: only the progressions that stay in the key
        scale = theory.scale_pcs(key)

        def in_key(romans: str) -> bool:
            return all(set(theory.chord_tones(c.split("/")[0])) <= scale
                       for c in theory.progression_chords(romans, key))
        fits = [p for p in bank if in_key(p["romans"])]
        if not fits:   # X1 C25: never the rejected bank; the genre's own in-key chords, said
            own = [p for p in (theory.progressions(profile["progressions"])
                               if profile.get("progressions") else [])
                   if p.get("mode") == e["mode"] and in_key(p["romans"])]
            fits = [{"name": p["name"], "romans": p["romans"], "why": p.get("why", "")}
                    for p in own] or [{"name": f"{e['mode']} in key",
                                       "romans": DIATONIC_FALLBACK[e["mode"]],
                                       "why": "the plainest chords of the key"}]
            note = (f"none of {name}'s progressions stay in {key} ({profile['title']} keeps to "
                    f"the key); using {fits[(seed - 1) % len(fits)]['name']}")
        bank = fits
    prog = bank[(seed - 1) % len(bank)]
    lo, hi = profile["tempo"]["min"], profile["tempo"]["max"]
    jitter = ((seed - 1) * 7) % (2 * TEMPO_JITTER + 1) - TEMPO_JITTER if seed != 1 else 0
    tempo = min(hi, max(lo, round(lo + e["tempo"] * (hi - lo)) + jitter))
    return {"emotion": name, "mode": e["mode"], "key": key, "progression": prog["romans"],
            "progression_name": prog["name"], "why": prog["why"], "tempo": tempo,
            "voicing": e["voicing"], "avoid_sounds": list(e.get("avoid_sounds", [])),
            **({"note": note} if note else {})}
