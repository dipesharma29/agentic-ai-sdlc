# 1. Record architecture decisions

Date: 2026-12-08

## Status

Accepted

## Context

Changes to this site are proposed by AI agents and approved by people. A reviewer needs
to see, in the pull request itself, when a change alters the structure of the site and
why.

## Decision

Any change that adds or removes a component, a data source, a dependency or an
integration, or changes how data flows between them, comes with an architecture decision
record (ADR) in this folder and an update to [`../architecture.md`](../architecture.md).

Each ADR is one file named `NNNN-short-title.md`, numbered in order, with the sections
Status, Context, Decision and Consequences.

## Consequences

- The architecture document stays current with the code it describes.
- Reviewers see structural changes, and the reasons for them, in the same pull request.
- Small fixes inside an existing component need no ADR.
