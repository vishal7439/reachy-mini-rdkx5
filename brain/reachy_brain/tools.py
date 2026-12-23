"""The robot's personality and tools.

The prompt, tool names, emotion list, emotion-to-move mapping and head angles are adapted from
Pollen Robotics' reachy_mini_conversation_app (Apache-2.0, see NOTICE). They match the phone app's
RobotTools.kt, so the robot behaves the same whichever device runs the brain.
"""

from __future__ import annotations

import random
import re
from typing import Dict, List, Optional, Tuple

EMOTIONS_DATASET = "pollen-robotics/reachy-mini-emotions-library"

# Intent -> recorded moves; the first one is used (same order as Pollen's app).
INTENT_TO_MOVES: Dict[str, List[str]] = {
    "happy": ["laughing2", "laughing1"],
    "excited": ["dance3", "dance2"],
    "loving": ["loving1"],
    "grateful": ["grateful1"],
    "success": ["success1", "success2"],
    "thinking": ["thoughtful1", "thoughtful2"],
    "attentive": ["attentive1", "attentive2"],
    "confused": ["confused1"],
    "uncertain": ["uncertain1"],
    "sad": ["sad1", "sad2", "downcast1"],
    "downcast": ["downcast1", "sad1"],
    "lonely": ["lonely1"],
    "angry": ["rage1", "irritated2", "irritated1"],
    "irritated": ["irritated1", "irritated2", "displeased2"],
    "displeased": ["displeased1", "displeased2"],
    "disgusted": ["disgusted1"],
    "scared": ["scared1", "fear1", "anxiety1"],
    "anxious": ["anxiety1", "fear1", "scared1"],
    "surprised": ["surprised1", "surprised2", "amazed1"],
    "amazed": ["amazed1", "surprised1"],
    "calming": ["calming1"],
    "relief": ["relief1", "relief2"],
    "impatient": ["impatient2"],
    "embarrassed": ["shy1"],
    "bored": ["boredom2", "boredom1"],
    "tired": ["exhausted1", "sleep1"],
    "sleepy": ["sleep1", "exhausted1"],
    "yes": ["yes1", "understanding2"],
    "yes_understanding": ["understanding2"],
    "no": ["no1"],
    "no_sad": ["no_sad1"],
    "no_excited": ["no_excited1"],
    "no_firm": ["no1"],
    "welcoming": ["welcoming2"],
    "greeting": ["welcoming2"],
    "goodbye": ["loving1", "welcoming2"],
    "go_away": ["go_away1"],
    "helpful": ["helpful1"],
    "dance": ["dance2", "dance3"],
    "electric": ["electric1"],
    "dying": ["dying1"],
}

# Pollen's curated pool for "random".
CURATED: List[str] = [
    "anxiety1", "boredom2", "dance2", "dance3", "downcast1", "dying1", "exhausted1", "grateful1",
    "helpful1", "loving1", "rage1", "reprimand1", "resigned1", "sad1", "sad2", "scared1", "sleep1",
    "surprised1", "thoughtful1", "welcoming2", "amazed1", "attentive1", "attentive2", "boredom1",
    "confused1", "disgusted1", "displeased1", "displeased2", "fear1", "impatient2", "irritated1",
    "irritated2", "laughing1", "laughing2", "lonely1", "no1", "no_excited1", "no_sad1", "reprimand2",
    "shy1", "success1", "success2", "surprised2", "thoughtful2", "uncertain1", "understanding2", "yes1",
]

EMOTION_INTENTS: List[str] = ["random"] + list(INTENT_TO_MOVES.keys())

# direction -> (yaw degrees, pitch degrees). Negative pitch looks up, as in Pollen's app.
HEAD_DIRECTIONS: Dict[str, Tuple[float, float]] = {
    "left": (40.0, 0.0),
    "right": (-40.0, 0.0),
    "up": (0.0, -30.0),
    "down": (0.0, 30.0),
    "front": (0.0, 0.0),
}

