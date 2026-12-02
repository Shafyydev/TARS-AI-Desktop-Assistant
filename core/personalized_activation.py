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

    def allows_conversation_turn(self):
        return self.active

    def end_conversation(self):
        self.active = False
        self.last_decision = None
