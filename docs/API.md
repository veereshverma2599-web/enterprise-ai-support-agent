# API reference

Base URL: `http://localhost:8000/api/v1`. The interactive version is at `http://localhost:8000/docs`.

## Identity

| Mode | How to identify yourself |
|---|---|
| `AUTH_ENABLED=false` (default) | Optional headers `X-User-Id` and `X-User-Role`. The default is `alice.johnson`, `employee`. |
| `AUTH_ENABLED=true` | Header `X-API-Key`. The other two headers are ignored. |

| Role | Rights |
|---|---|
| `employee` | Chat, search, own tickets, own approval requests |
| `agent` | Also: all tickets, staff documents, upload documents |
| `approver` | Also: all tickets, staff documents, decide on approval requests |
| `admin` | Everything, including deletion and evaluation |

## Endpoints

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/health` | none | Status of the database and the vector store |
| POST | `/chat` | any | Send a message to the agents |
| GET | `/conversations` | any | List your conversations |
| GET | `/conversations/{thread_id}` | owner | Read one conversation |
| GET | `/approvals?status=pending` | any | Approvers see all requests, others see their own |
| GET | `/approvals/{id}` | requester, approver | Read one request |
| POST | `/approvals/{id}/decision` | approver, admin | Approve or reject, and continue the conversation |
| POST | `/ask` | any | One RAG answer without agents |
| POST | `/rag/explain` | any | The same answer with the result and time of every retrieval stage |
| POST | `/search` | any | Ranked passages without an answer |
| GET | `/documents` | any | List the documents you may read |
| POST | `/documents` | agent, admin | Upload a PDF, Markdown or text file |
| DELETE | `/documents/{id}` | admin | Delete a document and its chunks |
| GET | `/tickets` | any | Search with `q`, `status`, `priority`, `mine`, `limit` |
| POST | `/tickets` | any | Create a ticket |
| GET, PATCH | `/tickets/{id}` | requester, staff | Read or update a ticket |
| POST | `/tickets/{id}/comments` | requester, staff | Add a comment |
| DELETE | `/tickets/{id}` | admin | Delete a ticket (soft delete) |
| POST | `/evaluation/run` | admin | Run the golden data set |

## Chat

Request. Leave out `thread_id` to start a new conversation.

```json
{"message": "My VPN keeps disconnecting", "thread_id": null}
```

Response:

```json
{
  "thread_id": "5b0f...",
  "status": "completed",
  "agent": "troubleshooting",
  "answer": "Corporate VPN is degraded. ... [1]",
  "citations": [
    {
      "number": 1,
      "title": "VPN Setup and Troubleshooting Guide",
      "filename": "vpn_guide.md",
      "section": "Troubleshooting > VPN disconnects or drops frequently",
      "page": null,
      "snippet": "1. Check the service status first..."
    }
  ],
  "pending_approval": null,
  "trace": [{"node": "supervisor", "detail": "troubleshooting: describes a technical problem", "duration_ms": 0.4}]
}
```

For a sensitive action, `status` is `awaiting_approval` and `pending_approval` holds the request. New messages in that conversation return 409 until somebody decides. These actions are sensitive: `reset_password`, `unlock_account`, `grant_software_access` and `delete_ticket`.

## Approval decision

```json
{"approved": true, "note": "Identity verified by phone"}
```

The response has the same form as a chat response. You cannot decide on your own request unless `ALLOW_SELF_APPROVAL=true`.

## Upload

```bash
curl -X POST http://localhost:8000/api/v1/documents \
  -H "X-User-Role: admin" -F "file=@handbook.pdf" -F "access=all"
```

A file with the same name replaces the earlier version. The response status is `unchanged` when the content is identical. Text files can start with metadata:

```text
---
title: Travel Handbook
category: finance
access: staff
---
```

## Errors

Every error has the same form:

```json
{"error": {"code": "not_found", "message": "Ticket INC-9999 was not found", "request_id": "4f1c..."}}
```

| Status | Code | Meaning |
|---|---|---|
| 401 | `unauthorized` | The API key is missing or wrong |
| 403 | `forbidden` | The role does not allow this |
| 404 | `not_found` | It does not exist, or you may not see it |
| 409 | `conflict` | Already decided, or the conversation waits for an approval |
| 413 | `payload_too_large` | The upload is over `MAX_UPLOAD_MB` |
| 422 | `invalid_input` | The input is not valid; `details` names the fields |
| 500 | `internal_error` | Unexpected error; search the logs for the request id |
| 502 | `llm_unavailable` | The LLM provider failed |

You can send your own `X-Request-ID` header. It is returned in the response and written to every log line.
