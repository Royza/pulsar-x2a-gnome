# Security Policy

## Supported version

Security fixes are applied to the latest revision on the default branch.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting feature when available. Please do
not open a public issue for a vulnerability that could cause unintended device
memory writes, arbitrary command execution, or unsafe device permissions.

Include only the minimum information needed to reproduce the problem. Remove
usernames, hostnames, serial numbers, access tokens, and unrelated system logs.

## Device access

The supplied udev rule grants the active desktop session access to the two
tested Pulsar USB IDs. It does not use world-writable USB permissions. Review
the rule before installing it and do not broaden it to unrelated vendor or
product IDs.
