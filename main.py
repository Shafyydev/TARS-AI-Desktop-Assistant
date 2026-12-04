import os
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
import sys
import time
import argparse
from pathlib import Path
from typing import Optional
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.prompt import Prompt

from core.brain import TARSAgent, is_affirmative
from core.voice_speaker import VoiceSpeaker
from core.voice_listener import VoiceListener

# Set console window title so TARS can refocus it after browser searches.
try:
    import ctypes
    ctypes.windll.kernel32.SetConsoleTitleW("TARS")
except Exception:
    pass
import tools

# Set UTF-8 encoding for Windows console
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

console = Console(force_terminal=True)

TARS_BANNER = """
 ████████╗ █████╗ ██████╗ ███████╗
 ╚══██╔══╝██╔══██╗██╔══██╗██╔════╝
    ██║   ███████║██████╔╝███████╗
    ██║   ██╔══██║██╔══██╗╚════██║
    ██║   ██║  ██║██║  ██║███████║
    ╚═╝   ╚═╝  ╚═╝╚═╝  ╚═╝╚══════╝
    Tactical Autonomous Robotic System
"""


def render_hud(agent: TARSAgent) -> None:
    """Renders the futuristic status dashboard."""
    console.print(Panel(Text(TARS_BANNER, style="bold cyan"), border_style="cyan", expand=False))
    
    # System Telemetry Table
    telemetry = tools.get_system_telemetry()
    p = agent.settings.get("personality", {})

    grid = Table.grid(expand=True)
    grid.add_column(justify="left")
    grid.add_column(justify="right")

    info_table = Table(show_header=False, border_style="dim", box=None)
    info_table.add_column(style="cyan")
    info_table.add_column(style="white")

    info_table.add_row("Status", "[bold green]ONLINE & ARMED[/bold green]")
    info_table.add_row("Honesty Matrix", f"{int(p.get('honesty', 0.90) * 100)}%")
    info_table.add_row("Humor Matrix", f"{int(p.get('humor', 0.75) * 100)}%")
    info_table.add_row("Sarcasm Matrix", f"{int(p.get('sarcasm', 0.60) * 100)}%")
    info_table.add_row("CPU Load", f"{telemetry.get('cpu_load_percent')}%")
    info_table.add_row("RAM Used", f"{telemetry.get('ram_used_gb')} / {telemetry.get('ram_total_gb')} GB ({telemetry.get('ram_usage_percent')}%)")
    info_table.add_row("Battery", str(telemetry.get('battery')))

    console.print(Panel(info_table, title="[bold cyan]SYSTEM TELEMETRY & MATRICES[/bold cyan]", border_style="cyan"))


def list_microphones() -> None:
    """Lists all detected microphone devices with their system indices."""
    import speech_recognition as sr
    console.print("\n[bold cyan]🎙️  Available Audio Input Devices (Microphones):[/bold cyan]\n")
    mics = sr.Microphone.list_microphone_names()
    table = Table(border_style="cyan", show_header=True)
    table.add_column("Index", style="yellow", justify="right")
    table.add_column("Device Name", style="white")
    for i, name in enumerate(mics):
        table.add_row(str(i), name)
    console.print(table)
    console.print("\n[dim]To use a specific microphone, run:[/dim] [bold green]python main.py --voice --mic-index <Index>[/bold green]\n")


def test_microphone(language: Optional[str] = None, mic_index: Optional[int] = None) -> None:
    """Runs an instant microphone and speech-to-text benchmark."""
    console.print("\n[bold yellow]🎙️  Testing Microphone & Speech Recognition...[/bold yellow]")
    listener = VoiceListener(language=language, mic_index=mic_index)
    if not listener._recognizer or not listener._microphone:
        console.print("[bold red]❌ Microphone failed to initialize. Check Windows audio settings.[/bold red]")
        return

    console.print(f"[dim cyan]Acoustic Model: [bold white]{listener.language}[/bold white][/dim cyan]")
    console.print("[dim cyan]Calibrating ambient acoustics...[/dim cyan]")
    thresh = listener.calibrate(duration=0.8)
    console.print(f"[green]✓ Ambient energy threshold set to: {int(thresh)} (Adaptive VAD active)[/green]")

    console.print("\n[bold green]Speak something into your microphone now (e.g. 'Hello TARS' or 'close tab')...[/bold green]")
    t0 = time.time()
    text, status = listener.listen_once(timeout=8, phrase_time_limit=10)
    elapsed = time.time() - t0

    if text:
        console.print(f"\n[bold green]✓ SUCCESS! Captured in {elapsed:.2f}s:[/bold green] [bold white]\"{text}\"[/bold white]")
        speaker = VoiceSpeaker(fast_voice=True)
        speaker.speak(f"Heard {text}.", blocking=True)
    else:
        console.print(f"\n[bold red]❌ No speech transcribed. Status: {status}[/bold red]")
        console.print("[dim yellow]Tips: Check your Windows Default Microphone volume or run with --list-mics.[/dim yellow]")


