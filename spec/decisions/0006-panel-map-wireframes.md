# Fleet map and panel wireframes

**Context.** The owner needs to distinguish an entry listener from an inter-node hop at a glance and repeat the same tasks on a phone.

**Decision proposed for owner review.** Use server-rendered SVG with Jinja2 and HTMX. Named HTML links and forms offer the same selections and actions. This avoids a graph-library dependency. Use configuration for labels and impact previews. Omit activity and usage counts.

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

**Phone and accessible list.** Stack the same navigation, selection and detail below one another. Each row opens by touch or keyboard. Keep focus on the selected detail and return it to the originating row on close.

```text
Fleet  | Users | More
Entry  192.0.2.1
  Ways in   XHTTP 443 · Reality 8443
  Hop → Leaf A    UDP 51820  ›
  Hop → Private   UDP 51821  ›
Leaves and private nodes     ›
Selected leg / state / actions
```

**Task screens**

- Users → Add user → user details → Links → Copy. Show revoke actions, limits when supported by M46, and an expandable Details section.
- Fleet → Add node → checks → node details → enable transport → effect → Apply.
- All operations retains overview, nodes, users, hops, transports, keys, routing, reachability, audit, settings and sign-out, including their existing detail actions.
- Empty fleet offers Add node. A load failure offers retry. Stale selection or uncertain apply outcome returns to current configuration before a fresh preview.

**Consequence.** The owner must review the desktop and phone sketches and explicitly approve them before any panel build. Approval is pending. These sketches introduce no operational endpoints.
