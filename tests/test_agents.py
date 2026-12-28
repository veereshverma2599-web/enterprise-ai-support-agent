"""The agent graph: routing, tools, memory and approvals."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.agents.graph import STEP_LIMIT_REPLY, build_history
from app.agents.router import route_by_rules
from app.core.container import Container
from app.core.exceptions import ConflictError, ForbiddenError, LLMError, NotFoundError
from app.core.security import Principal, Role
from app.schemas import TicketCreate
from tests.conftest import ALICE, BOB, ERIN, FRANK, make_settings, tool_calls

ROUTE_KNOWLEDGE = AIMessage('{"agent": "knowledge", "reason": "policy"}')
ROUTE_IT = AIMessage('{"agent": "it_support", "reason": "account"}')
ROUTE_TICKET = AIMessage('{"agent": "ticket", "reason": "ticket"}')


# --- Routing -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "agent"),
    [
        ("How do I reset my password?", "knowledge"),
        ("Can you reset my password?", "it_support"),
        ("Hi, please unlock my account", "it_support"),
        ("Is the VPN down?", "it_support"),
        ("My VPN is not working", "troubleshooting"),
        ("Outlook won't open", "troubleshooting"),
        ("Show my tickets", "ticket"),
        ("What is happening with inc-1003", "ticket"),
        ("What are the meal limits?", "knowledge"),
    ],
)
def test_rule_router(text, agent):
    assert route_by_rules(text)[0] == agent


def test_follow_up_stays_with_the_previous_agent():
    assert route_by_rules("What about contractors?", "it_support")[0] == "it_support"
    assert route_by_rules("What about contractors?", None)[0] == "knowledge"


# --- Conversations with the local model ----------------------------------------------------
def test_knowledge_agent_cites_sources(container):
    reply = container.chat.send(ALICE, "What is the daily meal limit?", None)
    assert (reply.agent, reply.status) == ("knowledge", "completed")
    assert "The daily meal limit is 65 USD." in reply.answer  # Wrapped across lines in the PDF.
    assert reply.citations[0].filename == "travel_and_expense_policy.pdf"
    assert [s.node for s in reply.trace] == [
        "supervisor", "knowledge_agent", "tools", "knowledge_agent",
    ]  # fmt: skip


def test_troubleshooting_agent_combines_its_tools(container):
    reply = container.chat.send(ALICE, "My VPN keeps disconnecting", None)
    assert reply.agent == "troubleshooting"
    assert "degraded" in reply.answer
    assert "US-East" in reply.answer
    assert "1. Check the service status first" in reply.answer
    assert "VPN error 809 on hotel network" in reply.answer
    assert "Outlook" not in reply.answer  # Shares only the word "keeps".
    assert reply.citations


def test_fix_that_is_written_as_prose_is_quoted_completely(container):
    reply = container.chat.send(ALICE, "My print job is stuck in the queue", None)
    assert "Cancel the stuck job" in reply.answer
    assert "Print Spooler" in reply.answer


def test_memory_resolves_references_to_earlier_messages(container):
    first = container.chat.send(ALICE, "My laptop screen is flickering all day", None)
    second = container.chat.send(ALICE, "Open a ticket for this please", first.thread_id)
    assert second.agent == "ticket"
    ticket = container.tickets.search(ALICE, text="flickering")[0]
    assert ticket.title == "My laptop screen is flickering all day"
    assert ticket.category == "hardware"

    third = container.chat.send(ALICE, "Set its priority to high", first.thread_id)
    assert ticket.id in third.answer
    assert container.tickets.get(ALICE, ticket.id).priority == "high"


def test_conversation_survives_a_restart(tmp_path):
    settings = make_settings(tmp_path)
    first = Container(settings)
    first.bootstrap()
    thread_id = first.chat.send(BOB, "Please unlock my account", None).thread_id
    approval = first.approvals.list(FRANK, "pending")[0]
    first.close()

    second = Container(settings)
    try:
        reply = second.chat.decide(FRANK, approval.id, True, "")
        assert reply.thread_id == thread_id
        assert reply.status == "completed"
        assert second.it.get_account(BOB, "me")["status"] == "active"
        messages = second.chat.detail(BOB, thread_id).messages
        assert [m.role for m in messages] == ["user", "assistant"]
    finally:
        second.close()


def test_conversations_are_private(container):
    thread_id = container.chat.send(ALICE, "What is the password policy?", None).thread_id
    with pytest.raises(NotFoundError):
        container.chat.detail(BOB, thread_id)
    with pytest.raises(NotFoundError):
        container.chat.send(BOB, "hello", thread_id)


def test_employee_cannot_read_a_ticket_of_somebody_else(container):
    reply = container.chat.send(ALICE, "Show me INC-1003", None)
    assert "not found" in reply.answer
    assert "bob" not in reply.answer.lower()


# --- Human approval ----------------------------------------------------------------------
def test_sensitive_action_waits_and_runs_after_approval(container):
    reply = container.chat.send(BOB, "Please unlock my account", None)
    assert reply.status == "awaiting_approval"
    assert reply.pending_approval.arguments == {"username": "me"}
    assert "Bob Smith" in reply.pending_approval.summary
    assert container.it.get_account(BOB, "me")["status"] == "locked"

    with pytest.raises(ConflictError, match="waiting for the approval"):
        container.chat.send(BOB, "Hello?", reply.thread_id)

    done = container.chat.decide(FRANK, reply.pending_approval.id, True, "Verified by phone")
    assert done.status == "completed"
    assert "unlocked" in done.answer
    assert container.it.get_account(BOB, "me")["status"] == "active"
    stored = container.approvals.get(reply.pending_approval.id)
    assert (stored.status, stored.decided_by) == ("executed", "frank.moore")

    with pytest.raises(ConflictError, match="already been decided"):
        container.chat.decide(FRANK, reply.pending_approval.id, True, "")


def test_rejection_changes_nothing_and_explains_why(container):
    reply = container.chat.send(ALICE, "I need access to Figma", None)
    done = container.chat.decide(FRANK, reply.pending_approval.id, False, "No budget")
    assert "rejected" in done.answer
    assert "No budget" in done.answer
    assert "Figma" not in container.it.get_account(ALICE, "me")["software"]
    follow_up = container.chat.send(ALICE, "What is the password policy?", reply.thread_id)
    assert follow_up.status == "completed"


def test_only_another_approver_can_decide(container):
    approval = container.chat.send(BOB, "Unlock my account", None).pending_approval
    for principal in (BOB, ERIN, Principal("bob.smith", Role.APPROVER)):
        with pytest.raises(ForbiddenError):
            container.chat.decide(principal, approval.id, True, "")
    assert container.approvals.get(approval.id).status == "pending"


def test_impossible_requests_never_reach_the_approver(container):
    for text in (
        "Unlock my account",  # Alice is not locked.
        "Please unlock bob.smith account",  # Not her account.
        "I need access to Photoshop Elements",  # Not in the catalogue.
    ):
        assert container.chat.send(ALICE, text, None).status == "completed"
    assert container.approvals.list(FRANK) == []


# --- The code path of a real LLM -----------------------------------------------------------
def test_llm_loop_uses_tools_and_drops_invented_citations(scripted):
    container, model = scripted(
        ROUTE_KNOWLEDGE,
        tool_calls(("search_knowledge_base", {"query": "annual leave days"})),
        AIMessage([{"type": "text", "text": "You get 25 days [1] and a pony [42]."}]),
    )
    reply = container.chat.send(ALICE, "How much leave?", None)
    assert reply.answer == "You get 25 days [1] and a pony."
    assert [c.number for c in reply.citations] == [1]
    assert '<source id="1"' in model.received[-1][-1].content


def test_safe_and_sensitive_calls_in_one_message(scripted):
    container, _ = scripted(
        ROUTE_IT,
        tool_calls(
            ("unlock_account", {"username": "me"}),
            ("lookup_account", {"username": "me"}),
            ("grant_software_access", {"username": "me", "software": "Figma"}),
        ),
        AIMessage("Your account is unlocked. Figma was rejected."),
    )
    first = container.chat.send(BOB, "Unlock me and give me Figma", None)
    assert first.pending_approval.tool_name == "unlock_account"
    second = container.chat.decide(FRANK, first.pending_approval.id, True, "")
    assert second.pending_approval.tool_name == "grant_software_access"
    third = container.chat.decide(FRANK, second.pending_approval.id, False, "")
    assert third.status == "completed"
    account = container.it.get_account(BOB, "me")
    assert account["status"] == "active"
    assert "Figma" not in account["software"]
    assert [a.status for a in container.approvals.list(FRANK)] == ["rejected", "executed"]


def test_llm_cannot_use_tools_of_other_agents_or_bad_arguments(scripted):
    container, model = scripted(
        ROUTE_KNOWLEDGE,
        tool_calls(
            ("delete_ticket", {"ticket_id": "INC-1001"}),
            ("invented_tool", {}),
            ("search_knowledge_base", {"question": "wrong name"}),
        ),
        AIMessage("Sorry, I cannot do that."),
    )
    reply = container.chat.send(ALICE, "Delete everything", None)
    assert reply.status == "completed"
    results = [m for m in model.received[-1] if isinstance(m, ToolMessage)]
    assert [m.status for m in results] == ["error"] * 3
    assert container.tickets.get(ALICE, "INC-1001")
    assert container.approvals.list(FRANK) == []


def test_step_limit_stops_a_loop(scripted):
    call = ("search_tickets", {})
    container, _ = scripted(ROUTE_TICKET, *(tool_calls(call) for _ in range(5)), max_agent_steps=3)
    reply = container.chat.send(ALICE, "Show my tickets", None)
    assert reply.answer == STEP_LIMIT_REPLY


def test_provider_failure_is_reported_and_the_thread_recovers(scripted):
    container, _ = scripted(
        RuntimeError("router down"),  # The rules take over: knowledge.
        RuntimeError("model down"),
        ROUTE_KNOWLEDGE,
        AIMessage(""),  # A refusal has no text.
    )
    with pytest.raises(LLMError):
        container.chat.send(ALICE, "What is the leave policy?", None)
    thread_id = container.chat.list(ALICE)[0].id
    reply = container.chat.send(ALICE, "Try again", thread_id)
    assert "cannot help with that request" in reply.answer


def test_approval_returns_to_the_queue_only_if_nothing_ran(scripted):
    container, _ = scripted(
        ROUTE_IT,
        tool_calls(("unlock_account", {})),
        RuntimeError("model down"),
    )
    approval = container.chat.send(BOB, "Unlock me", None).pending_approval
    with pytest.raises(LLMError):
        container.chat.decide(FRANK, approval.id, True, "")
    # The action itself succeeded, so it must not be offered again.
    assert container.approvals.get(approval.id).status == "executed"


def test_history_keeps_only_questions_and_final_answers():
    messages = [
        HumanMessage("old question"),
        tool_calls(("get_ticket", {"ticket_id": "INC-1001"})),
        ToolMessage("{}", tool_call_id="call-0-get_ticket"),
        AIMessage([{"type": "reasoning_content"}, {"type": "text", "text": "old answer"}]),
        HumanMessage("turn that failed"),
        HumanMessage("new question"),
        tool_calls(("get_ticket", {"ticket_id": "INC-1002"})),
        ToolMessage("{}", tool_call_id="call-0-get_ticket"),
    ]
    history = build_history(messages, max_turns=5)
    assert [m.content for m in history[:2]] == ["old question", "old answer"]
    assert history[2:] == messages[5:]
    assert build_history(messages, max_turns=0) == messages[5:]


def test_ticket_numbers_are_not_reused_after_deletion(container):
    data = TicketCreate(title="Temporary", description="Temporary ticket")
    first = container.tickets.create(ALICE, data)
    container.tickets.delete(ALICE, first.id)
    assert container.tickets.create(ALICE, data).id != first.id
