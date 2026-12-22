# hashi — plan

**Created:** 2026-09-08
**Status:** approved by the owner 2026-09-08 — M1–M11. **M12 was appended
during the overnight field run of 2026-09-08**, under the owner's standing rule
that a field bug no milestone covers becomes a new milestone: it concerns
something the plan already aimed at (walking M8–M10 on the stand) and it lands
in `infra`, so implementing it in the same run is pre-approved.
**Source:** the first real deployment. Every item below was found by *running* the
product on a rented host, not by reading the tree. None of them is caught by
`make test`, and none of them was visible from inside the repository.

Charter: `docs/product/charter.md`. Frozen acceptance criteria:
`docs/research/product-owner-ohno-4/research.md` §3. Provider research:
`docs/research/research-vps-provider-shape-a/research.md`.

---

## Execution order — set by the owner 2026-12-13

The open milestones, in the owner's order. Each one is built in turn; this order is
the owner's approval to start them in sequence.

1. **M45** — XHTTP as the entry's one way in, on 443.
2. **M43** — node health watch with Telegram alerts. Stand acceptance passed on 2026-12-20.
3. **M44** — private nodes and the owner's client scripts. Stand acceptance passed on 2026-12-20.
4. **M48** — the panel on the open internet behind mTLS. Stand checks passed on 2026-12-20. Mac and iPhone acceptance remains open.
5. **M49** — the panel redesign: the fleet as a map.
6. **M47** — the entry's hop over TCP instead of AmneziaWG.
7. **M35** — one link, a page with plain and with-rules configs per app.
8. **M46** — link limits set live in the panel. Stand acceptance passed on 2026-12-20.
9. **M50** — users and their access on the map. Asked for and approved by the owner on 2026-12-22, without live connection data. Closed by the owner on 2026-12-22.

