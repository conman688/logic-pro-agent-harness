# Security policy

## Reporting a vulnerability

Please report security problems privately, through GitHub's
[private vulnerability reporting](https://github.com/conman688/logic-pro-agent-harness/security/advisories/new)
for this repository. Do not open a public issue for them.

Include what you found, how to reproduce it, and what it could affect. You will get a reply when
the report has been read.

## Scope

The harness drives Logic Pro on the local Mac through AppleScript, Accessibility and a virtual
MIDI port. It needs the macOS Accessibility and Automation permissions, and it takes over the
mouse and keyboard while it runs. Reports about anything that lets a song spec, brief or project
file run commands, write outside the chosen folders, or reach the network are in scope.

## Supported versions

Only the latest release is supported.
