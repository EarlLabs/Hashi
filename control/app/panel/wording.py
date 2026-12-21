"""The boundary where a service's sentence becomes the panel's page copy.

WHAT: puts a refusal's directions into the console's own words, where a service wrote
      them for any caller; composes the one sentence per recorded change that the audit
      screen puts in front of the operator; and still filters the word this codebase
      used to call a user by — ``friend`` — out of anything a page renders.
WHY:  the original reason was decision 9 of ``spec/PLAN.md``'s *Decisions needed from
      you* (2026-09-08): the code said ``friend``, the page said ``user``, and the
      panel had held the first half and leaked the second — a duplicate nickname was
      refused with *"a friend called 'dima' already exists"* on a screen where every
      other word says user. **M29 reversed that decision** (``docs/decisions.md``,
      2026-09-22): the code says ``user`` too now, so the word half of this boundary
      has nothing left to translate and is kept only as the filter that says so. What
      it does NOT keep is a claim about where the words diverge, because they do not.
      The directions half is untouched by any of that and is the live half.
HOW:  every server-composed sentence a CONSOLE template renders passes through
      ``for_the_page`` — the mutation result's toast and banner, the add-user dialog's
      field error, and, since M17.1b, a tuning box's HINT (``panel/routes.py``'s
      ``_in_the_pages_words``, wired into the establish-hop, enable-transport and
      replace-parameters dialogs). Applying it in one helper each is what makes the rule
      checkable by reading ``panel/routes.py`` rather than every service.

      The hint was the one that had been missed, and it went unnoticed while no shipped
      transport's ``description`` used the word: a box's hint is written in a transport's
      own package and rendered straight onto a dialog, which makes it as much page copy
      as any sentence a service composes. M17 widened ``peer_tunnel_address``'s
      description and three dialogs started saying "friends" at once. So the claim this
      header used to make — that there is nowhere it is NOT applied — is not made any
      more: it was true of the surfaces M9.6 left, and a new surface is how it stops
      being true. What replaces it is the list above and the audit of it in
      ``tests/control/test_the_console.py``.

The two translations were the same boundary seen from two sides. ``friend`` is a word
this codebase no longer uses and a page must never show; "the Nodes screen" is a word of
the PAGE's that a service must not compose, because the same sentence is answered to
``POST /api/nodes/{id}/apply``, where there is no screen and the caller is not looking at
one. Both are fixed at the moment a sentence becomes page copy, and nowhere else.

Two things are never translated, because they are not ours to rewrite:

* anything in QUOTES. Services quote operator data with ``{value!r}``, so a person
  nicknamed ``friend`` is refused with *"a user called 'friend' already exists"* —
  our word changed, theirs untouched.
* the value named by ``keeping``, for the sentences the PANEL composes itself with a
  bare interpolation — a toast reading ``{nickname} added``. There is no word of ours
  in those to confuse it with, which is why ``keeping`` is not used on a sentence a
  service wrote: there the quotes already say which part is data.
"""

import dataclasses
import datetime
import re
from collections.abc import Sequence

from control.app.models import AuditAction
from control.app.services import apply, console

# ``friend``/``friends``/``friend's``/``friends'`` — the shapes a sentence in this
# codebase used to be written in, before M29 made the code's word ``user`` as well.
# Nothing composes them any more, so this fires on nothing; it is kept as the filter
# that keeps it that way, and removing it (with ``keeping`` and the quote protection
# below, which exist only to hold operator data out of it) is a redesign of this
# module rather than the vocabulary swap M29.4 was. Word-bounded on purpose: a
# nickname like ``friendly`` was never the code's word and must come through untouched.
_THE_CODES_WORD = re.compile(r"\b(friend)(s'|'s|s)?\b", re.IGNORECASE)

# A quoted value, in the shape ``{value!r}`` produces. The lookaround is what keeps an
# ordinary possessive out of it: in "every active friend's subscription" the
# apostrophe follows a letter, so it opens nothing, and the sentence still translates.
_QUOTED_DATA = r'''(?<![A-Za-z])'[^']*'(?![A-Za-z])|"[^"]*"'''

