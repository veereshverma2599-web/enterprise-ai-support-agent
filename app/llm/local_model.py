"""A free, deterministic chat model that runs the whole platform without an LLM API.

It is NOT a language model. It plans tool calls with rules, and it answers by extracting
sentences from tool results. It implements the LangChain chat model interface, so the graph,
the tools and the approval flow are exactly the same as with AWS Bedrock.
"""

import json
import math
import re
from collections import Counter
from typing import Any
from uuid import uuid4

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool

from app.rag.context import parse_sources
from app.retrieval.text import tokenize

_TICKET_ID = re.compile(r"\bINC-\d+\b", re.IGNORECASE)
_USERNAME = re.compile(r"(?<![@\w])([a-z]+\.[a-z]+)(?![@\w])", re.IGNORECASE)
_STEP = re.compile(r"^\d+\.\s+")
_PROCEDURE = re.compile(
    r"\b(how (do|can|should) i|how to|steps?|set ?up|fix|solve|troubleshoot|error|not working|slow|"
    r"stuck|keeps?|drops?|dropping|disconnect\w*|cannot|can't|won't|fail\w*|lost|new phone)\b",
    re.IGNORECASE,
)
_ANAPHORA = re.compile(r"\b(it|its|this|that|they|them|those|same)\b|^(and|what about|how about)\b")

_SERVICES = {
    "vpn": r"vpn|securelink",
    "email": r"e-?mail|outlook|mailbox",
    "wifi": r"wi-?fi|wireless",
    "printing": r"print\w*",
    "sso": r"sso|single sign-?on|authenticator|mfa",
    "erp": r"erp",
}
_CATEGORIES = {
    "security": r"phishing|suspicious|malware|virus|stolen|hacked",
    "network": r"vpn|wi-?fi|network|internet|securelink",
    "email": r"e-?mail|outlook|mailbox",
    "access": r"password|account|locked|login|mfa|access",
    "hardware": r"laptop|print\w*|monitor|battery|keyboard|mouse|screen|headset",
    "software": r"software|application|app|install|erp|licen[cs]e|figma|jira|tableau|slack",
}


def _first_match(patterns: dict[str, str], text: str) -> str | None:
    for name, pattern in patterns.items():
        if re.search(rf"\b(?:{pattern})\b", text, re.IGNORECASE):
            return name
    return None