def run_diagnostics() -> None:
    """Runs comprehensive startup validation, hardware, LLM, memory, and subsystem checks."""
    from core.config_loader import validate_startup_config
    from core.llm_provider import LLMProvider
    from core.memory import MemoryStore
    from tools.browser_automation import get_browser_session_status

    console.print("[bold yellow]Running TARS Core Tool & Operations Diagnostics...[/bold yellow]\n")

    cfg_status = validate_startup_config()
    cfg_color = "green" if cfg_status["valid"] else "red"
    cfg_sum = cfg_status["summary"]
    console.print(
        f"[{cfg_color}][+] Startup Config: valid={cfg_status['valid']} "
        f"(provider={cfg_sum.get('provider')}, timeout={cfg_sum.get('powershell_timeout_seconds')}s, "
        f"strict={cfg_sum.get('safety_strict_mode')})[/]"
    )
    for err in cfg_status["errors"]:
        console.print(f"[red]    [error] {err}[/red]")
    for warn in cfg_status["warnings"]:
        console.print(f"[yellow]    [warn] {warn}[/yellow]")

    # 1. PowerShell Test
    ps_res = tools.run_powershell("Write-Output 'PowerShell Subsystem Operational'")
    console.print(f"[{'green' if ps_res['success'] else 'red'}][+] PowerShell Engine: {ps_res.get('stdout') or ps_res.get('stderr')}[/]")

    # 2. Telemetry Test
    telem = tools.get_system_telemetry()
    console.print(f"[green][+] Hardware Sensors: CPU {telem['cpu_load_percent']}%, RAM {telem['ram_usage_percent']}%, Battery: {telem['battery']}[/green]")

    # 3. LLM & Vision Capability Check (no paid API calls executed)
    llm = LLMProvider()
    cap = llm.capabilities()
    fb = ", ".join(p.provider for p in TARSAgent().orchestrator._get_fallback_providers()) or "none"
    console.print(
        f"[{'green' if llm.available() else 'yellow'}][+] LLM Backend: {llm.provider}/{llm.model} "
        f"available={llm.available()} vision={cap.get('supports_vision')} fallbacks={fb}[/]"
    )

    # 4. Screen & Window Enumeration
    dims = tools.get_screen_dimensions()
    wins = tools.get_running_windows()
    console.print(f"[green][+] Display & Windows: {dims['width']}x{dims['height']} pixels, {len(wins)} active window(s)[/green]")

    # 5. Memory DB & Browser Check
    mem = MemoryStore()
    try:
        console.print(f"[green][+] MemoryStore: SQLite WAL active (schema v{mem.SCHEMA_VERSION})[/green]")
    finally:
        mem.close()
    br = get_browser_session_status()
    console.print(f"[green][+] Browser Integration: mode={br['mode']} brave_found={bool(br['brave_executable'])}[/green]")

    # 6. Voice Synthesizer & Listener Health
    speaker = VoiceSpeaker()
    sp_health = speaker.health_check()
    console.print(
        f"[green][+] Voice Synthesizer: engine={sp_health['tts_engine']} voice='{sp_health['voice_name']}' sapi={sp_health['sapi_available']}[/green]"
    )
    listener = VoiceListener()
    ln_health = listener.health_check()
    console.print(
        f"[{'green' if ln_health['microphone_ready'] else 'yellow'}][+] Voice Listener: "
        f"mic={ln_health['microphone_ready']} lang={ln_health['language']} wake={ln_health['wake_word_engine']}[/]"
    )

    console.print("\n[bold green]Diagnostics complete.[/bold green]")


