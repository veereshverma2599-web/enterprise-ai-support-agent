"""Tools that the agents can call.

The caller's identity is passed in by the graph and is never a tool argument, so a model
cannot act as somebody else. A tool with a ``describe`` function is sensitive: it runs only
after a human has approved the description.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.exceptions import InvalidInputError
from app.core.security import Principal
from app.retrieval.retriever import Hit, HybridRetriever
from app.schemas import Category, Priority, TicketCreate, TicketStatus, TicketUpdate
from app.services.it_operations import ITOperationsService
from app.services.tickets import TicketService


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchKnowledgeArgs(Args):
    query: str = Field(description="What to look for, as a self-contained question or phrase")


class ServiceArgs(Args):
    service: str = Field(
        default="all",
        description="vpn, email, sso, wifi, printing, erp, or 'all' for every service",
    )


class ProblemArgs(Args):
    problem: str = Field(description="Short description of the technical problem")


class UsernameArgs(Args):
    username: str = Field(
        default="me", description="Username such as alice.johnson, or 'me' for the current user"
    )


class SoftwareArgs(UsernameArgs):
    software: str = Field(description="Name of the application, for example Figma")


class TicketIdArgs(Args):
    ticket_id: str = Field(description="Ticket id, for example INC-1001")


class CreateTicketArgs(Args):
    title: str = Field(min_length=3, max_length=200, description="One-line summary")
    description: str = Field(min_length=3, max_length=5000, description="What happens and when")
    category: Category = "other"
    priority: Priority = "medium"


class SearchTicketsArgs(Args):
    query: str | None = Field(default=None, description="Words to find in title or description")
    status: TicketStatus | None = None
    priority: Priority | None = None


class UpdateTicketArgs(TicketIdArgs):
    status: TicketStatus | None = None
    priority: Priority | None = None


class CommentArgs(TicketIdArgs):
    comment: str = Field(min_length=1, max_length=5000)


@dataclass(frozen=True)
class ToolOutput:
    data: Any = None
    hits: list[Hit] | None = None


@dataclass(frozen=True)
class SupportTool:
    name: str
    description: str
    args_model: type[Args]
    run: Callable[[Principal, Any], ToolOutput]
    describe: Callable[[Principal, Any], str] | None = field(default=None)

    @property
    def sensitive(self) -> bool:
        return self.describe is not None

    def parse(self, args: dict) -> Args:
        try:
            return self.args_model.model_validate(args)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}" for e in exc.errors()
            )
            raise InvalidInputError(f"Invalid arguments for {self.name}: {problems}") from exc

    def schema(self) -> dict:
        """Definition in the format that every LangChain chat model accepts."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.args_model.model_json_schema(),
            },
        }


def build_tools(
    retriever: HybridRetriever, tickets: TicketService, it: ITOperationsService
) -> dict[str, SupportTool]:
    def ticket(value: BaseModel) -> ToolOutput:
        return ToolOutput(value.model_dump(mode="json"))

    def describe_delete(p: Principal, a: TicketIdArgs) -> str:
        found = tickets.get(p, a.ticket_id)
        return f"Delete ticket {found.id} ({found.title})"

    def delete(p: Principal, a: TicketIdArgs) -> ToolOutput:
        tickets.delete(p, a.ticket_id)
        return ToolOutput({"result": f"Ticket {a.ticket_id.upper()} was deleted."})

    tools = [
        SupportTool(
            "search_knowledge_base",
            "Search company policies, guides and troubleshooting articles. "
            "Returns numbered sources to cite.",
            SearchKnowledgeArgs,
            lambda p, a: ToolOutput(hits=retriever.search(a.query, access=p.document_access)),
        ),
        SupportTool(
            "check_service_status",
            "Current health of IT services, including known outages and workarounds.",
            ServiceArgs,
            lambda p, a: ToolOutput({"services": it.service_status(a.service)}),
        ),
        SupportTool(
            "find_similar_incidents",
            "Find past incidents that were solved, together with the fix that worked.",
            ProblemArgs,
            lambda p, a: ToolOutput({"incidents": tickets.find_similar_resolved(a.problem)}),
        ),
        SupportTool(
            "lookup_account",
            "Show the lock status, MFA enrolment and assigned software of an account.",
            UsernameArgs,
            lambda p, a: ToolOutput(it.get_account(p, a.username)),
        ),
        SupportTool(
            "reset_password",
            "Force a password reset. A human approver must confirm it.",
            UsernameArgs,
            lambda p, a: ToolOutput(it.reset_password(p, a.username)),
            lambda p, a: it.describe_password_reset(p, a.username),
        ),
        SupportTool(
            "unlock_account",
            "Unlock a locked account. A human approver must confirm it.",
            UsernameArgs,
            lambda p, a: ToolOutput(it.unlock_account(p, a.username)),
            lambda p, a: it.describe_unlock(p, a.username),
        ),
        SupportTool(
            "grant_software_access",
            "Assign a licensed application to a user. A human approver must confirm it.",
            SoftwareArgs,
            lambda p, a: ToolOutput(it.grant_software(p, a.username, a.software)),
            lambda p, a: it.describe_software_grant(p, a.username, a.software),
        ),
        SupportTool(
            "create_ticket",
            "Create a support ticket for the current user.",
            CreateTicketArgs,
            lambda p, a: ticket(tickets.create(p, TicketCreate(**a.model_dump()))),
        ),
        SupportTool(
            "get_ticket",
            "Show one ticket with its comments.",
            TicketIdArgs,
            lambda p, a: ticket(tickets.get(p, a.ticket_id)),
        ),
        SupportTool(
            "search_tickets",
            "List the tickets that the current user may see, newest first.",
            SearchTicketsArgs,
            lambda p, a: ToolOutput(
                {
                    "tickets": [
                        t.model_dump(mode="json", include={"id", "title", "status", "priority"})
                        for t in tickets.search(
                            p, text=a.query, status=a.status, priority=a.priority
                        )
                    ]
                }
            ),
        ),
        SupportTool(
            "update_ticket",
            "Change the status or the priority of a ticket.",
            UpdateTicketArgs,
            lambda p, a: ticket(
                tickets.update(p, a.ticket_id, TicketUpdate(status=a.status, priority=a.priority))
            ),
        ),
        SupportTool(
            "add_ticket_comment",
            "Add a comment to a ticket.",
            CommentArgs,
            lambda p, a: ticket(tickets.comment(p, a.ticket_id, a.comment)),
        ),
        SupportTool(
            "delete_ticket",
            "Delete a ticket. A human approver must confirm it.",
            TicketIdArgs,
            delete,
            describe_delete,
        ),
    ]
    return {tool.name: tool for tool in tools}
