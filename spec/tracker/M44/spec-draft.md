# M44 — spec draft
Ref: 1b60933

The draft gate is automatic. The owner delegated execution of the plan. The decision to keep the dedicated path on publication was taken during the draft review.

**Q-11 is resolved, and the M44 draft check passed.** Publishing the far node preserves its dedicated entry row and hop. Every active subscriber sees both the direct route and the route through the entry after refresh. Restricting the node again withdraws both routes from other subscribers on refresh and revokes their host access on the next apply. The shared exit keeps its original hop throughout. [M44 scenarios](../../c4/private-nodes.c4)

[ADR 0004](../../decisions/0004-bind-private-exits-to-entry-rows.md) records this as a delegated implementation interpretation. Keeping the serving path lets the second subscriber see both routes while the first subscriber continues using the same path.

| Scenario | Planned M44 rules |
|---|---|
| `pn1` · Choose who receives a serving node | **PN-1** selects everyone or one active user. **PN-2** refuses invalid ownership or shared-hop changes. **PN-3** reconciles grants on ownership changes and host credentials on apply. **PN-4** keeps the health probe’s machine credential outside subscriber grants. |
| `pn2` · Private and ordinary routes leave the same entry | **PN-5** binds each dedicated listener to its hop using placement and node data. **PN-6** renders per-hop routing without I/O. **PN-7** preserves the shared exit. **PN-8** makes a failed dedicated hop stop traffic on its route. |
| `pn3` · Inspect routes and change ownership **(revised)** | **PN-9** shows direct and through-entry paths in the panel. **PN-10** preserves and grants both paths on publication. Restricting again uses **PN-3**. |
| `pn4` · Two users try the three-node stand after apply | **PN-11** checks that both private paths carry the owner’s traffic, stay absent from the other link and reject the other user’s credential. **PN-12** forbids recording who connected or where. |
| `pn5` · List, select and check routes from the Mac | **PN-13** lists live subscription routes, including XHTTP. **PN-14** connects only on a unique match. **PN-15** reports connectivity, traffic and observed exit per route. **PN-16** requires script tests and stand runs. |

The two planned endpoints are `GET /panel/nodes/{node_id}/owner` and `POST /panel/nodes/{node_id}/owner`. This revision added no endpoint or rule ID. M44 has no remaining open questions. The draft identifies `0017` as the ownership migration following health revisions `0014`–`0016`.

**Verification.** The local draft check exited `0` across 10 scenarios, 95 steps and 48 cited rules. It reported 95 warnings concerning contract endpoints without scenario coverage and missing path metadata for the entry, leaf and private-node containers. Draft INFO identified both planned endpoints as absent from the generated contract and all 16 PN rules as awaiting ID-bearing tests. Script and stand acceptance remain build gates. Only the M44 diagram and ADR changed in this revision. No commit was created.