# --- Planning: text -> tool calls --------------------------------------------------------
class _Planner:
    def __init__(self, text: str, history: list[BaseMessage], tools: set[str]) -> None:
        self.text = text.strip()
        self.lower = self.text.lower()
        self.history = history
        self.tools = tools

    def plan(self) -> list[tuple[str, dict]]:
        for step in (self._ticket_action, self._it_action):
            if call := step():
                return [call]
        return self._investigate()

    def _has(self, pattern: str) -> bool:
        return re.search(pattern, self.lower) is not None

    def _last_user_text(self) -> str:
        for message in reversed(self.history):
            if isinstance(message, HumanMessage):
                return str(message.content)
        return ""

    def _ticket_id(self) -> str | None:
        if found := _TICKET_ID.search(self.text):
            return found[0].upper()
        if self._has(r"\b(it|its|that|this|the) ?(ticket)?\b"):
            for message in reversed(self.history):
                if found := _TICKET_ID.search(str(message.content)):
                    return found[0].upper()
        return None

    def _priority(self) -> str | None:
        if self._has(r"\burgent(ly)?\b"):
            return "high"
        found = re.search(r"\b(low|medium|high|critical)\b", self.lower)
        return found[1] if found else None

    def _username(self) -> str:
        found = _USERNAME.search(self.text)
        return found[1].lower() if found else "me"

    def _ticket_action(self) -> tuple[str, dict] | None:
        if "create_ticket" in self.tools and self._has(
            r"\b(create|open|raise|log|file|submit|make)\b[^.?!]{0,40}\bticket\b(?!s)"
        ):
            return "create_ticket", self._new_ticket()
        if "get_ticket" not in self.tools:
            return None

        ticket_id = self._ticket_id()
        if ticket_id:
            if self._has(r"\b(delete|remove)\b"):
                return "delete_ticket", {"ticket_id": ticket_id}
            if self._has(r"\b(comment|note)\b"):
                _, _, body = self.text.partition(":")
                body = body.strip() or self.text
                return "add_ticket_comment", {"ticket_id": ticket_id, "comment": body}
            if self._has(r"\bpriority\b") and (priority := self._priority()):
                return "update_ticket", {"ticket_id": ticket_id, "priority": priority}
            for pattern, status in (
                (r"\bre-?open\b", "open"),
                (r"\bclose\b", "closed"),
                (r"\b(resolve|mark\b.*\bresolved)\b", "resolved"),
            ):
                if self._has(pattern):
                    return "update_ticket", {"ticket_id": ticket_id, "status": status}
            return "get_ticket", {"ticket_id": ticket_id}

        filters: dict[str, Any] = {}
        for word, status in (
            ("in progress", "in_progress"),
            ("resolved", "resolved"),
            ("closed", "closed"),
            ("open", "open"),
        ):
            if re.search(rf"\b{word}\b", self.lower):
                filters["status"] = status
                break
        if priority := self._priority():
            filters["priority"] = priority
        if about := re.search(r"\b(?:about|regarding|mentioning)\s+(.+?)[?.!]*$", self.lower):
            filters["query"] = about[1]
        return "search_tickets", filters

    def _new_ticket(self) -> dict:
        detail = re.sub(
            r"^.*?\bticket\b\s*(?:for|about|because|that|saying|with|:|-|to)?\s*", "", self.text,
            count=1, flags=re.IGNORECASE | re.DOTALL,
        ).strip(" .!?")  # fmt: skip
        # "My laptop is broken, open a ticket": the detail comes before the request.
        before = re.split(
            r"[,.;]?\s*(?:and\s+|so\s+)?(?:can you |could you )?(?:please\s+)?"
            r"\b(?:create|open|raise|log|file|submit|make)\b[^.?!]{0,40}\bticket\b",
            self.text, maxsplit=1, flags=re.IGNORECASE,
        )[0].strip(" ,.!?")  # fmt: skip
        if len(tokenize(detail)) < 2 and len(tokenize(before)) >= 2:
            detail = before
        if len(tokenize(detail)) < 2:  # "Open a ticket for this": use the previous message.
            detail = self._last_user_text() or detail or self.text
        detail = detail[:1].upper() + detail[1:]
        return {
            "title": detail[:120],
            "description": detail,
            "category": _first_match(_CATEGORIES, detail) or "other",
            "priority": self._priority() or "medium",
        }

    def _it_action(self) -> tuple[str, dict] | None:
        if "lookup_account" not in self.tools:
            return None
        user = self._username()
        if self._has(r"\bunlock\b"):
            return "unlock_account", {"username": user}
        if self._has(r"\breset\b.*\bpassword\b|\bpassword reset\b"):
            return "reset_password", {"username": user}
        software = re.search(
            r"\b(?:access to|licen[cs]e for|install|grant (?:me|us)?|seat for)\s+"
            r"([a-z0-9 ]+?)(?:\s+(?:for|on|to|please|now|because|so)\b.*)?[.?!]*$",
            self.lower,
        ) or re.search(r"\b(?:an?|the)\s+([a-z0-9 ]+?)\s+(?:licen[cs]e|seat)\b", self.lower)
        if software:
            return "grant_software_access", {"username": user, "software": software[1].strip()}
        if self._has(r"\b(status|down|outage|running|up|operational|online)\b"):
            service = _first_match(_SERVICES, self.text)
            if service or not self._has(r"\baccount\b"):
                return "check_service_status", {"service": service or "all"}
        if self._has(r"\b(account|locked|software do i|profile)\b") or user != "me":
            return "lookup_account", {"username": user}
        return None

    def _investigate(self) -> list[tuple[str, dict]]:
        calls: list[tuple[str, dict]] = []
        query = self.text
        if len(tokenize(query)) <= 4 and _ANAPHORA.search(self.lower):
            query = f"{self._last_user_text()} {query}".strip()
        if "find_similar_incidents" in self.tools:
            if service := _first_match(_SERVICES, query):
                calls.append(("check_service_status", {"service": service}))
            calls.append(("find_similar_incidents", {"problem": query}))
        if "search_knowledge_base" in self.tools:
            calls.append(("search_knowledge_base", {"query": query}))
        return calls


# --- Answering: tool results -> text -----------------------------------------------------
def _unwrap(text: str) -> list[str]:
    """Join lines that a PDF broke in the middle of a sentence. List items stay separate."""
    joined: list[str] = []
    new_paragraph = True
    for line in (raw.strip() for raw in text.split("\n")):
        if line and (new_paragraph or re.match(r"[-*]\s|\d+\.\s", line)):
            joined.append(line)
        elif line:
            joined[-1] += f" {line}"
        new_paragraph = not line
    return joined


def extract_answer(question: str, sources: list[dict]) -> str:
    """Quote the sentences that share the most informative words with the question."""
    top = sources[0]
    lines = _unwrap(top["text"])
    steps = [line for line in lines if _STEP.match(line)]
    if len(steps) >= 2 and _PROCEDURE.search(question):
        first = lines.index(steps[0])
        intro = " ".join(lines[:first])
        body = "\n".join(steps)
        heading = f"{intro}\n\n" if intro else ""
        return f"{heading}{body}\n\nSource: {top['title']} [{top['number']}]"

    if _PROCEDURE.search(question):
        # Instructions written as prose: single sentences would leave out parts of the fix.
        return f"{' '.join(lines)}\n\nSource: {top['title']} [{top['number']}]"

    units = []  # (source position, text)
    for position, source in enumerate(sources):
        for line in _unwrap(source["text"]):
            line = re.sub(r"^(?:[-*]|\d+\.)\s+", "", line)
            for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", line):
                if len(sentence) > 15:
                    units.append((position, sentence))
    if not units:
        return f"{top['text'].strip()} [{top['number']}]"
    token_sets = [set(tokenize(text)) for _, text in units]
    frequency = Counter(t for tokens in token_sets for t in tokens)
    terms = set(tokenize(question))

    def score(i: int) -> float:
        overlap = sum(math.log(1 + len(units) / frequency[t]) for t in terms & token_sets[i])
        return overlap + (1.0 if units[i][0] == 0 else 0.0)  # Prefer the best-ranked source.

    order = sorted(range(len(units)), key=lambda i: (-score(i), i))
    chosen = sorted(i for i in order[:3] if score(i) >= 0.6 * score(order[0]))
    parts: list[str] = []
    for i in chosen:
        position, sentence = units[i]
        marker = f" [{sources[position]['number']}]"
        if parts and parts[-1].endswith(marker):
            parts[-1] = parts[-1].removesuffix(marker) + f" {sentence}{marker}"
        else:
            parts.append(sentence + marker)
    return "\n\n".join(parts)


