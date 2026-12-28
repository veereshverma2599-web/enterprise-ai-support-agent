"""The supervisor's routing decision: which specialised agent handles a message."""

import json
import logging
import re

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.profiles import PROFILES
from app.core.exceptions import LLMError
from app.llm.factory import call_model, message_text

logger = logging.getLogger(__name__)

_POLITE = re.compile(
    r"^(?:(?:hi|hello|hey)[,! ]+)?(?:please\s+)?(?:(?:can|could|would|will) you\s+)?"
)
_QUESTION = re.compile(r"^(how|what|when|where|which|who|why|can|do|does|should|may|must|am)\b")
_FOLLOW_UP = re.compile(
    r"\b(it|its|that|this|them|those|same)\b|^(and|what about|how about|yes|ok|no)\b"
)

_TICKET = re.compile(
    r"\binc-\d+\b"
    r"|\b(create|open|raise|log|file|submit|make|show|list|close|update|delete|my|all)\b"
    r"[^.?!]{0,30}\btickets?\b"
    r"|\badd a (comment|note)\b"
)
_STATUS = re.compile(
    r"\b(service status|status of|outages?|any (known )?incidents)\b"
    r"|\b(is|are)\b[^.?!]{0,40}\b(down|up|online|offline|operational|running)\b"
)
_ACCOUNT_ACTION = re.compile(
    r"\bunlock\b|\breset\b[^.?!]{0,40}\bpassword\b"
    r"|\b(grant|give|need|want|request|get)\b[^.?!]{0,40}\b(access|licen[cs]e|seat)\b"
    r"|^install\b|\bi need\b[^.?!]{0,30}\binstalled\b"
)
_ACCOUNT_INFO = re.compile(
    r"\b(my account|account status|locked out|account (is|was|got) locked)\b"
    r"|\bsoftware do i have\b|\baccount of\b"
)
_TROUBLE = re.compile(
    r"\berror\b|\bnot (working|connecting|loading|printing|responding)\b|n't (work|connect|load|"
    r"print|open|start|join|turn|sync)|\bcannot (connect|print|open|join|sign|log|access|start)\b"
    r"|\b(fail(s|ed|ing)?|crash\w*|slow|freez\w*|frozen|disconnect\w*|drops?|dropping|stuck|"
    r"broken|problems?|trouble|times? out|keeps?|troubleshoot)\b"
)


def route_by_rules(text: str, previous: str | None = None) -> tuple[str, str]:
    """Return (agent, reason). Used without an LLM, and as the fallback when one fails."""
    message = _POLITE.sub("", text.strip().lower(), count=1)
    is_question = bool(_QUESTION.match(message))

    if _TICKET.search(message):
        return "ticket", "mentions a ticket"
    if _STATUS.search(message):
        return "it_support", "asks about a service status"
    # "How do I reset my password?" is a question; "reset my password" is a request to act.
    if _ACCOUNT_ACTION.search(message) and not is_question:
        return "it_support", "requests an account or access change"
    if _ACCOUNT_INFO.search(message):
        return "it_support", "asks about an account"
    if _TROUBLE.search(message):
        return "troubleshooting", "describes a technical problem"
    if previous and len(message.split()) <= 8 and _FOLLOW_UP.search(message):
        return previous, "follows up on the previous message"
    return "knowledge", "general question"


class Router:
    def __init__(self, llm: BaseChatModel | None) -> None:
        """Without an LLM, only the rules are used."""
        self._llm = llm
        agents = "\n".join(f"- {p.name}: {p.purpose}" for p in PROFILES.values())
        self._prompt = (
            "You route messages in a company support desk to one specialised agent.\n\n"
            f"Agents:\n{agents}\n\n"
            "A question about how something is done goes to knowledge. A request to do it goes "
            "to the agent that can do it. A short follow-up usually stays with the previous "
            'agent.\n\nReply with JSON only: {"agent": "<name>", "reason": "<few words>"}'
        )

    def route(self, text: str, previous: str | None, previous_text: str = "") -> tuple[str, str]:
        if self._llm is None:
            return route_by_rules(text, previous)
        context = f"Previous agent: {previous or 'none'}\nPrevious message: {previous_text or '-'}"
        try:
            reply = call_model(
                self._llm,
                [SystemMessage(self._prompt), HumanMessage(f"{context}\n\nNew message: {text}")],
            )
            found = re.search(r"\{.*\}", message_text(reply), re.DOTALL)
            choice = json.loads(found[0]) if found else {}
            if choice.get("agent") in PROFILES:
                return choice["agent"], str(choice.get("reason", ""))[:200]
            logger.warning("Router reply was not usable, using the rules instead")
        except (LLMError, json.JSONDecodeError):
            logger.warning("LLM routing failed, using the rules instead")
        return route_by_rules(text, previous)