# Where an operator is sent, in the console's own words — M18's acceptance, round 2.
#
# The second thing this boundary translates, and it crosses it for the same reason
# ``friend`` does. ``POST /api/nodes/{id}/apply`` was answering a script with "Enable a
# transport on it from the Nodes screen, then apply it" and "Nothing else in this panel
# stops a node serving what it was last given": correct prose for a banner, and directions
# to a place the caller of an API is not in. A service composing panel copy is the exact
# direction this module exists to stop, so the service states what is true of this control
# plane however it is driven and the console says it the console's way.
#
# KEYED BY THE CONSTANT, never by a copy of its text: ``services/apply.py`` owns the
# sentence, and a mapping keyed on a literal here would stop matching — silently, with the
# API's wording appearing on the console — the first time that sentence is edited.
#
# The values are the console's existing words, unchanged from what M18's acceptance walked
# and approved. What moves between the two versions is only where the operator is sent;
# every other clause of a refusal is the same fact for both readers and is written once.
_THE_CONSOLES_DIRECTIONS: dict[str, str] = {
    apply.ENABLE_ONE_HERE: (
        f"Enable a transport on it from {apply.WHERE_TO_RETRY}, then apply it."
    ),
    apply.OFFER_ONE_AGAIN: (
        f"Offer one of its transports again from {apply.WHERE_TO_RETRY} — making it "
        "available to eligible links — and apply."
    ),
    apply.NOTHING_STOPS_A_SERVING_HOST: (
        "Nothing else in this panel stops a node serving what it was last given."
    ),
    # M23. The console can name the control the operator presses; an API caller has no
    # row and no button, so the service's own clause says only what has to happen.
    apply.GIVE_IT_A_KEY: (
        f'Give it one with "ssh key" on its row on {apply.WHERE_TO_RETRY}, then try '
        "again."
    ),
    # M23, round 3. The fifth, and the one place a pool's size is actually changed — which
    # is not the screen this refusal is read on. There is no resize control on the Nodes
    # screen, so an operator told to make the pool bigger and nothing else has nowhere to
    # go; the console's words are the ones ``console.POOL_SHORT_TO_OFFER`` and
    # ``console.POOL_SHORT_TO_SERVE`` already send them to, so the same instruction reads
    # the same whichever of the three refusals about a short pool they met.
    apply.MAKE_THE_POOL_BIGGER: (
        "Make the pool bigger first: Keys & configs, replace params."
    ),
    # The sixth. A retired node cannot be brought back — the state machine says so and
    # this refusal does not offer to widen it — so the only honest direction is a NEW
    # record for that host, and the console can name the control that makes one. The
    # service's own clause cannot: an API caller has no screen and no button.
    apply.REGISTER_IT_AGAIN: (
        f'If that host is genuinely back, register it again with "add node" on '
        f"{apply.WHERE_TO_RETRY} and apply that one."
    ),
    # The seventh — M23, round 4. The refusal a FAN-OUT gives on a node that is not
    # serving, which is the one direction here that names the button the operator did not
    # press: they pressed revoke or rotate, and what completes it is apply, on a screen
    # they are not looking at. An API caller has neither.
    apply.APPLY_IT_YOURSELF: (
        f'Apply that node itself from {apply.WHERE_TO_RETRY} with "apply" once its host '
        "is ready — that is what puts it back into service, and what replaces the file "
        "on it."
    ),
}


def for_the_page(sentence: str, *, keeping: str | None = None) -> str:
    """One sentence in the words the panel uses, leaving operator text alone.

    ``keeping`` is an unquoted value the panel itself interpolated — a nickname in a
    toast. Quoted values need no naming: they are recognised by their quotes.

    The directions are replaced before anything else runs, on the whole sentence: they are
    this codebase's own clauses, containing nothing an operator typed, so there is nothing
    in them for the quote protection below to be protecting.
    """
    for written_for_any_caller, on_the_console in _THE_CONSOLES_DIRECTIONS.items():
        sentence = sentence.replace(written_for_any_caller, on_the_console)
    protected = re.compile(
        f"{_QUOTED_DATA}|{re.escape(keeping)}" if keeping else _QUOTED_DATA
    )
    out: list[str] = []
    read = 0
    for match in protected.finditer(sentence):
        out.append(_translated(sentence[read:match.start()]))
        out.append(match.group(0))
        read = match.end()
    out.append(_translated(sentence[read:]))
    return "".join(out)


def _translated(text: str) -> str:
    return _THE_CODES_WORD.sub(_as_the_panel_says, text)


def _as_the_panel_says(match: re.Match[str]) -> str:
    word = "user" + (match.group(2) or "")
    return word.capitalize() if match.group(1)[0].isupper() else word


# --- what a recorded change says on the audit screen (M10.4) -----------------

