# M47 field decision checklist

**Hold the current AmneziaWG flow intact.** This checkpoint authorizes no field measurements or changes. The owner selects the reachable target (leaf-ams2 or a new leaf) and the trial time and explicitly authorizes measurements before any real trial. Host availability, trial isolation and field performance are unknown.

## Disposable stand

- M47.1–3 record successful rendering and listener-binding tests. Each listener selects its own hop, with refusals and configured direct routes taking precedence. A missing dedicated TCP peer on reapply leaves that listener blocked.
- Use synthetic traffic on disposable entry and leaf fixtures to check the observed exits on both listeners, a listed direct destination, and loss and restoration of the candidate inbound. During failure, ordinary candidate traffic must stop without exiting from the entry. The sibling must keep its expected exit throughout. After recovery, the candidate must resume through its intended leaf.
- Stand traffic evidence belongs to M47.5. Component tests alone establish neither simultaneous field isolation nor performance on the owner's path.

## Owner-only field record

Before scheduling a comparison, establish whether the current product and available topology can bind synthetic probes to both paths concurrently without replacing, reapplying or interrupting the active flow. Record the basis below. If isolation is unknown or impossible, stop. Do not substitute sequential changes to the old flow.

For an authorized trial, compare the same source, destination, payload, concurrency, duration and time window. Record differences in leaf capacity, background load and network path. Agree on acceptable performance and load limits before measuring. Use aggregate synthetic results only. Keep disruptive failure and recovery checks on the stand.

| Observation | Existing AmneziaWG | Candidate TCP |
| --- | --- | --- |
| Simultaneous isolated testing feasible, and basis | | |
| Comparable load and path, expected and observed leaf exit | | |
| Throughput under load (Mbit/s) | | |
| Connection setup time (median and p95, ms) | | |
| Leaf CPU under the same load (% and CPU count) | | |
| Listed direct destination exits at entry | | |
| Failure isolation and recovery (identify stand evidence) | | |

**No-go** if load threatens the old flow, paths or loads cannot be compared, limits are exceeded, exits differ from expectations, direct routing fails, traffic leaks on failure, or recovery is unverified. Stop the trial if the old flow changes. Treat missing evidence as unresolved.

Present the results and limitations to the owner. Movement requires the owner's explicit direction naming the target and cut-over time.

- [ ] **HT-11 — owner only, pending.** After the authorized move, during the owner-selected cut-over window, confirm that the owner’s own devices exit through the chosen TCP leaf. Record the result (pass, fail or inconclusive): ______. Consider retirement only after a recorded pass.

Dissolution of the old hop requires explicit owner direction and timing as well. Do not assume the old UDP flow can be restored.