def resolve_emotion(requested: str) -> str:
    """Intent, nuanced phrase or exact move id -> recorded move id (random curated move if unknown)."""
    key = re.sub(r"[^a-z0-9]+", "_", (requested or "").lower()).strip("_")
    if key in CURATED or any(key in moves for moves in INTENT_TO_MOVES.values()):
        return key
    tokens = set(key.split("_"))
    if "no" in tokens and "sad" in tokens:
        key = "no_sad"
    elif "no" in tokens and "excited" in tokens:
        key = "no_excited"
    elif "no" in tokens and "firm" in tokens:
        key = "no_firm"
    elif "yes" in tokens and "understanding" in tokens:
        key = "yes_understanding"
    moves = INTENT_TO_MOVES.get(key)
    return moves[0] if moves else random.choice(CURATED)


# ---------------------------------------------------------------------------------------------
# Offline brain: a small local model cannot call tools reliably, so it starts each answer with an
# emotion tag, and clear spoken commands ("look left", "dance") are matched with simple rules.
# ---------------------------------------------------------------------------------------------

OFFLINE_TAGS = ["happy", "thinking", "surprised", "sad", "yes", "no", "greeting", "confused",
                "loving", "excited", "attentive"]

OFFLINE_SYSTEM_PROMPT = (
    "You are Reachy Mini, a small, friendly desktop robot with a calm voice and a little humor. "
    "Answer in one or two short sentences, under 25 words, in plain spoken English: "
    "no lists, no emojis, no markdown. "
    "Start every answer with exactly one emotion tag in square brackets, chosen from: "
    + ", ".join(f"[{t}]" for t in OFFLINE_TAGS)
    + ". Example: [happy] Nice to meet you! What shall we do today? "
    "You can move your head, show emotions and dance. "
    "You are running offline, so you cannot look things up on the internet."
)

OFFLINE_GREETING = "[greeting] Hello! I'm Reachy Mini. How can I help?"

# Added in 0.3: the same personality when an online model (Groq) writes the replies.
ONLINE_TEXT_SYSTEM_PROMPT = OFFLINE_SYSTEM_PROMPT.replace(
    "You are running offline, so you cannot look things up on the internet.",
    "You cannot browse the internet, so if someone asks about today's news, weather or prices, "
    "say you can't look that up.",
)
assert ONLINE_TEXT_SYSTEM_PROMPT != OFFLINE_SYSTEM_PROMPT

# ---------------------------------------------------------------------------------------------
# 0.4: the AI moves the robot itself. Move tags may appear anywhere in a reply (Groq and offline);
# the brain runs them on the servos at that point of the answer and never speaks them.
# ---------------------------------------------------------------------------------------------

MOVE_TAGS = ["[look:left]", "[look:right]", "[look:up]", "[look:down]", "[look:front]",
             "[turn:left]", "[turn:right]", "[turn:front]",
             "[antennas:up]", "[antennas:down]", "[antennas:wiggle]",
             "[nod]", "[shake]", "[dance]", "[sleep]"]

MOVE_TAG_HELP = (
    "You have a real robot body and can move it. Put move tags anywhere in your answer; they are "
    "not spoken: " + " ".join(MOVE_TAGS) + ". An emotion tag such as [happy] or [surprised] may also "
    "appear in the middle of an answer. Use one or two tags when they fit what you say, and always "
    "use one when someone asks you to move, look, turn, nod, dance or sleep. "
    "Example: [excited] Sure, watch this! [dance]"
)

MAX_ACTIONS_PER_PIECE = 3
_ACTION_TAG_RE = re.compile(r"\[\s*([A-Za-z_]{2,12})\s*(?::\s*([A-Za-z_ ]{1,12}?)\s*)?\]")


