# 0009 — Store the default link limit in Postgres

## Context

The panel and bot run in separate processes. An environment setting requires a restart and can differ between processes.

## Decision

Migration initializes one stored default at 15 on both upgrades and fresh installations. Retire HASHI_DEFAULT_USER_LINK_LIMIT as a configuration input, including during migration. Preserve existing links and nullable user overrides.

## Consequence

A panel save reaches every caller on its next link creation and survives restart. An explicit override equal to the default remains independent until cleared.
