# 0010 — Show configured access on the fleet map

**Accepted · 2026-12-22.** Decided by the owner for [M50](../milestones/done/M50.md).

## Context

The `client devices` checkbox promised device reports the panel does not have. Recording who connects to what is a charter non-goal. The panel does hold which nodes each user may use. M49 kept the user of a private node off the map and named them only in the selected node's details.

## Decision

A `users` checkbox, off by default, draws each active user and a line to every node their access includes. While it is on, the map may name the users of private nodes. Lines use the same access rule as **Access granted** in node details. The map says that they show configured access.

Two alternatives were rejected. Showing live connections would require the record the charter forbids. Keeping private users off the map would hide names the Users screen already shows behind the same device certificate and password.

## Consequences

- This narrows PM-2. The map and its ordered list may name users only while `users` is on.
- The selected node's details keep naming users whether `users` is on or off, including the node selected when Overview opens. The owner chose this on 2026-12-22 (Q-13).
- With no active users, the map keeps its nodes and hops and says "No active users" (Q-14, settled by the orchestrator).
- A refresh of the open map keeps the checkbox as it was. A fresh visit starts with it off (Q-15, settled by the orchestrator).
- The map cannot answer who is online or which route someone uses. No data is collected to answer either question.