def main() -> None:
    parser = argparse.ArgumentParser(description="TARS Autonomous Voice-Driven OS Control Agent")
    parser.add_argument("--text-only", action="store_true", help="Silent typed mode: no microphone and no spoken replies")
    parser.add_argument("--voice", "--voice-only", dest="voice_mode", action="store_true", help="Hands-free voice loop (this is the default)")
    parser.add_argument("--text", "--typed", dest="text_mode", action="store_true", help="Type commands instead of speaking (disables the hands-free loop)")
    parser.add_argument("--neural-voice", action="store_true", help="Use cloud neural Edge-TTS voice (higher fidelity, but slower network latency)")
    parser.add_argument("--fast-voice", action="store_true", default=True, help="Use zero-latency native Windows voice for maximum speed (default)")
    parser.add_argument("--language", type=str, default=None, help="Set STT language code (default auto-detected e.g. en-IN or en-US)")
    parser.add_argument("--mic-index", type=int, default=None, help="Select input microphone device index")
    parser.add_argument("--list-mics", action="store_true", help="List all available microphones and exit")
    parser.add_argument("--test-mic", action="store_true", help="Test microphone input and speech recognition")
    parser.add_argument("--hey-tars-config", type=str, default=None,
                        help="Review local evidence and request personalized Hey TARS wake mode")
    parser.add_argument("--diagnostics", action="store_true", help="Run hardware and tool diagnostics")
    parser.add_argument("--dashboard", action="store_true", default=True, help="Launch web dashboard on startup (default)")
    parser.add_argument("--no-dashboard", action="store_true", help="Disable web dashboard on startup")
    args = parser.parse_args()

    # Hands-free voice is the default; --text (or --text-only) switches to typed commands.
    voice_mode = not (args.text_mode or args.text_only)

    if args.list_mics:
        list_microphones()
        sys.exit(0)

    if args.diagnostics:
        run_diagnostics()
        sys.exit(0)

    if args.test_mic:
        test_microphone(language=args.language, mic_index=args.mic_index)
        sys.exit(0)

    personalized_conversation = None
    if args.hey_tars_config and voice_mode:
        try:
            from core.personalized_wake_setup import request_reviewed_engine
            from core.personalized_wake_conversation import PersonalizedWakeConversation
            if not sys.stdin or not sys.stdin.isatty():
                raise ValueError('Hey TARS requires interactive review before voice mode.')
            def _review_wake(snapshot):
                console.print('[yellow]Review Hey TARS readiness evidence before enabling voice wake:[/yellow]')
                console.print(snapshot['evidence_summary'])
                return Prompt.ask('Enable this reviewed Hey TARS configuration?', choices=['y', 'n'], default='n') == 'y'
            engine = request_reviewed_engine(args.hey_tars_config, _review_wake)
            personalized_conversation = PersonalizedWakeConversation(engine)
        except Exception as exc:
            console.print(f'[yellow]Hey TARS unavailable: {exc}. Switching to typed mode.[/yellow]')
            voice_mode = False

    # Initialize TARS Brain & Voice before opening browser so the UI & greeting stay synchronized.
    STARTUP_GREETING = "TARS operational. All systems online."
    import socket as _sock
    import threading
    import webbrowser

    agent = TARSAgent()
    use_fast = not args.neural_voice
    speaker = VoiceSpeaker(fast_voice=use_fast) if not args.text_only else None

    warm_thread = None
    if speaker:
        from core.scheduler import set_alert_callback
        set_alert_callback(lambda msg: speaker.speak(msg, blocking=False))
        if speaker.fast_voice:
            speaker.warmup()
        else:
            # Pre-cache/load static intro audio concurrently while microphone & dashboard spin up
            warm_thread = threading.Thread(target=speaker.warmup, args=(STARTUP_GREETING,), daemon=True)
            warm_thread.start()

    v_cfg = agent.settings.get("voice", {})
    stt_timeout = int(v_cfg.get("stt_timeout", 8))
    stt_phrase_limit = int(v_cfg.get("stt_phrase_time_limit", 10))
    listener = (
        VoiceListener(
            energy_threshold=v_cfg.get("stt_energy_threshold", 250),
            pause_threshold=v_cfg.get("stt_pause_threshold", 0.35),
            language=args.language,
            mic_index=args.mic_index,
            stt_engine=v_cfg.get("stt_engine"),
        )
        if (voice_mode or not args.text_only)
        else None
    )

    _dash_srv = None
    _dash_host, _dash_port = "127.0.0.1", 8765
    if args.dashboard and not args.no_dashboard:
        try:
            import dashboard.server as _dash_srv  # shared in-process state with uvicorn
            _dash_srv.register_voice_runtime(active=bool(voice_mode and listener), speaker=speaker, agent=agent)
            def _start_dashboard():
                try:
                    import uvicorn
                    uvicorn.run(_dash_srv.app, host=_dash_host, port=_dash_port, log_level="warning")
                except Exception as e:
                    console.print(f"[red]Dashboard failed to start: {e}[/red]")
            threading.Thread(target=_start_dashboard, daemon=True).start()
        except Exception as e:
            _dash_srv = None
            console.print(f"[red]Dashboard failed to start: {e}[/red]")

    # Wire Central Confirmation Gate for destructive actions
    def confirm_action(tool_name: str, arguments: dict) -> bool:
        # Speak the tool and its arguments, not just the tool name, so a voice
        # approval is informed rather than reflexive.
        arg_summary = ", ".join(f"{k} {str(v)[:120]}" for k, v in arguments.items()) or "no arguments"
        if voice_mode and speaker and listener:
            speaker.speak(
                f"Confirmation required. {tool_name.replace('_', ' ')} with {arg_summary}. Say yes or no.",
                blocking=True,
            )
            speech, _ = listener.listen_once(timeout=6, phrase_time_limit=4)
            if not (speech or "").strip():
                # Retry once if STT returned nothing (short utterance / mic lag).
                speaker.speak("I did not catch that. Say yes or no.", blocking=True)
                speech, _ = listener.listen_once(timeout=6, phrase_time_limit=4)
            # If the first capture is ambiguous or transcribed as a denial, retry once.
            if (speech or "").strip() and not is_affirmative(speech or ""):
                speaker.speak("Please say yes or no clearly.", blocking=True)
                speech2, _ = listener.listen_once(timeout=6, phrase_time_limit=4)
                if (speech2 or "").strip():
                    speech = speech2
            print(f"[confirm] heard: {speech!r}")
            return is_affirmative(speech or "")
        else:
            ans = Prompt.ask(f"[bold red]CONFIRMATION REQUIRED[/bold red] - Execute [bold yellow]{tool_name}[/bold yellow] ({arg_summary})? (yes/no)", default="no")
            return is_affirmative(ans)

    agent.set_confirmation_callback(confirm_action)

    render_hud(agent)

    if listener and (voice_mode or not args.hey_tars_config):
        with console.status("[dim cyan]Calibrating microphone for room acoustics...[/dim cyan]"):
            listener.calibrate(duration=0.45)

    if warm_thread is not None:
        warm_thread.join(timeout=3.5)

    # Probe LLM & fallback reachability asynchronously so network timeouts never stall launch/greeting.
    def _announce_llm_status():
        try:
            llm = agent.orchestrator.llm
            fallbacks = agent.orchestrator._get_fallback_providers()
            fb_names = ", ".join(p.provider for p in fallbacks)
            if llm.available():
                fb_note = f" (failover ready: {fb_names})" if fb_names else ""
                console.print(f"[dim green]Language model ready:[/dim green] {llm.provider} / {llm.model}{fb_note}")
            elif fb_names:
                console.print(f"[yellow]Primary LLM ({llm.provider}) offline ({llm.unavailable_reason()}); failover ready: {fb_names}[/yellow]")
            else:
                console.print(f"[bold red]Language model offline:[/bold red] {llm.unavailable_reason()}")
        except Exception:
            pass

    if _dash_srv is not None:
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            try:
                with _sock.create_connection((_dash_host, _dash_port), timeout=0.15):
                    break
            except OSError:
                time.sleep(0.05)
        _dash_srv.reset_ui_open_signal()
        from tools.browser_tab_policy import register_dashboard_url
        register_dashboard_url(f"http://{_dash_host}:{_dash_port}")
        webbrowser.open(f"http://{_dash_host}:{_dash_port}", new=2)
        console.print(f"[green][+] Web dashboard: http://{_dash_host}:{_dash_port}[/green]")
        # Synchronize intro voice playback to ~0.5s after dashboard mounts & renders in browser.
        _dash_srv.wait_for_ui_open(timeout=2.5)
        time.sleep(0.45)

    threading.Thread(target=_announce_llm_status, daemon=True).start()

    if speaker:
        # Block on the brief startup greeting in voice mode so the mic does not capture TARS's own speaker output.
        speaker.speak(STARTUP_GREETING, blocking=voice_mode)

    if voice_mode:
        console.print("[bold green]🎙️  HANDS-FREE VOICE CONTROL ENGAGED[/bold green]")
        if personalized_conversation:
            console.print("[dim cyan]Wake-word engine: personalized Hey TARS. Say the wake phrase, then wait for the reply.[/dim cyan]")
        elif listener and listener.wake_detector.is_porcupine_active():
            console.print("[dim cyan]Wake-word engine: Porcupine. Say the configured keyword, then your command.[/dim cyan]")
        else:
            console.print("[dim yellow]Wake-word engine is not configured; commands are transcribed directly. Set PICOVOICE_ACCESS_KEY and TARS_WAKE_KEYWORD_PATH to enable wake-word mode.[/dim yellow]")
        console.print("[white]Just speak. (e.g. [cyan]'open Chrome'[/cyan], [cyan]'open d drive'[/cyan], [cyan]'volume 50'[/cyan], [cyan]'status'[/cyan])[/white]")
        console.print("[dim cyan]⚡ Live Interruption: speak anytime, or tap any key, to cut off speech instantly.[/dim cyan]")
        console.print("[dim white]Say [bold red]'exit'[/bold red] or [bold red]'disarm'[/bold red] to disarm TARS. Add [bold green]--text[/bold green] to type instead.[/dim white]\n")
    else:
        console.print("\n[bold white]Typed mode:[/bold white]")
        console.print(" • Type your instructions directly.")
        console.print(" • Type [bold cyan]'v'[/bold cyan] or [bold cyan]'voice'[/bold cyan] to speak a single command via microphone.")
        console.print(" • Run [bold green]python main.py[/bold green] (no flags) for hands-free voice control.")
        console.print(" • Zero-latency native speech is active by default. (Add [bold green]--neural-voice[/bold green] for cloud Edge-TTS).")
        console.print(" • Type [bold cyan]'exit'[/bold cyan] or [bold cyan]'quit'[/bold cyan] to disarm TARS.\n")

    listening_banner_shown = False
    try:
        while True:
            try:
                user_input = None

                if voice_mode:
                    if _dash_srv and _dash_srv.is_mic_muted():
                        if personalized_conversation:
                            personalized_conversation.end()
                        if listener:
                            listener.close_stream()
                        if listening_banner_shown:
                            console.print("[dim yellow]🔇 Microphone muted from dashboard. Waiting to unmute...[/dim yellow]")
                            listening_banner_shown = False
                        time.sleep(0.25)
                        continue

                    if personalized_conversation:
                        if not listener:
                            console.print('[yellow]Microphone unavailable; switching to typed mode.[/yellow]')
                            voice_mode = False
                            if _dash_srv:
                                _dash_srv.register_voice_runtime(active=False)
                            continue
                        def _wake_acknowledgement():
                            console.print('[bold yellow]Wake phrase recognized. Listening for your command...[/bold yellow]')
                            if speaker:
                                speaker.speak('Yes?', blocking=True)
                        raw_speech, wake_status = personalized_conversation.next_turn(
                            listener, is_muted=lambda: bool(_dash_srv and _dash_srv.is_mic_muted()),
                            stt_timeout=stt_timeout, phrase_time_limit=stt_phrase_limit,
                            mic_index=args.mic_index, on_wake=_wake_acknowledgement)
                        if wake_status == 'unavailable':
                            console.print('[yellow]Hey TARS microphone unavailable; switching to typed mode.[/yellow]')
                            voice_mode = False
                            listener.close_stream()
                            if _dash_srv:
                                _dash_srv.register_voice_runtime(active=False)
                            continue
                        if wake_status == 'ended':
                            if speaker:
                                speaker.speak('Going to sleep.', blocking=True)
                            continue
                        if wake_status != 'command':
                            continue
                        user_input = raw_speech
                        console.print(f'[bold cyan]You said:[/bold cyan] [bold white]"{user_input}"[/bold white]')

                    elif listener and listener.wake_detector.is_porcupine_active():
                        console.print("\n[bold green]🎙️  Waiting for wake word...[/bold green]")
                        if not listener.listen_for_wake_word():
                            continue
                        if _dash_srv and _dash_srv.is_mic_muted():
                            continue
                        console.print("[bold yellow]🎙️  Wake word detected. Listening for command...[/bold yellow]")
                        raw_speech, status = listener.listen_once(timeout=stt_timeout, phrase_time_limit=stt_phrase_limit)
                        if _dash_srv and _dash_srv.is_mic_muted():
                            listener.close_stream()
                            continue
                        if status == "timeout" or not raw_speech:
                            continue
                        user_input = raw_speech
                        console.print(f"[bold cyan]🎙️  You said:[/bold cyan] [bold white]\"{user_input}\"[/bold white]")
                        # Porcupine already authenticated this interaction; do not run
                        # transcript substring matching on every microphone capture.
                        raw_speech = None

                    if user_input is not None:
                        pass
                    else:
                        if not listening_banner_shown:
                            console.print("\n[bold green]🎙️  Listening... (Speak now)[/bold green]")
                            listening_banner_shown = True
                        _t_stt_start = time.time()
                        raw_speech, status = listener.listen_once(timeout=stt_timeout, phrase_time_limit=stt_phrase_limit) if listener else (None, "no listener")
                        _t_stt_end = time.time()
                        if _dash_srv and _dash_srv.is_mic_muted():
                            if listener:
                                listener.close_stream()
                            listening_banner_shown = False
                            continue
                        if status == "timeout":
                            continue
                        listening_banner_shown = False
                        _timings = getattr(listener, "_stt_timings", {})
                        console.print("[dim]TIMING: STT total {:.2f}s | wait+record {:.2f}s | transcription {:.2f}s ({}) | end_reason: {} | energy_threshold: {}[/dim]".format(
                            _t_stt_end - _t_stt_start,
                            _timings.get("wait_and_record", 0),
                            _timings.get("transcription", 0),
                            _timings.get("engine", "?"),
                            _timings.get("end_reason", "unknown"),
                            getattr(listener, "energy_threshold", "?")
                        ))

                        if status == "Microphone not initialized":
                            if os.getenv("CI") or os.getenv("GITHUB_ACTIONS") or not sys.stdin or not sys.stdin.isatty():
                                console.print("[yellow]Microphone unavailable in headless/non-interactive environment; exiting voice loop.[/yellow]")
                                break
                            console.print("[yellow]Microphone unavailable; switching to typed command mode.[/yellow]")
                            voice_mode = False
                            continue
                        if status == "unrecognized":
                            console.print("[dim yellow]⚡ Audio detected, but speech was unclear. Try speaking slightly closer.[/dim yellow]")
                            continue
                        elif not raw_speech:
                            time.sleep(0.05)
                            continue

                        # Compatibility path for users who have not configured the
                        # dedicated Porcupine engine yet.
                        is_ww, clean_command = listener.check_wake_word(raw_speech)

                        # If only wake word alone was said ("TARS"), ask user what they want
                        if is_ww and not clean_command:
                            console.print(f"[bold cyan]🎙️  You said:[/bold cyan] [bold white]{raw_speech}[/bold white]")
                            if speaker:
                                speaker.speak("Standing by. What is your command?", blocking=True, listener=listener)
                            console.print("[bold yellow]🎙️  Listening for command...[/bold yellow]")
                            follow_speech, _ = listener.listen_once(timeout=stt_timeout, phrase_time_limit=stt_phrase_limit)
                            if (_dash_srv and _dash_srv.is_mic_muted()) or not follow_speech:
                                continue
                            clean_command = follow_speech

                        user_input = clean_command if (is_ww and clean_command) else raw_speech
                        console.print(f"[bold cyan]🎙️  You said:[/bold cyan] [bold white]\"{user_input}\"[/bold white]")

                else:
                    user_input = Prompt.ask("[bold cyan]TARS >[/bold cyan]")
                    if not user_input or not user_input.strip():
                        continue

                    if user_input.strip().lower() in ["exit", "quit", "q"]:
                        if speaker:
                            speaker.speak("Disarming. Goodbye.", blocking=True)
                        console.print("[dim]TARS offline.[/dim]")
                        break

                    if user_input.strip().lower() in ["v", "voice"]:
                        if listener:
                            console.print("\n[bold yellow]🎙️  Listening... Speak your command clearly.[/bold yellow]")
                            raw_speech, status = listener.listen_once(timeout=stt_timeout, phrase_time_limit=stt_phrase_limit)
                            if not raw_speech:
                                console.print(f"[dim red]No speech detected ({status}).[/dim red]")
                                continue
                            is_ww, clean = listener.check_wake_word(raw_speech)
                            user_input = clean if (is_ww and clean) else raw_speech
                            console.print(f"[bold cyan]🎙️  You said:[/bold cyan] [bold white]\"{user_input}\"[/bold white]")
                        else:
                            console.print("[red]Microphone listener not initialized.[/red]")
                            continue

                # Check shutdown commands
                if user_input.strip().lower() in ["exit", "quit", "disarm", "shutdown", "shut down", "shutdown tars", "shut down tars", "shutdown task", "stop tars"]:
                    if speaker:
                        speaker.speak("Disarming. Goodbye.", blocking=True)
                    console.print("[dim]TARS offline.[/dim]")
                    break

                # Status callback
                def on_status(msg: str) -> None:
                    console.print(f"[dim yellow]⚡ {msg}[/dim yellow]")

                # Speak an immediate ack for search/news queries so the user knows TARS is working.
                import re as _re
                # Run through Agent ReAct Loop with precise timing
                t_exec_start = time.time()
                with console.status("[bold green]TARS reasoning & executing...[/bold green]", spinner="dots"):
                    result = agent.run_agent_loop(user_input, on_status_update=on_status)
                exec_duration = time.time() - t_exec_start
                console.print("[dim]TIMING: LLM+tools took {:.2f}s[/dim]".format(exec_duration))
                confirm_wait = float(getattr(agent, "_confirmation_wait_seconds", 0.0))
                if confirm_wait > 0:
                    console.print("[dim]  Includes {:.2f}s waiting for confirmation.[/dim]".format(confirm_wait))

                # Remind once if all ElevenLabs keys are exhausted.
                try:
                    import core.voice_speaker as _vs
                    if getattr(_vs, "ELEVENLABS_QUOTA_EXHAUSTED", False):
                        if speaker:
                            speaker.speak("Reminder: an ElevenLabs API key has exhausted its credits. Switched to the next key.", blocking=False)
                        _vs.ELEVENLABS_QUOTA_EXHAUSTED = False
                except Exception:
                    pass

                # Output Spoken / Written Response
                raw_response = (result.get("response") or "").strip()
                # Sanitize markdown (tables, pipes, headers) for spoken output.
                import re as _re
                lines = raw_response.splitlines()
                cleaned = []
                for ln in lines:
                    s = ln.strip()
                    if not s:
                        continue
                    if s.startswith("|") or set(s) <= set("|-: "):
                        continue
                    s = s.replace("|", " ").strip()
                    s = _re.sub(r"[*_`#]", "", s)
                    cleaned.append(s)
                spoken = " ".join(cleaned).strip()
                spoken = _re.sub(r"\s+", " ", spoken)
                result["response"] = spoken if spoken else raw_response
                console.print(f"\n[bold green]TARS:[/bold green] {result['response']} [dim green]({exec_duration:.2f}s)[/dim green]\n")

                # Show tool execution details if tools were used
                if result.get("steps"):
                    step_table = Table(title="[dim]Tools Executed[/dim]", border_style="dim", box=None)
                    step_table.add_column("Tool", style="yellow")
                    step_table.add_column("Status", style="green")
                    for s in result["steps"]:
                        step_result = s.get("result")
                        ok = step_result.get("success", True) if isinstance(step_result, dict) else True
                        status = "OK" if ok else "FAILED"
                        step_table.add_row(s["tool"], status)
                    console.print(step_table)

                # Speak response aloud (with instant keyboard interruption & acoustic voice barge-in)
                if speaker and result.get("response"):
                    _t_tts_start = time.time()
                    interrupted = speaker.speak(
                        result["response"],
                        blocking=voice_mode,
                        listener=listener if voice_mode else None
                    )
                    _t_tts_end = time.time()
                    console.print("[dim]TIMING: TTS took {:.2f}s{}[/dim]".format(
                        _t_tts_end - _t_tts_start, " (includes speech playback)" if voice_mode else ""))
                    if interrupted:
                        console.print("[dim yellow]⚡ Speech interrupted by user. Standing by...[/dim yellow]")
                    elif voice_mode:
                        # Prevent acoustic feedback: clear audio device buffers before listening again
                        time.sleep(0.15)

            except KeyboardInterrupt:
                console.print("\n[dim]TARS interrupted. Shutting down.[/dim]")
                break
            except Exception as e:
                console.print(f"[bold red]Unexpected error:[/bold red] {e}")
    finally:
        if listener:
            listener.close_stream()


if __name__ == "__main__":
    main()
