#!/usr/bin/env python3
"""User-operated household validation recorder; no audio capture on launch.

New sessions live separately from the existing positive collection until reviewed.
Audio is captured only on Record, and persisted only on Save.
"""

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import queue
import re
import threading
import time
import wave

import numpy as np

RATE = 16000
SECONDS = 3
SPEAKERS = {"s001": 20, "s002": 20, "s003": 20}
FIELDS = ["path", "label", "split", "source_id", "speaker_id", "license",
          "source_url", "acquisition_method", "recording_type", "target_speaker",
          "speaker_role", "phrase_variant", "session_id", "notes"]
DEFAULT_ROOT = Path(__file__).resolve().parent / "datasets" / "raw" / "personalized_sessions"


def check_audio(pcm):
    """Catch empty, silent, short, or clipped captures before user review."""
    if len(pcm) != RATE * SECONDS * 2:
        raise ValueError("Incomplete recording. Please record again.")
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float64)
    if np.sqrt(np.mean(samples ** 2)) < 1:
        raise ValueError("The recording is silent. Check the microphone and retry.")
    if np.max(np.abs(samples)) >= 32767:
        raise ValueError("The recording clipped. Speak more softly or move back and retry.")


def save_clip(session_dir, speaker, session, number, pcm, conditions, device_name, split="validation"):
    """Save reviewed audio exclusively, then append an explicit metadata row."""
    if speaker not in SPEAKERS or not re.fullmatch(r"session\d{3,}", session):
        raise ValueError("Invalid speaker or session ID.")
    if split not in {"validation", "test"}:
        raise ValueError("New recordings must be explicitly validation or test.")
    if session == "session001":
        raise ValueError("session001 is reserved for the existing training recordings.")
    if not 1 <= number <= SPEAKERS[speaker]:
        raise ValueError("Clip number outside this validation session's target.")
    if not conditions.strip():
        raise ValueError("Describe the room and distance before saving.")
    check_audio(pcm)
    session_dir = Path(session_dir)
    session_dir.mkdir(parents=True, exist_ok=True)
    filename = f"positive_human_{speaker}_{session}_{number:03d}.wav"
    destination = session_dir / filename
    metadata = session_dir / "metadata.csv"
    rows = []
    if metadata.exists():
        with metadata.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames != FIELDS:
                raise ValueError("Unexpected metadata format; existing files were preserved.")
            rows = list(reader)
    session_id = f"{speaker}_{session}"
    if any(r["session_id"] != session_id or r["split"] != split for r in rows):
        raise ValueError("Existing metadata belongs to another session or split.")
    if any(r["path"] == filename for r in rows):
        raise FileExistsError(f"Clip already registered: {filename}")
    # Prevent accidental duplicate saves of the same captured buffer.
    payload = io.BytesIO()
    with wave.open(payload, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes(pcm)
    content = payload.getvalue()
    digest = hashlib.sha256(content).hexdigest()
    for old in session_dir.glob("*.wav"):
        if hashlib.sha256(old.read_bytes()).hexdigest() == digest:
            raise ValueError("This exact recording is already saved. Record a fresh take.")
    row = dict(zip(FIELDS, [filename, "positive", split, session_id, speaker,
        "participant-permission-confirmed-in-recorder", "local:" + session_id,
        "human_recording", "human_recording", "true" if speaker == "s001" else "false",
        "target" if speaker == "s001" else "non_target_same_phrase", "Hey TARS",
        session_id, json.dumps({"conditions_reported_by_user": conditions.strip(),
            "microphone": device_name, "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
            "review": "user listened and confirmed phrase and speaker"}, ensure_ascii=False)]))
    # The WAV is never overwritten. A metadata write failure leaves the WAV for
    # recovery rather than silently deleting a user's accepted recording.
    with destination.open("xb") as handle:
        handle.write(content)
    needs_header = not metadata.exists() or metadata.stat().st_size == 0
    with metadata.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        if needs_header:
            writer.writeheader()
        writer.writerow(row)
    return destination


def launch(collection_root, initial_speaker="s001", split="validation"):
    if split not in {"validation", "test"}:
        raise ValueError("Select validation or test before opening the recorder.")
    import tkinter as tk
    from tkinter import messagebox, ttk
    import pyaudio

    window = tk.Tk()
    speaker_names = {"s001": "Your recordings", "s002": "Brother recordings", "s003": "Mother recordings"}
    window.title("TARS — " + speaker_names[initial_speaker])
    window.geometry("650x500")
    frame = ttk.Frame(window, padding=20)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="Fresh validation recordings" if split == "validation" else "Separate final-test recordings", font=("Segoe UI", 17)).pack(anchor="w")
    ttk.Label(frame, text="Say ‘Hey TARS’ once per clip. Record → Listen → Save.\n"
              "Start a new session in a fresh recording sitting.").pack(anchor="w", pady=10)
    speaker = tk.StringVar(value=initial_speaker)
    session = tk.StringVar(value="session002" if split == "validation" else "session003")
    conditions = tk.StringVar(value="")
    agreed = tk.BooleanVar(value=False)
    status = tk.StringVar(value="Ready. Nothing is recording.")
    ttk.Label(frame, text="Speaker: s001 = you · s002 = brother · s003 = mother").pack(anchor="w")
    selector = ttk.Combobox(frame, values=list(SPEAKERS), textvariable=speaker, state="readonly")
    selector.pack(fill="x", pady=4)
    ttk.Label(frame, text="New session ID (use session003 if session002 was already started)").pack(anchor="w")
    session_entry = ttk.Entry(frame, textvariable=session)
    session_entry.pack(fill="x", pady=4)
    ttk.Label(frame, text="Room, microphone distance, background noise (update when these change)").pack(anchor="w")
    ttk.Entry(frame, textvariable=conditions).pack(fill="x", pady=4)
    ttk.Checkbutton(frame, text="This speaker agreed to use these clips for the personal TARS project.",
                    variable=agreed).pack(anchor="w", pady=8)
    controls = ttk.Frame(frame)
    controls.pack(fill="x", pady=10)
    ttk.Label(frame, textvariable=status, wraplength=600).pack(anchor="w", pady=8)
    events = queue.Queue()
    state = {"number": 1, "pcm": None, "heard": False, "busy": False,
             "session_dir": None, "device": "", "conditions": ""}

    def record():
        if state["busy"]:
            return
        if not agreed.get() or not conditions.get().strip():
            messagebox.showinfo("Before recording", "Confirm permission and fill in the room and distance.")
            return
        if not re.fullmatch(r"session\d{3,}", session.get()) or session.get() == "session001":
            messagebox.showerror("Session ID", "Use a fresh session ID, such as session002.")
            return
        if state["session_dir"] is None:
            folder = collection_root / f"{speaker.get()}_{session.get()}"
            if folder.exists():
                messagebox.showerror("Existing session", "That session folder already exists. Choose a new session ID.")
                return
            state["session_dir"] = folder
            selector.configure(state="disabled")
            session_entry.configure(state="disabled")
        state.update(busy=True, pcm=None, heard=False, conditions=conditions.get())
        status.set("Getting the microphone ready. Wait for the countdown.")

        def worker():
            pa = None
            stream = None
            try:
                pa = pyaudio.PyAudio()
                device = pa.get_default_input_device_info()
                stream = pa.open(format=pyaudio.paInt16, channels=1, rate=RATE, input=True,
                                 input_device_index=int(device["index"]), frames_per_buffer=1024, start=False)
                for countdown in (2, 1):
                    events.put(("countdown", countdown))
                    time.sleep(1)
                stream.start_stream()
                events.put(("capturing", None))
                chunks = []
                remaining = RATE * SECONDS
                while remaining:
                    count = min(remaining, 1024)
                    chunks.append(stream.read(count, exception_on_overflow=True))
                    remaining -= count
                pcm = b"".join(chunks)
                check_audio(pcm)
                events.put(("recorded", (pcm, str(device["name"]))))
            except Exception as exc:
                events.put(("error", str(exc)))
            finally:
                if stream is not None:
                    stream.close()
                if pa is not None:
                    pa.terminate()
        threading.Thread(target=worker, daemon=True).start()

    def listen():
        if state["busy"] or state["pcm"] is None:
            return
        state["busy"] = True
        state["heard"] = False
        status.set("Playing your take. Check the right speaker said Hey TARS clearly.")
        def worker():
            pa = None
            stream = None
            try:
                pa = pyaudio.PyAudio()
                stream = pa.open(format=pyaudio.paInt16, channels=1, rate=RATE, output=True)
                stream.write(state["pcm"])
                events.put(("heard", None))
            except Exception as exc:
                events.put(("error", str(exc)))
            finally:
                if stream is not None:
                    stream.close()
                if pa is not None:
                    pa.terminate()
        threading.Thread(target=worker, daemon=True).start()

    def save():
        if state["busy"] or not state["heard"] or not agreed.get():
            messagebox.showinfo("Review first", "Listen to the take and confirm permission before saving.")
            return
        try:
            destination = save_clip(state["session_dir"], speaker.get(), session.get(), state["number"],
                                    state["pcm"], state["conditions"], state["device"], split=split)
        except Exception as exc:
            messagebox.showerror("Unable to save", str(exc))
            return
        state.update(number=state["number"] + 1, pcm=None, heard=False)
        if state["number"] > SPEAKERS[speaker.get()]:
            record_button.configure(state="disabled")
            status.set(f"Session complete. Saved {SPEAKERS[speaker.get()]} clips and metadata. Close this window and tell Codex you finished.")
        else:
            status.set(f"Saved {destination.name}. Ready for clip {state['number']}/{SPEAKERS[speaker.get()]}.")

    record_button = ttk.Button(controls, text="Record / Retry (3 seconds)", command=record)
    record_button.pack(side="left", padx=4)
    ttk.Button(controls, text="Listen", command=listen).pack(side="left", padx=4)
    ttk.Button(controls, text="Save this take", command=save).pack(side="left", padx=4)

    def poll():
        try:
            while True:
                kind, data = events.get_nowait()
                if kind == "countdown":
                    status.set(f"Start in {data}…")
                    continue
                if kind == "capturing":
                    status.set(f"Recording {state['number']}/{SPEAKERS[speaker.get()]}. Say Hey TARS now.")
                    continue
                state["busy"] = False
                if kind == "recorded":
                    state["pcm"], state["device"] = data
                    status.set("Take captured in memory. Listen, then save or record again.")
                elif kind == "heard":
                    state["heard"] = True
                    status.set("If the correct speaker said Hey TARS clearly, save this take. Otherwise retry.")
                else:
                    status.set("Audio error: " + data + ". Retry after checking the microphone or speakers.")
        except queue.Empty:
            pass
        window.after(100, poll)

    def close():
        if state["busy"]:
            messagebox.showinfo("Audio in progress", "Wait for the current recording or playback to finish.")
        elif state["pcm"] is None or messagebox.askyesno("Unsaved take", "Discard the unsaved take and close?"):
            window.destroy()
    window.protocol("WM_DELETE_WINDOW", close)
    poll()
    window.mainloop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collection-root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--speaker", choices=list(SPEAKERS), default="s001", help="Speaker initially selected in the window.")
    parser.add_argument("--split", choices=["validation", "test"], default="validation", help="Choose final test only for a separate fresh sitting; never reuse validation recordings.")
    args = parser.parse_args()
    launch(args.collection_root, args.speaker, args.split)