Moving the entry's hop off `leaf-ams` is **not** to be done until the owner asks for it
(the owner's decision, 2026-12-13).

## General rules for every milestone below

- **M1 gates the verification of everything else.** Until `apply` takes effect, a
  correct change and an incorrect one both look broken on a live node. Order the
  work accordingly.
- **M4 now runs BEFORE M1 — changed during the field run of 2026-09-08, with
  evidence.** The first apply against a real host prepared by M11's script
  returned `409: a node cannot go from draft to degraded`, and the control
  plane's log recorded exactly one line about it: `domain error: conflict`. The
  real reason — whatever actually failed on the node — was destroyed before it
  could be raised, because `set_node_state(DEGRADED)` throws on the forbidden
  transition while it is handling the original failure. M1 and M2 are diagnosed
  by applying to a live node and reading what comes back, so M4.1 is not a
  follow-up to them; it is the instrument they are diagnosed with. This plan
  already said as much — *"this is how M2 hid itself on the first run"* — it
  simply sequenced it as a consequence rather than a prerequisite.
- **The lesson that produced this plan:** everything checkable by *rendering*
  works; everything checkable only by *running* does not. A milestone is not done
  because its output looks right.
- **Do not rent the Russian host yet.** It would cost money and buy nothing until
  M2 and M3 are done — you would get two working nodes and no working hop between
  them.
- **Where a milestone says `acceptance: yes`, its scenario needs a real node.**
  The disposable stand in `scripts/acceptance/stand.sh` brings up a control plane,
  a database and a delivery endpoint — it has no data plane, no tunnel and no
  second host. M1, M2, M3 and M7 are therefore field observations on rented
  hardware, and the stand cannot discharge them. Say so in the verdict rather
  than passing them on a panel that looked right.
- **M8, M9 and M10 are the exception to that rule.** They are panel work, and the
  stand is exactly the right instrument for them: a control plane, a database and
  a delivery endpoint is all their scenarios need. Walk them on the stand — and
  walk them, rather than passing them because the screenshot matched the design.
- **`make test` never proves a tunnel carries traffic**, and it cannot prove the
  charter's first success criterion. See "What this plan does not cover".

---

## Where things stand

**Update 2026-12-06. M42 is implemented and independently reviewed:** owner-approved Telegram usernames bind
to numeric account IDs; approved users and the owner manage their own links, and
the owner can list/remove users. All 1,381 control tests and six deployed Telegram
scenarios passed; review converged clean in two rounds. All four native Linux CI
jobs passed. [PR #18](https://github.com/EarlLabs/Hashi/pull/18) is merged and
`main` and `develop` contain the release. **Production deployment completed** on
the replacement entry/panel host supplied by the owner. Migrations 0012 and 0013
passed a production-copy rehearsal and preserved all existing users, links and
credentials on the live database. All 11 existing links answer over HTTPS; the
panel, bot and bot egress are healthy, and Telegram polling started without errors.
See [deployment evidence](tracker/M42/deployment.md), [merge status](tracker/M42/merge.md)
and [the M42 outcome](tracker/M42/outcome.md). A real Telegram command/phone walk
remains unperformed.

**Ownership follow-up 2026-12-06.** At the owner's request, the 11 legacy device
users were consolidated into five users with 4, 2, 3, 1 and 1 links. Links now have
device labels, and the owner's existing four links are bound to the configured
Telegram owner ID. The service link was matched to the running bot egress
interface's public identity. All tokens and credential material were preserved;
both delivery formats were unchanged for every link. See
[ownership consolidation](tracker/M42/ownership-consolidation.md).

**Bot inventory follow-up 2026-12-06.** `/users` now lists every User by its panel
name, active link count, effective limit and Telegram status. Users without
Telegram admission are visible and removable by User ID; listing them grants no
bot access. PR #19 passed all native Linux CI jobs, merged and deployed. The
production inventory check sees all five users and 11 links; public delivery and
bot polling remain healthy. See [inventory deployment](tracker/M42/inventory-deployment.md).

**Existing-user Telegram connection follow-up 2026-12-06 (UTC).** The bot now
offers `/connectuser <user-id> @username` to attach Telegram access to an existing
User while preserving links and limits. `/users` includes the command template;
`/adduser @username` explicitly creates a new User. PR #20 passed independent
review, 1,394 control tests, eight deployed Telegram scenarios and all four Linux
CI jobs, then merged to `main` and deployed. The requested live account repair
preserved all 12 links and 60 credentials across five Users. See
[connection deployment](tracker/M42/telegram-connection-deployment.md).

**Update 2026-12-06. M41's default-five implementation is complete and reviewed.**
One user owns independent subscription links, with a configurable default of **5**
and a per-user override. API/panel management, delivery isolation, migration and
concurrency checks are implemented. Static verification passed: 1,356 control,
1,010 edge and 680 infrastructure tests; all 86 deployed control scenarios passed.
Independent review converged clean in two rounds after fixing a false-success
revocation report and a missing empty-config notice. All four native Linux CI
jobs, including full end-to-end acceptance, passed on implementation commit
`ed1465e`. [PR #17](https://github.com/EarlLabs/Hashi/pull/17) is merged;
the owner requested landing the reviewed development tree on `main`, and both
`main` and `develop` now contain it. Production-copy migration rehearsal and the
production upgrade completed with M42; existing links still answer over HTTPS.
Visual panel acceptance remains open. See the [deployment evidence](tracker/M42/deployment.md),
[implementation outcome](tracker/M41/outcome.md) and
[subsequent CI verification](tracker/M41/ci-verification.md). The older proposal's
groups, moving links between users and bot `/addconfig` are deferred. The
[December 5 checkpoint](tracker/M41/checkpoint.md) records the earlier stop;
its [carry-over](tracker/M41/carry-over.md) is historical. The dated updates below
describe earlier states.

**Update 2026-11-04.** **M37 and M38 are both done** — the owner-only Telegram bot (`/adduser`, pushes to the nodes, replies with links) and its two follow-on commands (`/nodes` lists the serving nodes that are behind; `/apply <name>` is the Nodes screen's Apply from the phone). Each was built step by step, reviewed with nothing stopped at a cap, and accepted on the stand's fake Telegram. Branches `task/M37` (PR #11) and `task/M38` (PR open) both target `develop`. The owner's own walk is all that remains for either: a real bot reached from the Russian control-plane box, then a user added and a node applied from the phone — neither observable on a stand. M35 stays deferred; M36's real-host walk is the owner's. **Nothing else is queued.** The 2026-11-02 text below is history.

**Update 2026-11-02.** **M37 is done** — built, reviewed (nothing stopped at a cap) and accepted on the stand in two rounds; the branch `task/M37` is pushed and its PR targets `develop`. The owner's own walk remains: a real bot from the Russian control-plane box, then the phone. **M38 is next** on the same branch. The 2026-11-01 text below is history.

**Update 2026-11-01.** **M37 and M38 are PROPOSED and await the owner's approval** — M37 is an owner-only Telegram bot that adds a user, pushes them to every serving node by itself and replies with the panel's links (five steps, five decisions at its foot: scope, the `httpx` dependency, the fake Telegram on the stand, the acceptance line, the command's name); M38 adds `/nodes`, the panel's "behind" block in the bot's words, and `/apply <name>`, the Nodes screen's Apply from a phone (three steps, three decisions). Nothing of either is built. M36 is merged to `develop` (PR #10) and still marked `→`: its real-host walk is the owner's. M35 stays deferred.

**Update 2026-10-03.** The owner closed M24, M26, M31, M32, M33 and M34 after their real-host walks. The owner has not yet checked any of them from a phone. `develop` holds all of it (PRs #5–#8). **Nothing is open.** The owner dropped **M27** and **M30** and deferred **M35** on 2026-10-03. M16.3's resolver findings are still not dispatched. The 2026-10-02 text below is history.

**As of 2026-10-02. 26 of 31 milestones are closed (✅); five are open — M24, M26, M27,
M30, M31.** Everything before that is in the milestone sections below and in git.

**Where the code is.** `develop` holds M27's steps 27.1–27.7 and 27.9 (PR #4). Nothing
since is merged: `task/M26-fix-round-5` → `task/M31` → `task/M24` → `task/M27.8` are
stacked in that order, each on the one before, and none of them is pushed.

### Built and closed in code on 2026-10-02

- **M26 fix round 5, and the owner's decision on an unreachable host.** Walk 4's two
  blockers — *a port held is not a node serving* and *a condemned node empties every
  link* — are fixed, and **both were confirmed on real hosts on 2026-10-02** (below). The
  owner's rule that came with it: *a health verdict may warn the operator; it may never be
  why a user's link comes back empty* (`docs/decisions.md`, 2026-10-02).
- **M31** — the ten defects the 2026-10-02 field walk and restore walk found. Review clean
  in round 1. The real-host re-walk ran the same day and reported two lows, both fixed on
  `task/M27.8` (M31, *Found in the real-host re-walk*); its verdict on the rest is the
  orchestrator's to record.
- **M24** — the panel hands over the config-file link beside the subscription link (the
  owner's *one URL per config shape*). The owner accepted, the same day, that a config-file
  user re-imports after a key rotation or a replaced node; the charter now says its "never
  re-add anything" holds for subscription-link users. Walked on real hosts the same day:
  the config-file flow worked on the leaf in a container client; no real phone or desktop
  app was tried (M24's done-when).
- **M27.8** — the runbook is one installation procedure; see M27.

Closed before this and unchanged: **M28** (restorable on a machine it never ran on, done
2026-09-26) and **M29** (one word for the person who uses this, done 2026-09-23).

### What the real hosts showed on 2026-10-02

Two test hosts: one in Russia carrying the control plane and the entry, one abroad
carrying the leaf — the co-located arrangement **C+E | L** (the notation of M27.4's
table), which is the arrangement the owner runs, there with several leaves abroad.

- **A fresh install of that arrangement, from `task/M26-fix-round-5`.** `vless-reality` on
  the entry with a decoy of its own, an `amneziawg` hop entry → leaf. A stock xray client
  built from the subscription URL alone, run from a throwaway container: its exit address
  was the leaf's; 8 of 8 DNS lookups crossed the hop interface and none left by the entry's
  uplink; stopping the hop stopped the traffic, with no fallback to the entry's address.
- **M26 on real hosts.** Removing the hop's peer live made the probe report `not_serving`
  with the transport's own explanation. Stopping the entry's xray left the node `active`
  and the subscription still carrying its entry.
- **Backups.** The daily schedule installed and the first offsite upload succeeded.
  Restore from the bucket on a machine that had never run this (a privileged dind
  container), with the CA endpoints and port 22 blocked: one command; the restored
  subscription body was sha256-identical to the live one, and the node, user,
  subscription, credential and node-transport counts were equal. That walk is where M31's
  defects came from.

**Not proven by any of it, or by anything else:** surviving a Russian mobile whitelist
shutdown. That is a field observation on a real Russian network.

### What is open

- **M31 and M24's acceptance** — the real-host re-walk ran on 2026-10-02; its two lows are
  fixed, and closing either milestone is the orchestrator's verdict, not yet recorded here.
  What it was to see: `spec/tracker/M31/carry-over.md`, `spec/tracker/M24/carry-over.md`.
- **M26** — its loop ends with a walk that finds nothing blocking. The 2026-10-02 walk
  found M31's defects, so the M31 re-walk (also 2026-10-02) is the next walk of that loop.
  It reported two lows and nothing blocking that this plan has been told of; whether it
  ends the loop is the orchestrator's verdict. The 14 hand-typed numbers per hop stay
  skipped by the owner.
- **M27** — built and merged except 27.8, which lands on `task/M27.8`. **No real host has
  run the arrangement it exists for** (C+L | E, an entry answering its own users'
  refreshes while the control plane is abroad); its acceptance walk has not happened.
- **M30** — wildcard issuance by the control plane. The owner approved the dependency in
  principle (2026-10-02) and has not chosen a provider. Not needed for C+E | L — see M30.
- **M16.3** — seven resolver acceptance findings, recorded as carry-over
  (`spec/tracker/M16/carry-over.md`), never dispatched.

The lesson that opened this plan still holds:

> Everything checkable by **rendering** works. Everything checkable only by
> **running** does not.

---

## Milestones, one file each

One file per milestone since 2026-12-13: open ones in `milestones/`, closed and dropped ones in `milestones/done/`. Their text is unchanged by the split.

## Open

- → M48 — The panel opens from anywhere, but only on the owner's own devices (mTLS) · [M48](milestones/M48.md)
- → M47 — The entry leaves the country over TCP, not AmneziaWG · [M47](milestones/M47.md)
- → M45 — XHTTP becomes the Russian entry's one way in, on 443 · [M45](milestones/M45.md)

## Done

- ✅ M1 — `apply` must actually take effect · [M1](milestones/done/M1.md)
- ✅ M2 — The WireGuard family must start at all · [M2](milestones/done/M2.md)
- ✅ M3 — The entry node must route friend traffic into the hop · [M3](milestones/done/M3.md)
- ✅ M4 — Failures must report themselves honestly · [M4](milestones/done/M4.md)
- ✅ M5 — Tests that catch "renders but does not run" · [M5](milestones/done/M5.md)
- ✅ M6 — Deployment hygiene · [M6](milestones/done/M6.md)
- ✅ M7 — Panel off the public internet · [M7](milestones/done/M7.md)
- ✅ M8 — The console the owner actually lives in · [M8](milestones/done/M8.md)
- ✅ M9 — The fleet screens, and the old page retires · [M9](milestones/done/M9.md)
- ✅ M10 — The two screens that need records this project does not keep · [M10](milestones/done/M10.md)
- ✅ M11 — One script prepares a host to be a node · [M11](milestones/done/M11.md)
- ✅ M12 — The acceptance hands must actually hold a browser · [M12](milestones/done/M12.md)
- ✅ M13 — A node the control plane logs into as anything but root · [M13](milestones/done/M13.md)
- ✅ M14 — A WireGuard-family node accepts a friend and carries nothing · [M14](milestones/done/M14.md)
- ✅ M15 — A transport enabled for friends locks that node out of a hop, permanently · [M15](milestones/done/M15.md)
- ✅ M16 — The exit is Amsterdam, the DNS lookup is still Russia · [M16](milestones/done/M16.md)
- ✅ M17 — A WireGuard-family transport can serve exactly one friend · [M17](milestones/done/M17.md)
- ✅ M18 — A node that cannot work says so before it fails · [M18](milestones/done/M18.md)
- ✅ M19 — What a node needs that nothing checks · [M19](milestones/done/M19.md)
- ✅ M20 — Plain WireGuard cannot exit on a ufw host · [M20](milestones/done/M20.md)
- ✅ M25 — Prove route A carries: friend → entry → hop → leaf → internet · [M25](milestones/done/M25.md)
- ✅ M26 — "Everything is deployed by one script" is not what ships · [M26](milestones/done/M26.md)
- ✅ M29 — One word for the person who uses this, and the product already picked a different one than the code did · [M29](milestones/done/M29.md)
- ✅ M28 — The control plane must be restorable on a machine it has never run on · [M28](milestones/done/M28.md)
- ✅ M49 — The panel, redesigned: the fleet as a map, everyday tasks in a few clicks · verified 2026-12-20 · [M49](milestones/done/M49.md)
- ✅ M35 — Optional device routing through the subscription · lab verified 2026-12-21 · [M35](milestones/done/M35.md)
- ✅ M46 — The link limit is set in the panel, for everyone or for one user, and applies at once · verified 2026-12-20 · [M46](milestones/done/M46.md)
- ✅ M44 — A node for one user, reachable directly and through the entry · verified 2026-12-20 · [M44](milestones/done/M44.md)
- ✅ M43 — The owner hears about a dead node from Telegram, not from a user · verified 2026-12-20 · [M43](milestones/done/M43.md)
- ✅ M42 — Approved Telegram users manage their own links · [M42](milestones/done/M42.md)
- ✅ M41 — A user owns multiple links with configurable limits · [M41](milestones/done/M41.md)
- ✅ M40 — The bot's traffic to Telegram leaves through a hashi leaf · [M40](milestones/done/M40.md)
- ✅ M39 — The add-user bot moves into its own container, tied to the panel over the local docker network · [M39](milestones/done/M39.md)
- ✅ M38 — The bot says which nodes are behind, and applies one when told · [M38](milestones/done/M38.md)
- ✅ M37 — The owner adds a user from their own Telegram account · [M37](milestones/done/M37.md)
- ✅ M36 — Losing the entry box costs two commands and a DNS change · [M36](milestones/done/M36.md)
- ✅ M34 — Sites that only open from Russia leave from the entry, not through the hop · [M34](milestones/done/M34.md)
- ✅ M33 — The owner reaches the panel from any of their devices without `ssh -L` · [M33](milestones/done/M33.md)
- ✅ M32 — Adding a user reaches the nodes by itself · [M32](milestones/done/M32.md)
- ✅ M31 — What the real-host field walk and the restore walk found on 2026-10-02 · [M31](milestones/done/M31.md)
- ✖ M30 — The wildcard for delivery is issued by this control plane, not by hand · [M30](milestones/done/M30.md)
- ✖ M27 — The delivery endpoint cannot leave Russia with the control plane · [M27](milestones/done/M27.md)
- ✅ M24 — The panel never shows the URL that delivers a config-file transport · [M24](milestones/done/M24.md)
- ✅ M23 — Walk the whole platform on the real hosts, and loop until nothing blocks · [M23](milestones/done/M23.md)
- ✅ M22 — The probe says a crash-looping transport is serving · [M22](milestones/done/M22.md)
- ✅ M21 — A gate that fails at random is a gate people stop reading · [M21](milestones/done/M21.md)
- ✅ M50 — The map shows who may use which node · closed 2026-12-22 · [M50](milestones/done/M50.md)

---

## Decisions needed from you

| # | Decision | Blocks |
|---|---|---|
| 1 | Charter amendment: panel leaves the public URL | M7 |
| 2 | Tailscale or Headscale | M7 |
| 3 | Behaviour when a hop is down — fail closed, or exit locally and say so | M3 |
| 4 | Whether to bump `xray-core` from the pinned `1.8.24` (roughly two years behind the ≥ `25.12.8` that 2026 field guidance names as the detection threshold). A data-plane pin bump has a security argument on both sides — new upstream means new defaults and new detectability | — |
| 5 | What to do with `/var/log/ufw.log` on the live host | M6 |
| 6 | What replaces the design's per-user numbers — "throughput now", "last seen", node "load" — and whether the Traffic screen is dropped outright. All four are charter non-goals; the design was drawn without the charter | M8 |
| 7 | Vendor Barlow and Barlow Condensed as woff2 files in the repository (OFL, a few hundred kilobytes), or drop to a system-font fallback and accept that the console is not quite the drawing. The design system's stylesheet fetches them from Google, which the panel must not do | M8 |
| 8 | Whether an audit log exists at all and what it may record, and what a Settings screen may change when the values come from the environment | M10 |
| 9 | The visible word for a person who uses the mesh: the design says "users", the charter and the whole codebase say "friends". Recommended: keep `friend` in the code, decide only the label | M8 |

**Answered by the owner on 2026-09-08**, ahead of the field run:

- **1 — yes.** The panel leaves the public URL; the charter is amended.
- **2 — Tailscale.** Chosen over Headscale with the lock-out risk below understood.
- **3 — fail closed.** No exit at all beats a silent Russian one.
- **5 — off and gone.** `ufw logging off`, and the existing file deleted. Both
  hosts are test hardware and their data is expendable.
- **6 — the proposal below**, as written.
- **7 — vendor the woff2 files.** The panel fetches nothing from a third party.
- **8 — a simple audit log**, and a Settings screen to match.
- **9 — "users".** The panel says users; `friend` stays the word in the models,
  the services, the API and the tests. The label is a template concern and does
  not travel into the code.
- **Still open: 4** (the `xray-core` pin), which blocks nothing.

---

## Where the field run left the plan, 2026-09-09

The plan grew from 11 milestones to 20. **Nine were appended during the run**, and
every one of them came from running the product rather than reading it:

| | how it was found |
|---|---|
| M12 | ran the acceptance driver once — it cannot hold a browser |
| M13 | first apply to a prepared host — the control plane needs root |
| M14 | asked for a page, not a handshake |
| M15 | tried to build the hop — a friend-facing transport locks the node out, permanently |
| M16 | reviewer, minutes after the two-hop worked — the exit is Amsterdam, the DNS is still Russia |
| M17 | added a second friend — a WireGuard transport serves exactly one |
| M18 | pressed apply on a node with nothing enabled |
| M19 | a host whose sshd takes keys from cloud metadata |
| M20 | asked which netfilter ruleset the rules landed in |

Plus **M4.4–M4.6** and **M6.4–M6.6** appended inside existing milestones.

**Every one of them passed `make test`.** That is this plan's own thesis holding
nine more times: *everything checkable by rendering works; everything checkable
only by running does not.*

**M6.6 is the one that explains the rest.** `make test` excludes e2e by design and
CI runs the same three zone targets, so **nothing runs `tests/e2e/` at all** —
which is why `panel-bootstrap.sh`'s own idempotency scenario has been failing for
as long as it has existed. The check was written. Nothing executed it.

**On decision 2, the trade-off worth restating:** Tailscale's coordination is a US
service that may be unreachable from Russia. If it is down exactly when an
emergency rotation is needed, you are locked out of your own panel — the failure
lands precisely on the scenario the panel exists for. **Headscale** (self-hosted
coordination) avoids that.

**On decision 6, what I would propose if you want a default:** keep all four
positions in the layout and fill them with facts the control plane already holds —
nodes online, active friends, hops established and transports enabled for the stat
cards; `added` instead of `last seen` in the friends table; drift against the
applied digest instead of node `load`. Drop the Traffic screen outright and give
its sidebar slot to nothing: a screen that exists to say "we do not measure this"
is an invitation to add the measurement later.

Still open from before: **C** and **E** in `docs/product/backlog.md`, both awaiting
you, E wanted by M4.

---

## What this plan does not cover

- **Criterion 1 — "survives a mobile whitelist shutdown".** Not reachable by any
  foreign box from any provider at any price: whitelist mode leaves roughly 57
  *Russian* services reachable. No item here moves it, and none pretends to.
- **Throughput and DPI survival.** The live client proves a tunnel carries traffic;
  it proves nothing about speed, or about how long this IP stays unblocked.
- **Every arrangement on real hosts.** The co-located C+E | L has been walked on real
  hosts (2026-10-02); C+L | E and C | E | L — the arrangements in which an entry answers
  its own users' refreshes — have run on the disposable stand only (M27).
- **A leaf node's console.** There is none, deliberately — a node runs only its
  data-plane container, exposes nothing for management, and never dials the control
  plane. Nothing to build.
