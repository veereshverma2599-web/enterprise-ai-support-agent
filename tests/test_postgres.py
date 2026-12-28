"""Runs the main flow on PostgreSQL. Skipped unless TEST_DATABASE_URL is set."""

import os

import pytest

from app.core.container import Container
from tests.conftest import BOB, ERIN, FRANK, make_settings

URL = os.environ.get("TEST_DATABASE_URL", "")


@pytest.mark.postgres
@pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")
def test_full_flow_on_postgres(tmp_path):
    container = Container(make_settings(tmp_path, database_url=URL))
    try:
        container.bootstrap()
        assert container.tickets.get(ERIN, "INC-1003").requester == "bob.smith"
        assert container.tickets.search(ERIN, text="vpn")
        reply = container.chat.send(BOB, "Please unlock my account", None)
        assert reply.status == "awaiting_approval"
        done = container.chat.decide(FRANK, reply.pending_approval.id, True, "")
        assert done.status == "completed"
        assert container.it.get_account(BOB, "me")["status"] == "active"
        assert len(container.chat.detail(BOB, reply.thread_id).messages) == 2
    finally:
        container.close()
