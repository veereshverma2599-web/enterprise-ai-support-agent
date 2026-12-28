---
category: network
owner: Network Operations
version: 3.2
effective_date: 2026-03-01
---
# VPN Setup and Troubleshooting Guide

## Overview

Meridian Systems uses the SecureLink VPN client to protect connections from outside the office. You need the VPN to reach the finance ERP, internal file shares and the engineering network. Microsoft 365 and Slack work without the VPN.

## Install and connect

1. Open the Software Portal on your managed laptop and install SecureLink.
2. Start SecureLink and enter the server address vpn.meridian.example.
3. Sign in with your company username and password.
4. Approve the sign-in request in the authenticator app.
5. Choose the gateway that is closest to you: US-East or EU.

Personal devices are not allowed to connect to the VPN.

## Troubleshooting

### VPN disconnects or drops frequently

1. Check the service status first, because a busy gateway is the most common cause.
2. Switch from the EU gateway to the US-East gateway, or the other way round.
3. Move from Wi-Fi to a wired connection if you can.
4. Turn off the laptop power saving option for the network adapter.
5. Update SecureLink to version 7.4 or later from the Software Portal.

If the connection still drops after these steps, open a ticket and attach the SecureLink log file.

### Error 809: the connection was blocked

Error 809 means that a firewall between you and the gateway blocks UDP ports 500 and 4500. This is common in hotels and airports.

1. Open SecureLink and go to Settings, then Protocol.
2. Change the protocol from IPsec to SSL.
3. Connect again. SSL mode uses TCP port 443, which is rarely blocked.

### Error 691: sign-in was refused

Error 691 means that the username or password was not accepted. Check that Caps Lock is off, then sign in to the company portal to confirm that your password works. If your account is locked, ask the service desk to unlock it.

## Session limits

A VPN session ends after 12 hours. An idle session ends after 30 minutes. Sign in again to continue.
