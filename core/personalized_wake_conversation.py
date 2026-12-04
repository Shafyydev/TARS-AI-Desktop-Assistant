"""Conversation lifecycle for a separately reviewed personalized wake engine."""
import math
import time


class PersonalizedWakeConversation:
    """One wake opens a short conversation; explicit end or timeout closes it."""
    def __init__(self, engine, *, session_seconds=30., clock=time.monotonic):
        if not math.isfinite(session_seconds) or session_seconds <= 0:
            raise ValueError('Conversation window must be finite and positive.')
        self.engine, self.session_seconds, self.clock = engine, session_seconds, clock
        self.last_activity = None

    def end(self):
        self.last_activity = None

    def _active(self):
        if self.last_activity is None:
            return False
        if self.clock() - self.last_activity >= self.session_seconds:
            self.end()
            return False
        return True

    def next_turn(self, listener, *, is_muted, stt_timeout, phrase_time_limit, mic_index=None, on_wake=None):
        """Return a recognized command only after a wake; never execute it."""
        try:
            if is_muted():
                self.end()
                listener.close_stream()
                return None, 'muted'
            if not self._active():
                listener.close_stream()
                wake = self.engine.wait(is_muted=is_muted, timeout=30., mic_index=mic_index)
                if wake != 'matched':
                    return None, wake if wake in ('timeout', 'muted', 'unavailable') else 'unavailable'
                if is_muted():
                    self.end()
                    return None, 'muted'
                self.last_activity = self.clock()
                if on_wake is not None:
                    on_wake()
                if is_muted():
                    self.end()
                    return None, 'muted'
            remaining = self.session_seconds - (self.clock() - self.last_activity)
            if remaining <= 0:
                self.end()
                return None, 'timeout'
            text, status = listener.listen_once(timeout=min(float(stt_timeout), remaining),
                                                phrase_time_limit=phrase_time_limit)
            if is_muted():
                self.end()
                listener.close_stream()
                return None, 'muted'
            if not self._active():
                return None, 'timeout'
            if status not in ('ok', 'timeout', 'unrecognized'):
                self.end()
                return None, 'unavailable'
            if status != 'ok' or not isinstance(text, str) or not text.strip():
                return None, 'no_command'
            text = text.strip()
            if text.casefold().strip(' .!?') in ('stop listening', 'go to sleep', 'end conversation'):
                self.end()
                return None, 'ended'
            self.last_activity = self.clock()
            return text, 'command'
        except Exception:
            self.end()
            try:
                listener.close_stream()
            except Exception:
                pass
            return None, 'unavailable'
