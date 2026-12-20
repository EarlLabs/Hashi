# 0006 — Drawing the fleet on Overview

**Approved design · 2026-12-20.** Before implementation, the owner approved only the [final clickable prototype](../../docs/design/m49-approved/index.html). The [design record](../../docs/design/m49.md) and [approval notes](../tracker/M49/step-notes.md#current-owner-approval--2026-12-20) identify that version. The sketches below are historical.

## Context

The owner needs to distinguish a client listener from an entry-to-leaf hop, inspect either leg and review a change on desktop or phone. The existing nine tabs keep the other panel operations within reach.

## Decision

Jinja2 renders the SVG elements and the ordered **Named nodes and legs** list from the same fleet records. Both use the same selection links. HTMX loads the selected details below the map. A node can also open on its own page and return to the map.

The panel’s own JavaScript positions the nodes, draws the curves and places the transport and port labels for the available width. It handles drag, pan, zoom, fit and reset without changing fleet configuration. This keeps the drawing interactive without adding a graph library or any other dependency.

## Consequences

- The map draws configured hops and every enabled listener, including direct access to private leaves. The list also exposes disabled listeners. Keyboard users can follow named links to the same controls.
- Node health comes from checks. Grants and eligible link counts come from configuration. The prototype uses sample device reports. The panel shows presence and reported routes as unavailable and displays no live connections or per-user activity.
- An eligible shared draft hop can change its public leaf or leaf port. Transport replacement depends on M47. **Apply hop** saves the reviewed configuration. The owner applies both nodes separately.
- The panel maintains its own label placement. [Round 4](../tracker/M49/acceptance-verdict.md) found that on a phone a direct listener label can sit below the leaf address when two lines converge. The label remains identifiable.

## Historical wireframes

These earlier proposals were never approved for implementation. The [final prototype](../../docs/design/m49-approved/index.html) is the reference for navigation, layout and interaction.

**Desktop sketch.** Illustrative configuration only.

```text
Fleet    Users    Add node    All operations
Ways in                  Entry                    Exits
Client ── XHTTP 443 ──┐
Client ── Reality 8443┴─ [192.0.2.1] ── UDP 51820 ── [Leaf A 192.0.2.2]
                             └──────── UDP 51821 ── [Private 192.0.2.3]

Selected hop   Entry → Leaf A     Configured
New target     [Leaf B ▾]         Transport [current ▾]
Every user on the shared entry hop will exit through Leaf B.
[Apply] [Cancel]                  Edit controls depend on M47.
```

**Phone and accessible list sketch.**

```text
Fleet  | Users | More
Entry  192.0.2.1
  Ways in   XHTTP 443 · Reality 8443
  Hop → Leaf A    UDP 51820  ›
  Hop → Private   UDP 51821  ›
Leaves and private nodes     ›
Selected leg / state / actions
```