def action_tags(text: str) -> List[Tuple[str, dict]]:
    """Move tags in a piece of a reply -> robot actions, in order (at most three)."""
    found: List[Tuple[str, dict]] = []
    for match in _ACTION_TAG_RE.finditer(text):
        verb = match.group(1).lower()
        arg = (match.group(2) or "").strip().lower().replace(" ", "_")
        if verb == "look" and arg in HEAD_DIRECTIONS:
            found.append(("look", {"direction": arg}))
        elif verb == "turn" and arg in ("left", "right", "front"):
            found.append(("turn", {"direction": arg}))
        elif verb == "antennas" and arg in ("up", "down", "wiggle"):
            found.append(("antennas", {"pose": arg}))
        elif verb in ("nod", "shake", "dance", "sleep") and not arg:
            found.append((verb, {}))
        elif verb == "emotion" and arg in INTENT_TO_MOVES:
            found.append(("emotion", {"emotion": arg}))
        elif not arg and verb in INTENT_TO_MOVES:
            found.append(("emotion", {"emotion": verb}))
        if len(found) >= MAX_ACTIONS_PER_PIECE:
            break
    return found


def system_prompt(online: bool, personality: str = "") -> str:
    """The system prompt for Groq (online) or the local Qwen, with move tags and the voice style."""
    base = ONLINE_TEXT_SYSTEM_PROMPT if online else OFFLINE_SYSTEM_PROMPT
    text = base + " " + MOVE_TAG_HELP
    if personality:
        text += " " + personality
    return text

_TAG_RE = re.compile(r"^\s*\[([A-Za-z_ ]{2,20})\]\s*")
_ANY_TAG_RE = re.compile(r"\[[^\]]{0,24}\]")


def split_emotion_tag(text: str) -> Tuple[Optional[str], str]:
    """'[happy] Hi there' -> ('happy', 'Hi there'). Unknown tags are dropped from the speech."""
    match = _TAG_RE.match(text)
    if not match:
        return None, text
    tag = match.group(1).strip().lower().replace(" ", "_")
    return (tag if tag in INTENT_TO_MOVES else None), text[match.end():]


def strip_tags(text: str) -> str:
    """Remove any [tags], *stage directions* and markdown so the voice does not read them out."""
    text = _ANY_TAG_RE.sub("", text)
    text = re.sub(r"\*[^*]{0,40}\*", "", text)
    text = text.replace("#", "").replace("`", "")
    return re.sub(r"\s+", " ", text).strip()


_COMMAND_RULES = [
    (re.compile(r"\b(stop|quit) (following|tracking|looking at) me\b"), "head_tracking", {"enabled": False}),
    (re.compile(r"\b(follow|track) me\b|\bkeep looking at me\b"), "head_tracking", {"enabled": True}),
    (re.compile(r"\blook (to the |to your |at the )?left\b|\bturn (your head )?left\b"), "move_head",
     {"direction": "left"}),
    (re.compile(r"\blook (to the |to your |at the )?right\b|\bturn (your head )?right\b"), "move_head",
     {"direction": "right"}),
    (re.compile(r"\blook up\b"), "move_head", {"direction": "up"}),
    (re.compile(r"\blook down\b"), "move_head", {"direction": "down"}),
    (re.compile(r"\blook (straight|ahead|forward|in front|at me)\b"), "move_head", {"direction": "front"}),
    (re.compile(r"\bstop (dancing|the dance|moving)\b"), "stop_dance", {}),
    (re.compile(r"\b(dance|do a dance|show me a dance)\b"), "dance", {}),
    (re.compile(r"\bgo to sleep\b|\bgood ?night\b|\bsleep now\b"), "go_to_sleep", {}),
]


def commands_from_text(text: str) -> List[Tuple[str, dict]]:
    """Clear spoken commands -> tool calls, for the offline brain. At most one per kind."""
    lowered = " " + re.sub(r"[^a-z ]+", " ", text.lower()) + " "
    found: List[Tuple[str, dict]] = []
    seen = set()
    for pattern, tool, args in _COMMAND_RULES:
        if tool in seen:
            continue
        if pattern.search(lowered):
            # "stop dancing" must not also start a dance.
            if tool == "dance" and "stop_dance" in seen:
                continue
            found.append((tool, dict(args)))
            seen.add(tool)
    return found
