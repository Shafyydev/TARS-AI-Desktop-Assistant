"""Prepared session policy; not connected to the live microphone yet.

The injected decision must perform phrase then speaker verification. Once a
conversation is active, later speakers need no voice verification. Manual
activation remains independent of model availability.
"""


class PersonalizedActivationSession:
    def __init__(self, activation_decision):
        self._decision = activation_decision
        self.active = False
        self.last_decision = None

    def request_activation(self, audio):
        if self.active:
            return True
        try:
            result = self._decision(audio)
        except Exception:
            self.last_decision = {"activate": False, "reason": "verification_unavailable"}
            return False
        self.last_decision = result
        self.active = isinstance(result, dict) and result.get("activate") is True
        return self.active

    def activate_manually(self):
        self.active = True

    def request_stream_activation(self, source, detector, *, is_muted, timeout):
        """Try an already-open wake stream, keeping failures and mute closed.

        The caller must perform readiness review before using a real stream.
        This method never opens a microphone or runs a command.
        """
        from core.personalized_wake_stream import wait_for_wake
        if self.active:
            try:
                source.close()
                if is_muted():
                    return False
            except Exception:
                self.active = False
                self.last_decision = {"activate": False, "reason": "verification_unavailable"}
                return False
            return True
        result = wait_for_wake(source, detector, is_muted=is_muted, timeout=timeout)
        self.active = result == "matched"
        self.last_decision = {"activate": self.active, "reason": result}
        return self.active

    def allows_conversation_turn(self):
        return self.active

    def end_conversation(self):
        self.active = False
        self.last_decision = None
