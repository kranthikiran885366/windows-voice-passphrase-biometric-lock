"""
Natural Language Understanding engine for VoxLock voice assistant.

Performs intent recognition, context tracking, and incomplete-sentence
detection using rule-based pattern matching. No external AI services are
contacted; all processing is local and deterministic.

Intents supported:
  - open_app: user wants to open an application
  - lock: lock the workstation
  - status: request system status
  - help: request help / list commands
  - authenticate: voice authentication request
  - cancel: cancel current operation
  - repeat: ask to repeat last response
  - unknown: no recognized intent
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional


@dataclass
class NLUResult:
    """Result of natural language understanding."""

    intent: str
    confidence: float
    entities: dict[str, str] = field(default_factory=dict)
    raw_text: str = ""
    is_complete: bool = True
    missing_info: list[str] = field(default_factory=list)
    suggested_response: str = ""

    def __bool__(self) -> bool:
        return self.intent != "unknown"


@dataclass
class ConversationContext:
    """Tracks conversation state across turns."""

    last_intent: Optional[str] = None
    last_entities: dict[str, str] = field(default_factory=dict)
    last_response: Optional[str] = None
    pending_clarification: bool = False
    clarification_for: Optional[str] = None
    turn_count: int = 0
    failed_understand_count: int = 0


class NLUEngine:
    """Local, rule-based natural language understanding."""

    # Intent patterns: (intent, [regex patterns])
    INTENT_PATTERNS: list[tuple[str, list[str]]] = [
        (
            "open_app",
            [
                r"open\s+(.+)",
                r"launch\s+(.+)",
                r"start\s+(.+)",
                r"run\s+(.+)",
                r"i\s+want\s+to\s+open\s+(.+)",
                r"i\s+want\s+to\s+launch\s+(.+)",
            ],
        ),
        (
            "lock",
            [
                r"lock\s+(?:the\s+)?(?:computer|pc|workstation|session)",
                r"lock\s+(?:my\s+)?(?:computer|pc|workstation|session)",
                r"lock\s+(?:this\s+)?(?:computer|pc)",
                r"secure\s+(?:the\s+)?(?:computer|pc|workstation)",
            ],
        ),
        (
            "status",
            [
                r"(?:what\s+is\s+)?(?:the\s+)?(?:system\s+)?status",
                r"how\s+is\s+the\s+system",
                r"system\s+health",
                r"are\s+you\s+(?:there|online|working)",
                r"voxlock\s+status",
            ],
        ),
        (
            "help",
            [
                r"help",
                r"what\s+can\s+you\s+do",
                r"list\s+commands",
                r"voice\s+commands",
                r"show\s+me\s+commands",
            ],
        ),
        (
            "authenticate",
            [
                r"authenticate",
                r"voice\s+auth",
                r"verify\s+my\s+voice",
                r"unlock\s+with\s+voice",
                r"sign\s+in\s+with\s+voice",
            ],
        ),
        (
            "cancel",
            [
                r"cancel",
                r"stop",
                r"never\s+mind",
                r"forget\s+it",
                r"abort",
            ],
        ),
        (
            "repeat",
            [
                r"repeat\s+that",
                r"say\s+that\s+again",
                r"what\s+did\s+you\s+say",
                r"say\s+it\s+again",
            ],
        ),
    ]

    # App name extraction patterns for open_app intent
    APP_EXTRACTION_PATTERNS = [
        r"open\s+(.+)",
        r"launch\s+(.+)",
        r"start\s+(.+)",
        r"run\s+(.+)",
        r"i\s+want\s+to\s+open\s+(.+)",
        r"i\s+want\s+to\s+launch\s+(.+)",
    ]

    # Incomplete sentence indicators
    INCOMPLETE_PATTERNS = [
        r"\b(open|launch|start|run)\s*$",
        r"\b(open|launch|start|run)\s+(the|a|an)\s*$",
        r"\bi\s+want\s+to\s*$",
        r"\b(i\s+want\s+to\s+(?:open|launch|start|run))\s*$",
        r"\b(i\s+want\s+to\s+(?:open|launch|start|run))\s+(the|a|an)\s*$",
        r"\b(please\s+)?(open|launch)\s+(?:the\s+)?\s*$",
        r"\b(and|but|or|so|then|because)\s*$",
        r"\b(i\s+need|i\s+want|i\s+would\s+like)\s*$",
    ]

    # Common app names that users might say
    KNOWN_APPS = {
        "notepad": "notepad",
        "calculator": "calc",
        "calc": "calc",
        "paint": "mspaint",
        "command prompt": "cmd",
        "cmd": "cmd",
        "powershell": "powershell",
        "task manager": "taskmgr",
        "registry": "regedit",
        "settings": "ms-settings:",
        "control panel": "control",
        "browser": "chrome",
        "chrome": "chrome",
        "edge": "msedge",
        "file explorer": "explorer",
        "explorer": "explorer",
    }

    def __init__(self) -> None:
        self.context = ConversationContext()
        self._compiled_patterns = [
            (intent, [re.compile(p, re.IGNORECASE) for p in patterns])
            for intent, patterns in self.INTENT_PATTERNS
        ]

    def understand(self, text: str) -> NLUResult:
        """Analyze transcribed text and return an NLUResult."""
        if not text or not text.strip():
            self.context.failed_understand_count += 1
            return NLUResult(
                intent="unknown",
                confidence=0.0,
                raw_text=text or "",
                is_complete=False,
                missing_info=["speech"],
                suggested_response="I didn't catch that. Could you please repeat?",
            )

        text = text.strip()
        self.context.turn_count += 1

        # Check for incomplete sentences first
        if self._is_incomplete(text):
            intent_result = self._match_intent(text)
            self.context.pending_clarification = True
            self.context.clarification_for = intent_result.intent
            missing = self._extract_missing_info(text, intent_result.intent)
            self.context.missing_info = missing
            return NLUResult(
                intent=intent_result.intent,
                confidence=intent_result.confidence,
                entities=intent_result.entities,
                raw_text=text,
                is_complete=False,
                missing_info=missing,
                suggested_response=self._build_clarification_response(
                    intent_result.intent, missing
                ),
            )

        # Normal intent matching
        result = self._match_intent(text)
        self.context.last_intent = result.intent
        self.context.last_entities = result.entities
        self.context.last_response = result.suggested_response
        self.context.pending_clarification = False
        self.context.clarification_for = None
        self.context.failed_understand_count = 0

        return result

    def _match_intent(self, text: str) -> NLUResult:
        """Match text against intent patterns."""
        best_intent = "unknown"
        best_confidence = 0.0
        best_entities: dict[str, str] = {}

        for intent, patterns in self._compiled_patterns:
            for pattern in patterns:
                match = pattern.search(text)
                if match:
                    confidence = 0.85  # Base confidence for pattern match
                    entities: dict[str, str] = {}

                    # Extract app name for open_app intent
                    if intent == "open_app" and match.groups():
                        app_name = match.group(1).strip().lower()
                        entities["app_name"] = app_name
                        # Map to known app if possible
                        for known, executable in self.KNOWN_APPS.items():
                            if known in app_name:
                                entities["app_executable"] = executable
                                break
                        if "app_executable" not in entities:
                            entities["app_executable"] = app_name

                    # For other intents, capture any groups as entities
                    elif match.groups():
                        for i, group in enumerate(match.groups(), 1):
                            if group and group.strip():
                                entities[f"param_{i}"] = group.strip()

                    if confidence > best_confidence:
                        best_intent = intent
                        best_confidence = confidence
                        best_entities = entities

                    break  # First matching pattern per intent

        # Build suggested response
        suggested = self._build_suggested_response(best_intent, best_entities)

        return NLUResult(
            intent=best_intent,
            confidence=best_confidence,
            entities=best_entities,
            raw_text=text,
            is_complete=True,
            suggested_response=suggested,
        )

    def _is_incomplete(self, text: str) -> bool:
        """Detect if a sentence is grammatically/conversationally incomplete."""
        text_lower = text.lower().strip()
        words = text_lower.split()
        word_count = len(words)

        # Single-word utterances: only complete if they're standalone commands
        if word_count == 1:
            complete_short = {"help", "status", "cancel", "stop", "repeat", "authenticate"}
            return text_lower not in complete_short

        # Two-word utterances: incomplete if second word is an article (no object)
        if word_count == 2:
            second = words[1]
            articles = {"the", "a", "an"}
            if second in articles:
                return True
            # Complete if verb + object
            complete_verbs = {"open", "launch", "start", "run", "lock", "check", "show"}
            return words[0] not in complete_verbs

        # Match explicit incomplete patterns for longer utterances
        for pattern in self.INCOMPLETE_PATTERNS:
            if re.search(pattern, text_lower):
                return True

        return False

    def _extract_missing_info(self, text: str, intent: str) -> list[str]:
        """Determine what information is missing for an incomplete utterance."""
        missing: list[str] = []
        text_lower = text.lower().strip()
        word_count = len(text_lower.split())

        if intent == "open_app":
            missing.append("application_name")
        elif intent == "unknown":
            if word_count <= 2:
                missing.append("complete_statement")
            else:
                missing.append("clear_intent")
        elif intent == "lock":
            pass
        elif intent == "authenticate":
            pass
        elif word_count <= 2:
            missing.append("complete_statement")

        return missing

    def _build_clarification_response(self, intent: str, missing: list[str]) -> str:
        """Build a clarification response for incomplete input."""
        if intent == "open_app":
            return "Which application would you like me to open?"
        if "application_name" in missing:
            return "Which application would you like me to open?"
        if "complete_statement" in missing:
            return "Your sentence seems incomplete. Could you please say the full sentence?"
        return "I'm not sure I understood completely. Could you please repeat or clarify?"

    def _build_suggested_response(self, intent: str, entities: dict[str, str]) -> str:
        """Build a suggested spoken response for a recognized intent."""
        if intent == "open_app":
            app = entities.get("app_name", "that application")
            return f"Sure, opening {app}."
        if intent == "lock":
            return "Locking the workstation now."
        if intent == "status":
            return "VoxLock is online and ready for voice authentication."
        if intent == "help":
            return (
                "You can say: open an application, lock the computer, "
                "check system status, authenticate with your voice, or ask for help."
            )
        if intent == "authenticate":
            return "Please speak your voice passphrase for authentication."
        if intent == "cancel":
            return "Cancelled. Is there anything else I can help with?"
        if intent == "repeat":
            return self.context.last_response or "I don't have a previous response to repeat."
        return "I'm not sure how to help with that. Could you try rephrasing?"

    def get_context(self) -> ConversationContext:
        return self.context

    def reset_context(self) -> None:
        self.context = ConversationContext()
