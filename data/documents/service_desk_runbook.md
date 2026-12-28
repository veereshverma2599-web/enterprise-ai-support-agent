---
category: support
access: staff
owner: Service Desk
version: 1.3
effective_date: 2026-03-20
---
# Service Desk Runbook (Staff Only)

## Verify a caller

Before any account change, call the employee back on the phone number in the HR system and ask for the employee number. Never accept a phone number that the caller gives you. If the check fails, stop and inform IT Security.

## Restart the VPN gateway

1. Confirm in the monitoring dashboard that the gateway load is above 95 percent.
2. Announce a 10-minute interruption in the it-status Slack channel.
3. Drain the sessions of the affected gateway to the other region.
4. Restart the gateway service and wait for the health check to turn green.
5. Close the announcement and record the time in the incident ticket.

## Restore the print server

The floor 3 print server runs on host prn-srv-03. Ask the vendor for a site visit if the host does not answer to the remote console within 15 minutes.