# One sentence per action in ``AuditAction``, composed HERE because the database holds a
# machine key and nothing else: decision 8 (docs/decisions.md, 2026-09-11) stores an
# enum value and two labels read off inventory rows, so the readable sentence has to be
# rendered rather than written down — which is also what keeps a row from ever being a
# place somebody types prose into.
#
# The vocabulary is the console's existing one, deliberately: these are the words the
# toast used at the moment the change was made (services/console.py's summaries, and
# panel/routes.py's own toasts), so the trail reads like the panel the operator was
# looking at rather than like a second dialect of it.
#
# ``{first}`` and ``{second}`` are the two label columns. The order in the sentence is
# not always the order in the row — a transport's entry stores the NODE first and reads
# "<transport> enabled on <node>" — and a hop's labels are always entry first, which is
# what lets both hop sentences say which end is which without storing a side.
#
# Nothing in here is a country, an address, a port or a transport's name: every varying
# word arrives as a label, which is a value the operator or the registry already chose.
_EVENTS: dict[AuditAction, str] = {
    AuditAction.LINK_ADDED: "link added for user {first}",
    AuditAction.LINK_REVOKED: "link revoked for user {first}",
    AuditAction.USER_LINK_LIMIT_SET: "link limit changed for user {first}",
    AuditAction.USER_ADDED: "user {first} added",
    AuditAction.USER_REVOKED: "user {first} revoked — all links are dead",
    AuditAction.NODE_UPDATED: "node {first} updated",
    AuditAction.NODE_ADDED: "node {first} added",
    AuditAction.NODE_STATE_CHANGED: "{first} is now {second}",
    AuditAction.NODE_APPLIED: "config applied to {first}",
    AuditAction.NODE_RESOLVER_SET: "resolver set for {first}",
    AuditAction.NODE_SSH_KEY_SET: "ssh key set for {first}",
    AuditAction.NODE_RELOCATED: "{first} moved to a new host",
    AuditAction.TRANSPORT_ENABLED: "{second} enabled on {first}",
    AuditAction.TRANSPORT_OFFERED: "{second} offered again on {first}",
    AuditAction.TRANSPORT_WITHDRAWN: "{second} withdrawn on {first}",
    # Deliberately unlike the withdrawal above rather than a synonym of it: the two are
    # different changes with different blast radii, and the trail is read after the row
    # it describes is gone, so the sentence is the only thing left saying which happened.
    AuditAction.TRANSPORT_REMOVED: "{second} removed from {first}",
    AuditAction.HOP_ESTABLISHED: "hop established from {first} to {second}",
    AuditAction.HOP_RETARGETED: "draft hop from {first} redirected to {second}",
    AuditAction.HOP_DISSOLVED: "hop torn down from {first} to {second}",
    AuditAction.KEYS_ROTATED: "keys rotated for {second} on {first}",
    AuditAction.PARAMS_REPLACED: "parameters replaced for {second} on {first}",
    # M34. A destination is never a label (free text, up to 253 characters): the list it
    # went on is, and the Routing screen shows the list itself.
    AuditAction.DEVICE_BYPASS_ON: "device bypass enabled for {second} on {first}",
    AuditAction.DEVICE_BYPASS_OFF: "device bypass disabled for {second} on {first}",
    AuditAction.DIRECT_ROUTING_SET: "direct sites switched {second} on {first}",
    AuditAction.NODE_ASSIGNED_TO_USER: "{first} given to subscriber {second}",
    AuditAction.NODE_OWNER_SET: "{first} given to {second}",
    AuditAction.ROUTING_SOURCE_ADDED: "routing source {first} added",
    AuditAction.ROUTING_SOURCE_SWITCHED: "routing source {first} switched {second}",
    AuditAction.ROUTING_SOURCE_REMOVED: "routing source {first} removed",
    AuditAction.ROUTING_UPDATE_APPROVED: "held update to {first} approved",
    AuditAction.ROUTING_UPDATE_REJECTED: "held update to {first} rejected",
    AuditAction.ROUTING_LIST_CHANGED: "{first} list changed",
}

# The one recorded change that legitimately arrives with a single label: tearing down a
# hop whose other end was already gone, which is the case the second label being
# nullable exists for (services/relay.py). It cannot say which end this was — a half hop
# has no far end to compare against and the row stores no side — so it says what is
# true instead.
_HALF_HOP_DISSOLVED = "hop torn down at {first} — the other end was already missing"


@dataclasses.dataclass(frozen=True, slots=True)
class TrailLine:
    """One row of the audit screen: when, and what happened, in words.

    No actor field. There is one operator and the trail stores none, so the screen's
    actor column is rendered from ``settings.operator_username``, which every console
    screen already carries — see ``console.TrailEntry``.
    """

    at: datetime.datetime
    event: str


def the_trail(entries: Sequence[console.TrailEntry]) -> list[TrailLine]:
    """Every recorded change as the sentence the operator reads.

    Here rather than in ``services/console.py``, which is where the console's other
    prose lives, for the reason this module exists at all: these sentences are page
    copy. ``user {first} added`` is rendered from a machine key the database holds, and
    a service composing it would be a service speaking the page's dialect — the exact
    direction this module was written to stop. That the word now matches the code's own
    (M29) changes nothing here: the sentence is still the PAGE's to compose.
    """
    return [
        TrailLine(
            at=entry.at,
            event=an_event(entry.action, entry.first_label, entry.second_label),
        )
        for entry in entries
    ]


def an_event(
    action: AuditAction, first_label: str | None, second_label: str | None
) -> str:
    """One recorded change in plain words, from its machine key and its labels.

    A NEW action with no sentence here falls back to its own machine key rather
    than raising: this screen is a record of what the operator changed, and answering a
    request for it with a 500 because somebody added an action last week is the wrong
    failure. ``test_every_recorded_change_is_said_in_plain_words`` requires a sentence
    for every declared action, so the fallback is unreachable in this image — it is
    there for the version of this file that is one merge behind the enum.
    """
    if action is AuditAction.HOP_DISSOLVED and second_label is None:
        sentence = _HALF_HOP_DISSOLVED
    else:
        sentence = _EVENTS.get(action)
    if sentence is None:
        labels = " ".join(label for label in (first_label, second_label) if label)
        return f"{action.value} {labels}".strip()
    return sentence.format(first=first_label or "", second=second_label or "")
