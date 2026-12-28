"""Talk to the agents in a terminal. Approvals are decided inline by a second demo user.

Usage: python -m scripts.chat [--user alice.johnson] [--role employee]
"""

import argparse

from app.core.config import get_settings
from app.core.container import Container
from app.core.exceptions import AppError
from app.core.logging import configure_logging
from app.core.security import Principal, Role, parse_role


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", default="alice.johnson")
    parser.add_argument("--role", default="employee", choices=[r.value for r in Role])
    options = parser.parse_args()

    settings = get_settings()
    configure_logging("WARNING", settings.log_format)
    print("Loading models and documents...")
    container = Container(settings)
    container.bootstrap()
    user = Principal(options.user, parse_role(options.role))
    approver = Principal("demo.approver", Role.APPROVER)
    thread_id = None
    print("Ready. Type a message, or 'exit' to stop.")
    try:
        while (text := input("\nyou> ").strip()) != "exit":
            if not text:
                continue
            try:
                reply = container.chat.send(user, text, thread_id)
                thread_id = reply.thread_id
                while reply.pending_approval:
                    print(f"\n[approval] {reply.pending_approval.summary}")
                    approved = input("Approve as demo.approver? [y/N] ").strip().lower() == "y"
                    reply = container.chat.decide(approver, reply.pending_approval.id, approved, "")
            except AppError as exc:
                print(f"\n[error] {exc.message}")
                continue
            print(f"\n{reply.agent}> {reply.answer}")
            for c in reply.citations:
                page = f", page {c.page}" if c.page else ""
                print(f"  [{c.number}] {c.title} - {c.section} ({c.filename}{page})")
    except (EOFError, KeyboardInterrupt):
        pass
    finally:
        container.close()


if __name__ == "__main__":
    main()
