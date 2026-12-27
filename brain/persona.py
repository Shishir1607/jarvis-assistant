# brain/persona.py — when Jarvis gets to be playful.
#
# Asking the model to "occasionally" do it gives either never or every time, so the timing is
# decided here, and on the chosen turns a cue is added to the system prompt
# (config.get_system_prompt reads `active`). It is not appended to sir's message, which would also
# skew tool selection.
import random

_GAP = (5, 10)
_state = {"turns": 0, "next": random.randint(*_GAP)}
active = False

CUE = ("\nThis reply only: work in ONE short, dry, playful or mildly sarcastic remark, the way "
       "Jarvis teases Tony Stark. Keep the answer itself complete and accurate. Skip the remark "
       "entirely if the topic is health, an emergency, money trouble, grief or bad news.")


def begin_turn() -> bool:
    """Count a reply and decide whether it carries a quip."""
    global active
    active = False
    return active


def end_turn() -> None:
    global active
    active = False