def _ticket_line(t: dict) -> str:
    return f"- {t['id']}: {t['title']} ({t['status'].replace('_', ' ')}, {t['priority']} priority)"


def _render(name: str, data: Any) -> str:
    """One readable paragraph per structured tool result."""
    if name == "check_service_status":
        lines = []
        for s in data["services"]:
            line = f"{s['name']} is {s['status']}."
            if s["message"]:
                line += f" {s['message']}"
            lines.append(line)
        return "\n".join(f"- {x}" for x in lines) if len(lines) > 1 else lines[0]
    if name == "find_similar_incidents":
        if not data["incidents"]:
            return ""
        lines = [f"- {i['title']}: {i['resolution']}" for i in data["incidents"]]
        return "Similar incidents were solved before:\n" + "\n".join(lines)
    if name == "search_tickets":
        if not data["tickets"]:
            return "I found no matching tickets."
        return f"I found {len(data['tickets'])} ticket(s):\n" + "\n".join(
            _ticket_line(t) for t in data["tickets"]
        )
    if name == "create_ticket":
        return (
            f"I created ticket {data['id']}: {data['title']}. It has {data['priority']} priority "
            f"and is assigned to {data['assigned_team']}."
        )
    if name == "get_ticket":
        text = (
            f"Ticket {data['id']} ({data['title']}) is {data['status'].replace('_', ' ')}. "
            f"It has {data['priority']} priority and is assigned to {data['assigned_team']}."
        )
        if data["comments"]:
            last = data["comments"][-1]
            text += f" Latest comment from {last['author']}: {last['body']}"
        if data["resolution"]:
            text += f" Resolution: {data['resolution']}"
        return text
    if name in {"update_ticket", "add_ticket_comment"}:
        return (
            f"Ticket {data['id']} was updated. It is now {data['status'].replace('_', ' ')} "
            f"with {data['priority']} priority and {len(data['comments'])} comment(s)."
        )
    if name == "lookup_account":
        text = (
            f"The account {data['username']} ({data['department']}) is {data['status']}. "
            f"MFA is {'enrolled' if data['mfa_enrolled'] else 'not enrolled'}. "
            f"Software: {', '.join(data['software'])}."
        )
        if data["status"] == "locked":
            text += " Ask me to unlock the account if you need access now."
        return text
    return str(data.get("result", data))


def _compose(question: str, results: list[ToolMessage]) -> str:
    parts = []
    for message in results:
        content = str(message.content)
        if message.status == "error":
            parts.append(content)
        elif message.name == "search_knowledge_base":
            if sources := parse_sources(content):
                parts.append(extract_answer(question, sources))
        else:
            parts.append(_render(message.name or "", json.loads(content)))
    parts = [p for p in parts if p]
    if any(m.name == "find_similar_incidents" for m in results):
        parts.append("If this does not solve the problem, ask me to open a ticket for it.")
    if not parts:
        return (
            "I could not find this in the knowledge base. "
            "Try other words, or ask me to open a ticket for the service desk."
        )
    return "\n\n".join(parts)


class LocalSupportModel(BaseChatModel):
    tool_names: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "local-rule-based"

    def bind_tools(self, tools: list, **_: Any) -> "LocalSupportModel":
        names = [convert_to_openai_tool(t)["function"]["name"] for t in tools]
        return self.model_copy(update={"tool_names": names})

    def _generate(
        self, messages: list[BaseMessage], stop=None, run_manager=None, **_: Any
    ) -> ChatResult:
        last_human = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
        text = str(messages[last_human].content)
        results = [m for m in messages[last_human + 1 :] if isinstance(m, ToolMessage)]

        if results:
            reply = AIMessage(_compose(text, results))
        elif sources := parse_sources(text):
            reply = AIMessage(extract_answer(text.rpartition("Question: ")[2], sources))
        elif calls := _Planner(text, messages[:last_human], set(self.tool_names)).plan():
            reply = AIMessage(
                content="",
                tool_calls=[
                    {"name": name, "args": args, "id": f"call_{uuid4().hex}"}
                    for name, args in calls
                ],
            )
        else:
            reply = AIMessage("Please tell me a little more about what you need.")
        return ChatResult(generations=[ChatGeneration(message=reply)])
