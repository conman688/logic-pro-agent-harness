"""cli-anything-logic-pro: agent-usable CLI for Apple Logic Pro.

Run with no subcommand for the interactive REPL. Every command accepts --json
(either at the root or after the subcommand) for machine-readable output.

Exit codes: 0 ok, 1 error, 2 usage error, 3 macOS permission (TCC) denied,
4 `audio verify --strict` found a part that failed its checks.
"""

from __future__ import annotations

import functools
import json
import os
import shlex
import sys

import click

from cli_anything.logic_pro import __version__
from cli_anything.logic_pro.core import audio as audio_mod
from cli_anything.logic_pro.core import midi as midi_mod
from cli_anything.logic_pro.core import project as project_mod
from cli_anything.logic_pro.core import tracks as tracks_mod
from cli_anything.logic_pro.core import transport as transport_mod
from cli_anything.logic_pro.core.session import Session
from cli_anything.logic_pro.utils import macos_bridge as bridge

EXIT_ERROR = 1
EXIT_PERMISSION = 3
_HANDLED = (FileNotFoundError, FileExistsError, ValueError, LookupError, TimeoutError,
            RuntimeError, IndexError, KeyError, OSError)


# ── output plumbing ────────────────────────────────────────────────────


def _set_json(ctx: click.Context, _param, value: bool) -> bool:
    if value:
        ctx.ensure_object(dict)
        ctx.find_root().ensure_object(dict)["json"] = True
    return value


json_option = click.option("--json", "json_flag", is_flag=True, expose_value=False,
                           callback=_set_json, is_eager=True,
                           help="Emit machine-readable JSON.")


def _is_json(ctx: click.Context) -> bool:
    return bool(ctx.find_root().obj and ctx.find_root().obj.get("json"))


def _session(ctx: click.Context) -> Session:
    return Session(ctx.find_root().obj.get("session_file"))


def _print_human(data: dict, indent: int = 2) -> None:
    pad = " " * indent
    for key, value in data.items():
        if key == "ok":
            continue
        if isinstance(value, (dict, list)) and value:
            click.echo(f"{pad}{click.style(key, fg='bright_black')}:")
            for line in json.dumps(value, indent=2, default=str).splitlines():
                click.echo(f"{pad}  {line}")
        else:
            click.echo(f"{pad}{click.style(key, fg='bright_black')}: {value}")


def emit(ctx: click.Context, data: dict, message: str | None = None) -> None:
    if _is_json(ctx):
        click.echo(json.dumps({"ok": True, **data}, indent=2, default=str))
        return
    if message:
        click.echo(click.style("  ✓ ", fg="green", bold=True) + message)
    _print_human(data)


def handled(fn):
    """Turn expected failures into clear messages / JSON errors with exit codes."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        ctx = click.get_current_context()
        try:
            return fn(*args, **kwargs)
        except PermissionError as exc:
            _fail(ctx, exc, EXIT_PERMISSION)
        except _HANDLED as exc:
            _fail(ctx, exc, EXIT_ERROR)
    return wrapper


def _fail(ctx: click.Context, exc: BaseException, code: int) -> None:
    message = str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)
    if _is_json(ctx):
        click.echo(json.dumps({"ok": False, "error": message,
                               "error_type": type(exc).__name__, "exit_code": code}, indent=2))
    else:
        click.echo(click.style("  ✗ ", fg="red", bold=True) + message, err=True)
    sys.exit(code)


# ── root ───────────────────────────────────────────────────────────────


@click.group(invoke_without_command=True)
@click.option("--json", "json_output", is_flag=True, help="Emit machine-readable JSON.")
@click.option("--session-file", type=click.Path(dir_okay=False),
              envvar="CLI_ANYTHING_LOGIC_PRO_SESSION",
              help="Session JSON path (default ~/.cli-anything-logic-pro/session.json).")
@click.version_option(__version__, prog_name="cli-anything-logic-pro")
@click.pass_context
def cli(ctx: click.Context, json_output: bool, session_file: str | None) -> None:
    """Agent harness for Apple Logic Pro (AppleScript + macOS Accessibility)."""
    ctx.ensure_object(dict)
    ctx.obj["json"] = ctx.obj.get("json", False) or json_output
    ctx.obj["session_file"] = session_file
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


@cli.command()
@json_option
@click.pass_context
@handled
def launch(ctx):
    """Start Logic Pro (if not running) and close its launch popups."""
    emit(ctx, bridge.launch_logic(), "Logic Pro is up")


@cli.command()
@json_option
@click.pass_context
@handled
def doctor(ctx):
    """Check Logic Pro install, process, permissions and the sound library."""
    from cli_anything.logic_pro.core import catalog
    env = bridge.check_environment()
    env.update(catalog.library_status())
    if not env["library_ok"]:
        env["hints"].append(f"Sound library not reachable at {env['library_path']} "
                            f"(-> {env['library_target']}): is the external volume mounted?")
    if not _is_json(ctx):
        for key in ("logic_installed", "logic_version", "logic_running", "automation_ok",
                    "accessibility_ok", "ready_project_ops", "ready_gui_ops", "library_ok",
                    "loops_db_ok"):
            val = env[key]
            color = "green" if val is True else "red" if val is False else "yellow"
            click.echo(f"  {key:<18} {click.style(str(val), fg=color)}")
        for hint in env["hints"]:
            click.echo(click.style("  ! ", fg="yellow") + hint.replace("\n", "\n    "))
        return
    emit(ctx, env)


# ── project ────────────────────────────────────────────────────────────


@cli.group()
def project():
    """Create, open, save, close and inspect Logic projects (Automation only)."""


@project.command("new")
@click.argument("path")
@click.option("--tempo", type=float, default=120.0, show_default=True)
@click.option("--time-signature", default="4/4", show_default=True)
@click.option("--timeout", type=float, default=120.0, show_default=True)
@json_option
@click.pass_context
@handled
def project_new(ctx, path, tempo, time_signature, timeout):
    """Create a new .logicx project at PATH with the given tempo and meter."""
    emit(ctx, project_mod.new_project(_session(ctx), path, tempo, time_signature, timeout),
         "Project created")


@project.command("open")
@click.argument("path")
@click.option("--timeout", type=float, default=120.0, show_default=True)
@json_option
@click.pass_context
@handled
def project_open(ctx, path, timeout):
    """Open a .logicx/.logic/.band project or a .mid file in Logic Pro."""
    emit(ctx, project_mod.open_project(_session(ctx), path, timeout), "Opened")


@project.command("save")
@click.argument("output", required=False)
@click.option("--timeout", type=float, default=120.0, show_default=True)
@json_option
@click.pass_context
@handled
def project_save(ctx, output, timeout):
    """Save the current project (optionally as OUTPUT.logicx)."""
    emit(ctx, project_mod.save_project(_session(ctx), output, timeout), "Saved")


@project.command("close")
@click.option("--save", is_flag=True, help="Save before closing.")
@click.option("--discard", "--no-save", "discard", is_flag=True,
              help="Close a modified project without saving (its unsaved changes are lost).")
@json_option
@click.pass_context
@handled
def project_close(ctx, save, discard):
    """Close the current project (a modified one needs --save or --discard)."""
    if save and discard:
        raise click.UsageError("--save and --discard are opposites; give one.")
    emit(ctx, project_mod.close_project(_session(ctx), save, discard), "Closed")


@project.command("info")
@click.argument("path", required=False)
@json_option
@click.pass_context
@handled
def project_info(ctx, path):
    """Show project metadata (tempo, meter, key, tracks) and live document state."""
    emit(ctx, project_mod.project_info(_session(ctx), path))


@project.command("regions")
@json_option
@click.pass_context
@handled
def project_regions_cmd(ctx):
    """Every region on every track: name, kind, start/end/length (Logic's words and beats)."""
    emit(ctx, project_mod.project_regions(_session(ctx)))


@project.command("chords")
@json_option
@click.pass_context
@handled
def project_chords_cmd(ctx):
    """The chords on Logic's Chord Track: name, root, quality, start (words, beats, bar)."""
    emit(ctx, tracks_mod.chord_track(_session(ctx)))


@project.command("explain")
@click.argument("path", required=False)
@click.option("--alternative", default=None, help="Project alternative folder (e.g. 001).")
@click.option("--notes", "with_notes", is_flag=True, help="Include every note of MIDI regions.")
@json_option
@click.pass_context
@handled
def project_explain(ctx, path, alternative, with_notes):
    """Tracks, patches, plug-ins and regions of a project, read from its saved data.

    PATH: a saved .logicx (offline; Logic not needed). No PATH: the open document,
    unsaved changes included (saved as a temporary copy; the document itself is not saved)."""
    emit(ctx, project_mod.explain_project(_session(ctx), path, alternative, with_notes))


@project.command("diff")
@click.argument("a")
@click.argument("b", required=False)
@json_option
@click.pass_context
@handled
def project_diff(ctx, a, b):
    """What changed from saved project A to B (default B: the open document now):
    tempo/key/meter, tracks, patches, plug-ins, regions added/removed/moved/resized."""
    emit(ctx, project_mod.diff_projects(_session(ctx), a, b))


@project.command("list")
@json_option
@click.pass_context
@handled
def project_list(ctx):
    """List documents open in Logic Pro."""
    emit(ctx, {"documents": project_mod.list_documents()})


# ── song (C6) ──────────────────────────────────────────────────────────


@cli.group()
def song():
    """Brief -> song.yaml -> a Logic project, a bounce and a verify report."""


@song.command("brief")
@click.argument("text")
@click.option("--out", "out", default=None, help="Write the spec to this .yaml file.")
@click.option("--length", type=click.Choice(["full", "short"]), default="full", show_default=True,
              help="full: the genre profile's arrangement; short: 4+8+8+4 bars.")
@click.option("--seed", type=int, default=None,
              help="Picks key, chords, tempo, drum style and sounds (default: from --title, else from the brief text; 1 = the genre's defaults).")
@click.option("--title", default=None)
@json_option
@click.pass_context
@handled
def song_brief(ctx, text, out, length, seed, title):
    """Fill a song spec from a one-line brief, e.g. "dusty boom-bap, 88, G minor"."""
    from cli_anything.logic_pro.core import song as song_mod
    spec = song_mod.brief(text, length, seed, title)
    if out:
        out = os.path.abspath(os.path.expanduser(out))
        if os.path.exists(out):
            raise FileExistsError(f"{out} exists")
        song_mod.save_spec(spec, out)
        spec = {**spec, "written": out}
    emit(ctx, spec)


@song.command("render")
@click.argument("spec_path")
@click.argument("output")
@click.option("--overwrite", is_flag=True)
@json_option
@click.pass_context
@handled
def song_render(ctx, spec_path, output, overwrite):
    """Write the song's parts to one MIDI file (no Logic needed)."""
    from cli_anything.logic_pro.core import song as song_mod
    emit(ctx, song_mod.render(song_mod.load_spec(spec_path), output, overwrite))


@song.command("drums")
@click.argument("spec_path")
@json_option
@click.pass_context
@handled
def song_drums(ctx, spec_path):
    """What the drums play per section: kick steps, hats and ghosts per bar, swing, fills
    (no Logic needed; a Drummer source must be recorded first: song drummer)."""
    from cli_anything.logic_pro.core import song as song_mod
    emit(ctx, song_mod.drum_stats(song_mod.load_spec(spec_path)))


@song.command("drummer")
@click.argument("style")
@click.option("--tempo", type=float, required=True, help="The song's tempo (BPM).")
@click.option("--force", is_flag=True, help="Record again even when cached.")
@json_option
@click.pass_context
@handled
def song_drummer(ctx, style, tempo, force):
    """Record Drummer STYLE's 8 bars at --tempo in a scratch project (closed unsaved) and cache
    them for `source: drummer` parts. Needs Logic with no project open."""
    from cli_anything.logic_pro.core import drummer
    if drummer.cached(style, tempo) and not force:
        perf = drummer.performance(style, tempo)
        emit(ctx, {**{k: v for k, v in perf.items() if k != "notes"}, "notes": len(perf["notes"]),
                   "cached": True})
        return
    perf = drummer.harvest(_session(ctx), style, tempo)
    emit(ctx, {**{k: v for k, v in perf.items() if k != "notes"}, "notes": len(perf["notes"]),
               "cached": False}, "Drummer recorded")


@song.command("build")
@click.argument("spec_path")
@click.option("--out", "out", required=True, help="Folder for the project, MIDI, bounce and report.")
@click.option("--no-mix", is_flag=True, help="Leave every fader at 0 dB.")
@click.option("--no-loops", is_flag=True)
@click.option("--no-bounce", is_flag=True)
@click.option("--no-verify", is_flag=True)
@click.option("--close", is_flag=True, help="Close the project at the end.")
@click.option("--length", type=click.Choice(["full", "short"]), default="full", show_default=True,
              help="For a quoted brief: full arrangement or a short 24-bar one.")
@click.option("--seed", type=int, default=None,
              help="For a quoted brief (default: from --title, else from the brief text; 1 = the genre's defaults).")
@click.option("--title", default=None, help="For a quoted brief: the song title (and its seed).")
@json_option
@click.pass_context
@handled
def song_build(ctx, spec_path, out, no_mix, no_loops, no_bounce, no_verify, close, length, seed,
               title):
    """Build the song in Logic: import, load sounds, place loops, mix, verify, bounce, report.

    SPEC_PATH: a song.yaml (from `song brief --out`), or a brief in quotes."""
    from cli_anything.logic_pro.core import song as song_mod
    spec = (song_mod.load_spec(spec_path) if spec_path.endswith((".yaml", ".yml"))
            else song_mod.brief(spec_path, length, seed, title))
    result = song_mod.build(_session(ctx), spec, out, mix=not no_mix, loops=not no_loops,
                            bounce=not no_bounce, verify=not no_verify, close=close)
    emit(ctx, result, BUILD_MESSAGES.get(result.get("verification")))
    if not result["ok"]:
        sys.exit(4)   # not ctx.exit: click's Exit is a RuntimeError, which @handled would report


@song.command("audition")
@click.argument("spec_path")
@click.option("--vary", required=True, metavar="FIELD=ONE,OTHER",
              help="The one decision the takes differ in: phrasing=answer,layered (the motif "
                   "lets go before the counter's reply, or rings through it) or voicing=close,open.")
@click.option("--out", required=True, help="A new folder for both takes.")
@click.option("--section", default="hook", show_default=True)
@click.option("--bars", type=click.IntRange(1, 64), default=8, show_default=True)
@click.option("--no-verify", is_flag=True)
@json_option
@click.pass_context
@handled
def song_audition(ctx, spec_path, vary, out, section, bars, no_verify):
    """Build two takes of one section that differ in one decision, for a blind listen.

    Writes "<Title> A.wav" and "<Title> B.wav" at one level, and "<Title> key.yaml", which alone
    says which is which: open it only after the listener has answered."""
    from cli_anything.logic_pro.core import audition
    from cli_anything.logic_pro.core import song as song_mod
    field, _, values = vary.partition("=")
    result = audition.run(_session(ctx), song_mod.load_spec(spec_path), out, field.strip(),
                          [v.strip() for v in values.split(",") if v.strip()], section, bars,
                          verify=not no_verify)
    emit(ctx, result)
    if not result["ok"]:
        sys.exit(4)


# ── transport ──────────────────────────────────────────────────────────


@cli.group()
def transport():
    """Play, stop, record and locate (key commands; needs Accessibility)."""


def _transport_cmd(name: str, fn, doc: str):
    @transport.command(name, help=doc)
    @json_option
    @click.pass_context
    @handled
    def _cmd(ctx):
        emit(ctx, fn(_session(ctx)), f"transport {name}")
    return _cmd


_transport_cmd("play", transport_mod.play, "Start playback (keypad Enter).")
_transport_cmd("stop", transport_mod.stop, "Stop playback (keypad 0).")
_transport_cmd("toggle", transport_mod.toggle, "Play or Stop (Space).")
_transport_cmd("record", transport_mod.record, "Start recording (R).")
_transport_cmd("status", transport_mod.status, "Show harness-tracked transport state.")
_transport_cmd("position", transport_mod.position,
               "Read the live playhead (bars + SMPTE) from Logic's Go To Position window.")


@transport.command("goto")
@click.argument("position")
@json_option
@click.pass_context
@handled
def transport_goto(ctx, position):
    """Move the playhead to POSITION ('BAR [BEAT [DIV [TICK]]]', e.g. 9 or '9 3')."""
    emit(ctx, transport_mod.goto(_session(ctx), position), "Playhead moved")


# ── track ──────────────────────────────────────────────────────────────


@cli.group()
def track():
    """Add, list and select tracks (Track menu; needs Accessibility)."""


@track.command("add")
@click.argument("kind", type=click.Choice(sorted(tracks_mod.TRACK_MENU_ITEMS)))
@click.option("--name", default=None, help="Rename the new track(s).")
@click.option("--count", type=int, default=1, show_default=True)
@json_option
@click.pass_context
@handled
def track_add(ctx, kind, name, count):
    """Add KIND track(s): audio, instrument or external-midi."""
    emit(ctx, tracks_mod.add_track(_session(ctx), kind, name, count), "Track(s) added")


@track.command("session-player")
@click.argument("player", type=click.Choice(sorted(tracks_mod.SESSION_PLAYER_RADIO)))
@click.option("--default-chords", is_flag=True,
              help="Bass/keyboard: play Logic's default progression instead of the Chord Track.")
@json_option
@click.pass_context
@click.option("--to-midi", is_flag=True, help="Convert its region to a MIDI region (to export/edit).")
@click.option("--style", default=None,
              help="Drummer style, e.g. 'Modern R&B', 'Boom Bap', 'Trap' (drummer only).")
@handled
def track_session_player(ctx, player, default_chords, to_midi, style):
    """Add a Session Player track (drummer, bass or keyboard) with its default style or --style."""
    session = _session(ctx)
    out = (tracks_mod.add_session_player(session, player, default_chords, style=style) if style
           else tracks_mod.add_session_player(session, player, default_chords))
    if to_midi:
        out["converted"] = tracks_mod.session_player_to_midi(session, out["track"]["logic_index"])
    emit(ctx, out, "Session Player track added")


@track.command("chords-fill")
@click.argument("index", type=int)
@json_option
@click.pass_context
@handled
def track_chords_fill(ctx, index):
    """Fill the Chord Track from track INDEX's MIDI regions (Analyze Chords, then Apply Region
    Chords to Chord Track; needs the key commands ⌃⌥⇧⌘A and ⌃⌥⇧⌘Y in Logic)."""
    emit(ctx, tracks_mod.fill_chord_track(_session(ctx), index), "Chord Track filled")


@track.command("list")
@json_option
@click.pass_context
@handled
def track_list(ctx):
    """List tracks added by the harness plus the saved project's track count."""
    emit(ctx, tracks_mod.list_tracks(_session(ctx)))


@track.command("select")
@click.argument("index", type=int)
@json_option
@click.pass_context
@handled
def track_select(ctx, index):
    """Select track INDEX (1-based, top to bottom)."""
    emit(ctx, tracks_mod.select_track(_session(ctx), index), "Track selected")


# ── midi ───────────────────────────────────────────────────────────────


@cli.group()
def midi():
    """Generate, inspect, import and export Standard MIDI Files."""


@midi.command("create")
@click.argument("output")
@click.option("--notes", "sequences", multiple=True,
              help="Sequence, one per track: 'C4:1 E4:1 G4:2', 'C4+E4+G4:4', '@Am:2 @F:2', 'r:1'.")
@click.option("--tempo", type=float, default=120.0, show_default=True)
@click.option("--time-signature", default="4/4", show_default=True)
@click.option("--program", type=int, default=None, help="GM program 0-127 for every track.")
@click.option("--title", default=None, help="Conductor track name (default: file stem).")
@click.option("--track-name", "track_names", multiple=True, help="Name per --notes track.")
@click.option("--beats", type=float, default=1.0, show_default=True, help="Default note length.")
@click.option("--velocity", type=int, default=96, show_default=True)
@click.option("--chord-octave", type=int, default=4, show_default=True)
@click.option("--middle-c", type=click.Choice(["C4", "C3"]), default="C4", show_default=True,
              help="C3 matches Logic Pro's note naming.")
@click.option("--track-program", "track_programs", multiple=True, type=int,
              help="GM program per --notes track, in order (overrides --program). "
                   "Logic maps e.g. 4->Classic Electric Piano, 38->Pulse Bass, 48->String Ensemble.")
@click.option("--drum-kit", "drum_kits", multiple=True,
              help="Kit per --drums track, in order: GM2 program or name (808, standard, room, "
                   "power, electronic, dance, jazz, brush, orchestra). Full kits with real snare/hats: "
                   "standard (SoCal), room (Retro Rock). 808/electronic/power load kick-only patches.")
@click.option("--drum-name", "drum_names", multiple=True, help="Name per --drums track.")
@click.option("--drums", "drums", multiple=True,
              help="Drum track on GM channel 10 (repeatable: one track per --drums): "
                   "'kick+hat:0.5 hat:0.5 snare+hat:0.5 hat:0.5'. "
                   "Names: kick snare rim clap hat ohat pedalhat crash ride tom_lo tom_mid tom_hi …")
@click.option("--key", default=None,
              help="Song key ('G minor', 'Gm', 'Bb'): a key signature Logic takes as the project "
                   "key; enables Roman-numeral chords (@i @VI @V7) and moves melodic --pattern "
                   "tracks into this key.")
@click.option("--pattern", "patterns", multiple=True,
              help="Logic Step Sequencer pattern by name/id/path, one track each (repeatable): "
                   "'Deep Dembow Beat', '808 Bass Machine 01'. List: sounds search --type pattern.")
@click.option("--bars", type=float, default=None,
              help="Length of --pattern tracks in bars (default: the pattern loop, whole bars).")
@click.option("--swing", type=float, default=None,
              help="Swing 50-75 %% (50 straight, 66.7 triplet): --notes/--drums on the 1/16 grid, "
                   "patterns on their step grid (default: the pattern's own swing).")
@click.option("--humanize", "humanize_ms", type=float, default=0.0,
              help="Random timing offset up to ±MS milliseconds per note.")
@click.option("--humanize-velocity", type=int, default=0, help="Random velocity offset up to ±N.")
@click.option("--ghost-notes", type=float, default=0.0,
              help="Chance %% of a quiet snare ghost on free 1/16 steps next to each snare hit.")
@click.option("--seed", type=int, default=0, show_default=True,
              help="Seed for pattern probabilities, humanize and ghost notes.")
@click.option("--probability", type=click.Choice(["seeded", "all"]), default="seeded",
              show_default=True, help="Pattern steps with a chance: roll per --seed, or play all.")
@click.option("--overwrite", is_flag=True)
@json_option
@click.pass_context
@handled
def midi_create(ctx, output, sequences, tempo, time_signature, program, title, track_names,
                beats, velocity, chord_octave, middle_c, track_programs, drum_kits, drum_names,
                drums, key, patterns, bars, swing, humanize_ms, humanize_velocity, ghost_notes,
                seed, probability, overwrite):
    """Write a deterministic type-1 .mid file to OUTPUT (--notes, --drums and/or --pattern)."""
    emit(ctx, midi_mod.create_midi(output, list(sequences), tempo, time_signature, program, title,
                                   list(track_names) or None, beats, velocity, chord_octave,
                                   middle_c, overwrite, list(drums), list(track_programs) or None,
                                   list(drum_kits) or None, list(drum_names) or None, key=key,
                                   patterns=list(patterns), bars=bars, swing=swing,
                                   humanize_ms=humanize_ms, humanize_velocity=humanize_velocity,
                                   ghost_notes=ghost_notes, seed=seed, probability=probability),
         "MIDI file written")


@midi.command("pattern")
@click.argument("item")
@click.option("--middle-c", type=click.Choice(["C4", "C3"]), default="C4", show_default=True)
@json_option
@click.pass_context
@handled
def midi_pattern(ctx, item, middle_c):
    """Decode a Step Sequencer pattern: rows, pitches, step grid ('x' hit, '-' tie)."""
    from cli_anything.logic_pro.core import patterns as pat_mod

    emit(ctx, pat_mod.describe(pat_mod.resolve_pattern(item), middle_c))


@midi.command("pattern-region")
@click.argument("item")
@click.option("--track", type=int, required=True, help="Track (1-based) with no region at --at.")
@click.option("--at", "bar", type=int, default=1, show_default=True, help="Start bar.")
@json_option
@click.pass_context
@handled
def midi_pattern_region(ctx, item, track, bar):
    """Make a 4-bar pattern region in Logic and load a Step Sequencer pattern into it.

    Needs 'Create Pattern Region/Cell' on ⌃⌥⇧⌘P in Logic's Key Commands."""
    from cli_anything.logic_pro.core import stepseq

    session = _session(ctx)
    made = stepseq.create_region(session, track, bar)
    emit(ctx, {**made, **stepseq.load_pattern(session, item)}, "Pattern region made")


@midi.command("pattern-diff")
@click.argument("item")
@click.argument("export_path", type=click.Path(exists=True, dir_okay=False))
@click.option("--beats", type=float, default=None, help="Region length (default: one loop).")
@click.option("--key", default=None, help="Project key the export was made in, e.g. 'A major'.")
@click.option("--start-bar", type=int, default=1, show_default=True, help="Region start bar (4/4).")
@json_option
@click.pass_context
@handled
def midi_pattern_diff(ctx, item, export_path, beats, key, start_bar):
    """Diff a pattern's rendering against a MIDI file Logic exported from its pattern region."""
    from cli_anything.logic_pro.core import patterns as pat_mod

    emit(ctx, pat_mod.compare_with_export(pat_mod.resolve_pattern(item), export_path, beats, key,
                                          start_beat=4.0 * (start_bar - 1)))


@midi.command("progressions")
@click.option("--genre", default=None, help="One genre (trap, lofi, house, pop …).")
@click.option("--key", default=None, help="Spell the chords in a key ('G minor', 'Eb').")
@json_option
@click.pass_context
@handled
def midi_progressions(ctx, genre, key):
    """Chord-progression bank per genre (Roman numerals; chord names with --key)."""
    from cli_anything.logic_pro.core import theory

    emit(ctx, {"progressions": theory.progressions(genre, key)})


@midi.command("inspect")
@click.argument("path")
@json_option
@click.pass_context
@handled
def midi_inspect(ctx, path):
    """Validate and summarize a .mid file (tempo, meter, tracks, notes, duration)."""
    emit(ctx, midi_mod.inspect_midi(path))


@midi.command("import")
@click.argument("path")
@click.option("--new-project", is_flag=True,
              help="Open as a new Logic project (Automation only) instead of importing.")
@click.option("--import-tempo", is_flag=True,
              help="Answer Logic's 'Import Tempo' prompt with yes (default: keep project tempo).")
@click.option("--at", "bar", type=int, default=None,
              help="Start the region at this bar (into the current project; confirmed by readback).")
@click.option("--track", type=int, default=None,
              help="With --at: move the region onto this existing track (Edit > Cut / Paste).")
@json_option
@click.pass_context
@handled
def midi_import(ctx, path, new_project, import_tempo, bar, track):
    """Bring a .mid into Logic Pro."""
    if track is not None and bar is None:
        raise click.UsageError("--track needs --at BAR")
    if bar is not None:
        if new_project:
            raise click.UsageError("--at places into the current project; drop --new-project")
        emit(ctx, midi_mod.place_midi(_session(ctx), path, bar, track), "MIDI placed")
        return
    emit(ctx, midi_mod.import_midi(_session(ctx), path, new_project, import_tempo), "MIDI imported")


@midi.command("export")
@click.argument("output")
@click.option("--scope", type=click.Choice(sorted(midi_mod.EXPORT_MENU_ITEMS)), default="all",
              show_default=True)
@json_option
@click.pass_context
@handled
def midi_export(ctx, output, scope):
    """Export MIDI from Logic (File > Export) and verify the written file."""
    emit(ctx, midi_mod.export_midi(_session(ctx), output, scope), "MIDI exported")


# ── audio ──────────────────────────────────────────────────────────────


@cli.group()
def audio():
    """Import audio and bounce the project (needs Accessibility)."""


@audio.command("import")
@click.argument("path")
@click.option("--track", "track", type=int, default=None,
              help="Audio track index (1-based). Default: the last track, or a new audio track.")
@click.option("--bar", type=click.IntRange(1, 9999), default=None,
              help="Bar to place the region at (playhead moves there first). Default: playhead.")
@json_option
@click.pass_context
@handled
def audio_import(ctx, path, track, bar):
    """Import a WAV/AIFF/CAF file into the current project; the region is read back."""
    emit(ctx, audio_mod.import_audio(_session(ctx), path, track=track, bar=bar), "Audio imported")


@audio.command("bounce")
@click.argument("output")
@click.option("--format", "file_type", type=click.Choice(sorted(audio_mod.BOUNCE_FILE_TYPES)),
              default=None, help="PCM file type. Default: from OUTPUT's extension, else wav.")
@click.option("--bit-depth", type=click.Choice(["8", "16", "24", "32"]), default="24",
              show_default=True, help="32 = 32-bit float.")
@click.option("--sample-rate", type=click.Choice([str(r) for r in audio_mod.BOUNCE_SAMPLE_RATES]),
              default=None, help="Hz. Default: the dialog's proposal, the project rate (reported in settings).")
@click.option("--normalize", type=click.Choice(sorted(audio_mod.BOUNCE_NORMALIZE)), default="off",
              show_default=True)
@click.option("--mp3", is_flag=True, help="Also write an MP3 (the dialog's MP3 settings) alongside.")
@click.option("--start", "start_bar", type=click.IntRange(1, 9999), default=None,
              help="First bar of the bounce range. Default (with no --end either): the whole song, "
                   "bar 1 to the end of the last region.")
@click.option("--end", "end_bar", type=click.IntRange(2, 10000), default=None,
              help="Bar where the bounce range ends (exclusive).")
@click.option("--logic-range", is_flag=True,
              help="Keep Logic's proposed range (it follows the cycle area or selection).")
@click.option("--timeout", type=float, default=600.0, show_default=True)
@json_option
@click.pass_context
@handled
def audio_bounce(ctx, output, file_type, bit_depth, sample_rate, normalize, mp3, start_bar,
                 end_bar, logic_range, timeout):
    """Bounce Project or Section to OUTPUT with explicit settings; verify the file."""
    emit(ctx, audio_mod.bounce(
        _session(ctx), output, timeout, file_type=file_type, bit_depth=int(bit_depth),
        sample_rate=int(sample_rate) if sample_rate else None, normalize=normalize, mp3=mp3,
        start_bar=start_bar, end_bar=end_bar, logic_range=logic_range), "Bounced")


@audio.command("inspect")
@click.argument("path")
@json_option
@click.pass_context
@handled
def audio_inspect(ctx, path):
    """Detect format from the header; for WAV also report peak/RMS dBFS and duration."""
    emit(ctx, audio_mod.describe_audio(path))


@audio.command("stems")
@click.argument("out_dir")
@click.option("--timeout", type=float, default=600.0, show_default=True)
@json_option
@click.pass_context
@handled
def audio_stems(ctx, out_dir, timeout):
    """Export every track as its own audio file (File > Export > All Tracks as Audio Files…)."""
    emit(ctx, audio_mod.export_stems(_session(ctx), out_dir, timeout), "Stems exported")


VERIFY_MESSAGES = {
    "verified": "All parts verified",
    "audible only": "Every track is audible (no --midi: notes not checked)",
    "incomplete": "Verification INCOMPLETE: some parts have no evidence (see unverified, inconclusive)",
    "failed": "Verification FAILED",
}
BUILD_MESSAGES = {
    "verified": "Built and verified",
    "not verified": "Built, NOT verified (--no-verify)",
    "incomplete": "Built; verification INCOMPLETE (see verify.unverified, verify.inconclusive)",
    "failed": "Built; verification FAILED",
}


@audio.command("verify")
@click.option("--midi", "midi_path", default=None,
              help="The .mid the project was built from: enables per-drum-piece and pitch checks.")
@click.option("--out", "out_dir", default=None, help="Empty folder for the stems (default: harness home).")
@click.option("--strict", is_flag=True, help="Exit with code 4 when any check fails.")
@click.option("--key", default=None,
              help="Song key for placed loops ('G minor'); default: each loop's own key.")
@click.option("--timeout", type=float, default=600.0, show_default=True)
@json_option
@click.pass_context
@handled
def audio_verify(ctx, midi_path, out_dir, strict, key, timeout):
    """Prove every track is audible and sounds like its part (stems + analysis)."""
    res = audio_mod.verify(_session(ctx), midi_path, out_dir, timeout, key=key)
    emit(ctx, res, VERIFY_MESSAGES[res["state"]])
    if strict and not res["passed"]:
        sys.exit(4)


@audio.command("analyze")
@click.argument("path")
@click.option("--midi", "midi_path", default=None, help="MIDI file with the part's notes.")
@click.option("--midi-track", type=int, default=None,
              help="Which MIDI note track (1-based, conductor not counted) this audio renders.")
@json_option
@click.pass_context
@handled
def audio_analyze(ctx, path, midi_path, midi_track):
    """Profile one audio file; with --midi/--midi-track also run the part checks."""
    from cli_anything.logic_pro.core import analysis
    mt = None
    if midi_path:
        tracks = analysis.midi_note_onsets(midi_path)
        if midi_track is None and len(tracks) == 1:
            midi_track = 1
        if midi_track is None or not 1 <= midi_track <= len(tracks):
            raise ValueError(f"--midi-track must be 1..{len(tracks)} for {midi_path}")
        mt = tracks[midi_track - 1]
    emit(ctx, analysis.analyze_stem(os.path.realpath(os.path.expanduser(path)), mt))


# ── sounds (library catalogue) ─────────────────────────────────────────


@cli.group()
def sounds():
    """Search Logic's installed library: kits, patches, Apple Loops, Session Players, patterns."""


@sounds.command("index")
@click.option("--skip-file-check", is_flag=True, help="Do not stat every loop file (faster).")
@json_option
@click.pass_context
@handled
def sounds_index(ctx, skip_file_check):
    """(Re)build the catalogue (~40 s). Searches rebuild it automatically when sources change."""
    from cli_anything.logic_pro.core import catalog
    emit(ctx, catalog.build(check_loop_files=not skip_file_check), "Catalogue built")


@sounds.command("search")
@click.argument("query", required=False, default="")
@click.option("--type", "types", multiple=True,
              type=click.Choice(["kit", "patch", "loop", "session_player", "pattern", "kit_piece",
                                 "template", "preset"]), help="Restrict to item types (repeatable).")
@click.option("--genre", default=None, help="hip hop, boom bap, trap, lofi, r&b, house, techno, edm, …")
@click.option("--instrument", default=None, help="Drums, Bass, Keyboards, Synthesizer, Guitars, …")
@click.option("--key", default=None, help="Loops in a key: 'G minor', 'Gm', 'F# major'.")
@click.option("--bpm", default=None, help="Tempo: '90' (±5) or '80-95'.")
@click.option("--loop-kind", type=click.Choice(["audio", "midi", "step"]), default=None)
@click.option("--include-incomplete", is_flag=True, help="Also list items whose samples are missing.")
@click.option("--include-one-shots", is_flag=True)
@click.option("--limit", type=int, default=20, show_default=True)
@json_option
@click.pass_context
@handled
def sounds_search(ctx, query, types, genre, instrument, key, bpm, loop_kind, include_incomplete,
                  include_one_shots, limit):
    """Find sounds by text and filters, e.g. sounds search "808" --type kit --genre trap."""
    from cli_anything.logic_pro.core import catalog
    res = catalog.search(query, list(types), genre, instrument, key, bpm, loop_kind,
                         include_incomplete, include_one_shots, limit)
    if _is_json(ctx):
        emit(ctx, res)
        return
    click.echo(f"  {res['total']} match(es); showing {len(res['results'])}")
    for r in res["results"]:
        detail = " ".join(str(x) for x in (r.get("key"), f"{r['tempo']:g} BPM" if r.get("tempo") else None,
                                            r.get("loop_kind")) if x)
        flag = "" if r["complete"] is not False else click.style(" [missing samples]", fg="red")
        click.echo(f"  {click.style(r['type'], fg='bright_black'):<24} {r['name']}"
                   f"  {click.style(r['category'] or '', fg='bright_black')}"
                   f"{'  ' + detail if detail else ''}{flag}")
        click.echo(f"      {click.style(r['id'], fg='bright_black')}")


@sounds.command("info")
@click.argument("item")
@json_option
@click.pass_context
@handled
def sounds_info(ctx, item):
    """Full record for an item id (from search) or exact name: pads, tags, styles, file path."""
    from cli_anything.logic_pro.core import catalog
    emit(ctx, catalog.info(item))


@sounds.command("load")
@click.argument("item")
@click.option("--track", "track", type=int, default=None,
              help="Track index (1-based). Default: the track selected in Logic.")
@click.option("--allow-incomplete", is_flag=True,
              help="Try even if the catalogue says samples are missing.")
@json_option
@click.pass_context
@handled
def sounds_load(ctx, item, track, allow_incomplete):
    """Load a kit or patch (catalogue id or exact name) onto a track via the Library pane."""
    from cli_anything.logic_pro.core import library
    emit(ctx, library.load_sound(_session(ctx), item, track=track,
                                 allow_incomplete=allow_incomplete), "Sound loaded")


@sounds.command("octave")
@click.argument("item")
@click.option("--role", type=click.Choice(["bass", "keys", "motif", "counter", "pad"]),
              default="keys", show_default=True,
              help="Where the probe note is written: bass C2, others C4.")
@json_option
@click.pass_context
@handled
def sounds_octave(ctx, item, role):
    """Measure how many octaves ITEM sounds from its written notes (scratch project, four notes)
    and cache it; `song build` then writes parts with that sound in the right octave. Needs Logic
    with no document open (~40 s)."""
    from cli_anything.logic_pro.core import octave
    emit(ctx, octave.measure(_session(ctx), item, role), "Octave measured")


@sounds.command("place")
@click.argument("item")
@click.option("--bar", type=click.IntRange(1, 9999), required=True, help="Bar the loop starts at.")
@click.option("--track", "track", type=int, default=None,
              help="Audio track index (1-based). Default: a new audio track.")
@click.option("--as-midi", is_flag=True,
              help="MIDI loops: place the notes on a new instrument track (editable) instead of "
                   "the loop's rendered audio.")
@click.option("--patch", default=None, help="With --as-midi: library patch to load (default: chosen "
                                            "from the loop's embedded name or category).")
@click.option("--transpose", type=click.IntRange(-24, 24), default=0,
              help="With --as-midi: semitones to transpose the notes.")
@json_option
@click.pass_context
@handled
def sounds_place(ctx, item, bar, track, as_midi, patch, transpose):
    """Place an Apple Loop (catalogue id or exact name) at --bar; it follows the project tempo."""
    from cli_anything.logic_pro.core import loops
    emit(ctx, loops.place_loop(_session(ctx), item, bar, track=track, as_midi=as_midi,
                               patch=patch, transpose=transpose), "Loop placed")


@sounds.command("stats")
@json_option
@click.pass_context
@handled
def sounds_stats(ctx):
    """Counts by type and genre, plus incomplete items and build time."""
    from cli_anything.logic_pro.core import catalog
    emit(ctx, catalog.stats())


# ── genres (C5 profiles) ───────────────────────────────────────────────


@cli.group()
def genres():
    """Genre profiles: tempo, swing, kits, patches, loops, patterns, progressions, arrangement."""


@genres.command("list")
@json_option
@click.pass_context
@handled
def genres_list(ctx):
    """The available profiles."""
    from cli_anything.logic_pro.core import genres as g
    emit(ctx, {"genres": g.list_profiles()})


@genres.command("show")
@click.argument("name")
@click.option("--examples", default=5, show_default=True, type=int, help="Example loops per query.")
@json_option
@click.pass_context
@handled
def genres_show(ctx, name, examples):
    """NAME's profile, checked against the installed library (only real, complete sounds)."""
    from cli_anything.logic_pro.core import genres as g
    emit(ctx, g.resolve(g.load_profile(name), examples=examples))


# ── surface (D0: Mackie Control over a virtual MIDI port) ─────────────


@cli.group()
def surface():
    """Read and set the mixer as a Mackie Control (virtual MIDI port; no Accessibility)."""


@surface.command("status")
@click.option("--no-levels", is_flag=True, help="Skip touching each fader to read its dB level.")
@click.option("--timeout", default=45.0, show_default=True, type=float)
@json_option
@click.pass_context
@handled
def surface_status_cmd(ctx, no_levels, timeout):
    """Every strip (1..total, then St Out and Master): LCD name, fader level (dB), mute/solo/rec."""
    from cli_anything.logic_pro.core import mcu
    emit(ctx, mcu.surface_status(timeout, levels=not no_levels))


@surface.command("fader", context_settings={"ignore_unknown_options": True})
@click.argument("strip", type=int)
@click.argument("db", type=float)
@click.option("--timeout", default=45.0, show_default=True, type=float)
@json_option
@click.pass_context
@handled
def surface_fader_cmd(ctx, strip, db, timeout):
    """Set STRIP's (as numbered by `surface status`) fader to DB; Logic reads it back."""
    from cli_anything.logic_pro.core import mcu
    emit(ctx, mcu.surface_fader(strip, db, timeout))


@surface.command("set")
@click.argument("strip", type=int)
@click.argument("kind", type=click.Choice(["mute", "solo", "rec"]))
@click.argument("state", type=click.Choice(["on", "off"]))
@click.option("--timeout", default=45.0, show_default=True, type=float)
@json_option
@click.pass_context
@handled
def surface_set_cmd(ctx, strip, kind, state, timeout):
    """Turn STRIP's mute/solo/rec on or off (confirmed by Logic's LED)."""
    from cli_anything.logic_pro.core import mcu
    emit(ctx, mcu.surface_button(strip, kind, state == "on", timeout))


# ── mix (1.3: channel strips by Logic track number, over the surface) ──


@cli.group()
def mix():
    """Volume, pan, mute, solo, sends and inserts per track (Logic's track numbers), read back from Logic."""


@mix.command("status")
@click.option("--no-levels", is_flag=True, help="Skip touching each fader to read its dB level.")
@click.option("--no-sends", is_flag=True, help="Skip reading send slots (destination, level).")
@click.option("--no-inserts", is_flag=True, help="Skip reading insert slots.")
@click.option("--timeout", default=45.0, show_default=True, type=float)
@json_option
@click.pass_context
@handled
def mix_status_cmd(ctx, no_levels, no_sends, no_inserts, timeout):
    """Every track: volume (dB), pan, mute, solo, sends, inserts; then Aux, St Out, Master."""
    from cli_anything.logic_pro.core import mix as mix_mod
    emit(ctx, mix_mod.mix_status(timeout, levels=not no_levels, sends=not no_sends,
                                 inserts=not no_inserts))


def _send_level(value):
    import math
    if value is None:
        return None
    if str(value).strip().lower() in ("-inf", "off", "-oo"):
        return -math.inf
    try:
        db = float(value)
    except ValueError:
        raise click.BadParameter("a level in dB (e.g. -10), or -inf / off")
    if db > 6.0:
        raise click.BadParameter("at most +6 dB (Logic's send knob)")
    return db


@mix.command("send")
@click.argument("track", type=int)
@click.option("--bus", type=click.IntRange(1, 256), help="Point the send at Bus N (Logic creates "
              "an Aux strip for a bus that has none).")
@click.option("--level", help="Send level in dB (at most +6), or -inf / off.")
@click.option("--slot", type=click.IntRange(1, 8), default=1, show_default=True, help="Send slot.")
@click.option("--remove", is_flag=True, help="Remove the send in SLOT.")
@click.option("--timeout", default=45.0, show_default=True, type=float)
@json_option
@click.pass_context
@handled
def mix_send_cmd(ctx, track, bus, level, slot, remove, timeout):
    """Set TRACK's (Logic's number) send SLOT: its bus and/or level, read back from Logic.
    Exits 4 if a value does not read back as requested."""
    from cli_anything.logic_pro.core import mix as mix_mod
    try:
        db = _send_level(level)
    except click.BadParameter as e:
        e.param_hint = "'--level'"
        raise
    result = mix_mod.mix_send(track, bus=bus, level=db, slot=slot, remove=remove, timeout=timeout)
    emit(ctx, {**result, "ok": result["verified"]})
    if not result["verified"]:
        sys.exit(4)


@mix.command("insert")
@click.argument("target")
@click.argument("plugin")
@click.option("--slot", type=click.IntRange(1, 8), default=1, show_default=True, help="Insert slot (must be empty).")
@click.option("--timeout", default=45.0, show_default=True, type=float)
@json_option
@click.pass_context
@handled
def mix_insert_cmd(ctx, target, plugin, slot, timeout):
    """Insert PLUGIN (e.g. ChromaVerb) on TARGET: a track number, or a strip name from
    `mix status` such as "Aux 1". Refuses an occupied slot; exits 4 if it does not read back."""
    from cli_anything.logic_pro.core import mix as mix_mod
    result = mix_mod.mix_insert(target, plugin, slot=slot, timeout=timeout)
    emit(ctx, {**result, "ok": result["verified"]})
    if not result["verified"]:
        sys.exit(4)


@mix.command("set")
@click.argument("track", type=int)
@click.option("--volume", type=float, help="Fader level in dB (e.g. -6).")
@click.option("--pan", type=click.IntRange(-64, 63), help="Pan, -64 (left) .. 0 .. 63 (right).")
@click.option("--mute/--unmute", default=None)
@click.option("--solo/--unsolo", default=None)
@click.option("--timeout", default=45.0, show_default=True, type=float)
@json_option
@click.pass_context
@handled
def mix_set_cmd(ctx, track, volume, pan, mute, solo, timeout):
    """Set TRACK's (Logic's number) volume/pan/mute/solo; each value is read back from Logic.
    Exits 4 if a value does not read back as requested."""
    from cli_anything.logic_pro.core import mix as mix_mod
    result = mix_mod.mix_set(track, volume=volume, pan=pan, mute=mute, solo=solo, timeout=timeout)
    emit(ctx, {**result, "ok": result["verified"]})
    if not result["verified"]:
        sys.exit(4)


@cli.group()
def fx():
    """Plug-ins on a track or strip, over the Mackie Control (no plug-in window): add one,
    list its parameters, set one with readback."""


@fx.command("add")
@click.argument("target")
@click.argument("plugin")
@click.option("--slot", type=click.IntRange(1, 8), default=1, show_default=True, help="Insert slot (must be empty).")
@click.option("--timeout", default=45.0, show_default=True, type=float)
@json_option
@click.pass_context
@handled
def fx_add_cmd(ctx, target, plugin, slot, timeout):
    """Insert PLUGIN (Logic's insert-list name, e.g. "Channel EQ") on TARGET: a track number, or
    a strip name from `mix status` such as "Aux 1". Same as `mix insert`; exits 4 if it does
    not read back."""
    from cli_anything.logic_pro.core import mix as mix_mod
    result = mix_mod.mix_insert(target, plugin, slot=slot, timeout=timeout)
    emit(ctx, {**result, "ok": result["verified"]})
    if not result["verified"]:
        sys.exit(4)


@fx.command("params")
@click.argument("target")
@click.option("--slot", type=click.IntRange(1, 8), default=1, show_default=True, help="Insert slot.")
@click.option("--timeout", default=45.0, show_default=True, type=float)
@json_option
@click.pass_context
@handled
def fx_params_cmd(ctx, target, slot, timeout):
    """List every parameter (index, page, LCD name, value) of the plug-in on insert SLOT of
    TARGET (track number or strip name)."""
    from cli_anything.logic_pro.core import mix as mix_mod
    emit(ctx, {"ok": True, **mix_mod.fx_params(target, slot=slot, timeout=timeout)})


@fx.command("set", context_settings={"ignore_unknown_options": True})
@click.argument("target")
@click.argument("param")
@click.argument("value")
@click.argument("more", nargs=-1)
@click.option("--slot", type=click.IntRange(1, 8), default=1, show_default=True, help="Insert slot.")
@click.option("--timeout", default=45.0, show_default=True, type=float)
@json_option
@click.pass_context
@handled
def fx_set_cmd(ctx, target, param, value, more, slot, timeout):
    """Set PARAM (LCD name from `fx params`, e.g. Pea1Ga, or its index) of the plug-in on insert
    SLOT of TARGET to VALUE: a number in Logic's unit (-6, 1000, 3.9) lands on the nearest step;
    text ("Off", "24 dB/Oct") is browsed to. Read back from Logic; exits 4 if it does not match.
    A negative VALUE needs no "--": fx set 1 Pea1Ga -6

    More PARAM VALUE pairs set them all in one opening of the plug-in (much faster than one call
    each): fx set 1 LoCutF 180 HiShGa -8 Pea2F 900. An unknown PARAM fails before anything turns."""
    from cli_anything.logic_pro.core import mix as mix_mod
    if len(more) % 2:
        raise click.UsageError(f"{more[-1]!r} has no value: give PARAM VALUE pairs.")
    if more:
        pairs = [(param, value), *zip(more[::2], more[1::2])]
        result = mix_mod.fx_set_many(target, pairs, slot=slot, timeout=timeout)
    else:
        result = mix_mod.fx_set(target, param, value, slot=slot, timeout=timeout)
    emit(ctx, {**result, "ok": result["verified"]})
    if not result["verified"]:
        sys.exit(4)


@surface.command("pan")
@click.argument("strip", type=int)
@click.argument("value", type=click.IntRange(-64, 63))
@click.option("--timeout", default=45.0, show_default=True, type=float)
@json_option
@click.pass_context
@handled
def surface_pan_cmd(ctx, strip, value, timeout):
    """Set STRIP's pan (-64..63) with its V-Pot; Logic reads it back."""
    from cli_anything.logic_pro.core import mcu
    emit(ctx, mcu.surface_pan(strip, value, timeout))


# ── session ────────────────────────────────────────────────────────────


@cli.group()
def session():
    """Harness session state with 50-level undo/redo."""


@session.command("status")
@json_option
@click.pass_context
@handled
def session_status(ctx):
    """Show the persisted session state."""
    emit(ctx, _session(ctx).to_dict())


@session.command("undo")
@json_option
@click.pass_context
@handled
def session_undo(ctx):
    """Revert the last harness state change (does not touch Logic)."""
    s = _session(ctx)
    label = s.undo()
    emit(ctx, {"undone": label, "state": s.to_dict()}, f"Undid: {label}")


@session.command("redo")
@json_option
@click.pass_context
@handled
def session_redo(ctx):
    """Re-apply the last undone harness state change."""
    s = _session(ctx)
    label = s.redo()
    emit(ctx, {"redone": label, "state": s.to_dict()}, f"Redid: {label}")


@session.command("history")
@json_option
@click.pass_context
@handled
def session_history(ctx):
    """List undo/redo labels."""
    emit(ctx, _session(ctx).history())


@session.command("reset")
@json_option
@click.pass_context
@handled
def session_reset(ctx):
    """Reset state to defaults (undoable)."""
    s = _session(ctx)
    s.reset()
    emit(ctx, s.to_dict(), "Session reset")


# ── REPL ───────────────────────────────────────────────────────────────

REPL_COMMANDS = {
    "doctor": "Check install + macOS permissions",
    "launch": "Start Logic and close launch popups",
    "sounds index|search|info|stats": "Search kits, patches, loops, Session Players",
    "project new|open|save|close|info|list": "Project lifecycle (Automation only)",
    "transport play|stop|toggle|record|goto|position|status": "Transport (Accessibility)",
    "track add|list|select": "Tracks (Accessibility)",
    "midi create|inspect|import|export": "Standard MIDI Files",
    "audio import|bounce|inspect|stems|verify|analyze": "Audio, stems, verification",
    "session status|undo|redo|history|reset": "Harness state + undo/redo",
    "help / quit": "Show this help / exit",
}


@cli.command()
@click.pass_context
def repl(ctx):
    """Interactive REPL (default when no subcommand is given)."""
    from cli_anything.logic_pro.utils.repl_skin import ReplSkin

    skin = ReplSkin("logic_pro", version=__version__)
    skin.print_banner()
    pt_session = skin.create_prompt_session()
    root = ctx.find_root().obj
    while True:
        try:
            state = Session(root.get("session_file")).state
            line = skin.get_input(pt_session, project_name=state.get("project_name") or "",
                                  modified=bool(state.get("dirty")))
        except (EOFError, KeyboardInterrupt):
            skin.print_goodbye()
            break
        if not line:
            continue
        if line.lower() in ("quit", "exit", "q"):
            skin.print_goodbye()
            break
        if line.lower() == "help":
            skin.help(REPL_COMMANDS)
            continue
        try:
            args = shlex.split(line)
        except ValueError as exc:
            skin.error(f"Parse error: {exc}")
            continue
        if root.get("json") and "--json" not in args:
            args = ["--json"] + args
        if root.get("session_file"):
            args = ["--session-file", root["session_file"]] + args
        try:
            cli.main(args, prog_name="cli-anything-logic-pro", standalone_mode=False)
        except SystemExit:
            pass
        except click.exceptions.UsageError as exc:
            skin.error(f"Usage error: {exc}")
        except click.exceptions.Abort:
            pass
        except Exception as exc:  # noqa: BLE001 - keep the REPL alive
            skin.error(f"{type(exc).__name__}: {exc}")


def main() -> None:
    cli(obj={})


if __name__ == "__main__":
    main()
