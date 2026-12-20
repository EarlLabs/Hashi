"""Private Telegram commands for the owner and approved users.

WHAT: the owner admits/removes accounts and operates nodes; each approved account
      lists, adds and revokes its own independent links.
WHY: account ownership must survive username changes without sharing operator power.
HOW: direct private human messages only, numeric owner authority, once-bound user
     identities, and ownership-scoped link services. Replies are plain text and
     split below Telegram's message limit. Node diagnostics are owner-only;
     unknown/revoked accounts stay silent. Payloads and bearer URLs are never logged.
"""

import contextlib
import logging
import re
from collections.abc import Awaitable, Callable, Iterator, Sequence
from time import monotonic
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from control.app.errors import ConfigRefused, DomainError, NotFound
from control.app.models import Subscription, User
from control.app.services import (
    apply,
    console,
    links,
    onboarding,
    relocation,
    revocation,
    telegram_accounts,
    users,
)
from control.app.services.apply import NotUpdated
from control.app.services.telegram_api import TelegramApi, TelegramCallFailed

logger = logging.getLogger(__name__)

# Telegram's own ceiling on one message's text, in characters. A constant and not a
# setting: it is the Bot API's, not this install's.
TELEGRAM_MESSAGE_LIMIT = 4096

# What the owner reads. Each is a module constant so the test that pins a reply and the
# runbook that quotes it read the same words as the code.
#
# The usage line answers ``/start``, ``/help``, a bare ``/adduser``, any text that is not
# a command, and any command this bot does not have — one answer for "what does this
# do", rather than a second sentence per way of asking.
USAGE = (
    "/adduser @username — creates a new user and approves Telegram access. "
    "/connectuser <user-id> @username — connects Telegram to an existing user, keeping links. "
    "/users — all users, link counts and Telegram status. "
    "/removeuser @username or user-id — revokes their access and every link. "
    "/links — your links. /addlink <label> — add your link. "
    "/removelink <link-id> — revoke your link. "
    "/adduser <nickname> — one nickname per line — adds them, pushes them to each eligible "
    "serving node and replies with their links. /nodes — which serving nodes are behind "
    "what would be pushed, with the /apply for each. /apply <name> — the Nodes screen's "
    "Apply, for that one node. Everything else is on the panel."
)

PERSONAL_USAGE = (
    "/links — show your links and available slots. "
    "/addlink <label> — create a link, for example /addlink phone. "
    "/removelink <link-id> — revoke one of your links; copy the command from /links."
)
PERSONAL_COMMANDS = {"/links", "/addlink", "/removelink"}
OWNER_COMMANDS = {"/adduser", "/connectuser", "/users", "/removeuser", "/nodes", "/apply"}

# Link mutations can restart node services. Bound their frequency even if a
# permitted account repeatedly removes and adds devices below its active limit.
LINK_CHANGES_PER_MINUTE = 6
_link_changes: dict[str, dict[object, float]] = {}


def _reserve_link_change(user_id: str) -> object | None:
    now = monotonic()
    for key in list(_link_changes):
        recent = {slot: at for slot, at in _link_changes[key].items() if at > now - 60}
        if recent:
            _link_changes[key] = recent
        else:
            del _link_changes[key]
    recent = _link_changes.setdefault(user_id, {})
    if len(recent) >= LINK_CHANGES_PER_MINUTE:
        return None
    slot = object()
    recent[slot] = now
    return slot


ADDING = "adding, about a minute per node"
# ``/apply`` before the apply, naming the node as the reply after it will. "About a
# minute" is the apply's own settle window plus the dial, and it is a promise about this
# one host — the command takes one.
APPLYING = "applying {name} — about a minute"
# ``/apply`` when the apply raised something that is not a sentence of its own. It claims
# nothing about the node's state — a failure inside the push has marked it degraded, one
# before the push has not — and says where the state is read instead.
APPLY_DID_NOT_COMPLETE = (
    "applying {name} did not complete — the Nodes screen shows the state it was left in; "
    "what failed is in the control plane's log."
)
# ``/nodes`` when nothing is behind. "Serving" is the state the sentence holds for —
# ``console.nodes_missing_what_they_would_be_given`` reads no other kind of node — and a
# fleet with no serving node at all gets it too, truthfully.
NOTHING_BEHIND = "Every serving node holds the configuration it would be given."
# Under a node that is behind — in ``/nodes`` and in the add's reply alike — the command
# that applies exactly that node, its name written out so the line is sent as it is.
APPLY_IT = "apply it: /apply {name}"
# Under every refusal. True of each one: ``onboarding.add_users`` refuses before it
# commits, and the one refusal raised after a write has rolled that write back.
NOTHING_ADDED = "Nothing was added."
# After NOTHING_ADDED, and only when the person already exists — the one refusal whose
# answer is on the panel. It used to close every refusal, where under "a nickname must
# be 64 characters or fewer" it read as a non-sequitur (M37 acceptance).
SEE_THE_PANEL = "The panel shows every user and their links; /links shows your own links."

# A command is the first token when it starts with ``/``: everything up to the first
# whitespace, then the rest of the text — whatever follows on the same line and every
# line after it. Nothing is lowered, so ``/adduser`` is the command and ``/Adduser`` is
# text; the one thing cut off the token is an ``@…`` tail, and ``_parse`` says why.
_COMMAND = re.compile(r"\A\s*(/\S+)(.*)\Z", re.DOTALL)

# One handler per command, all with ``_adduser``'s signature, so a command is one entry
# here and one function. The dispatch is a mapping rather than a chain of ``if`` so that
# adding a command changes nothing about how the others are found.
Handler = Callable[..., Awaitable[None]]


async def handle_update(
    session: AsyncSession,
    api: TelegramApi,
    update: dict[str, Any],
    *,
    owner_id: int,
    base_url: str,
) -> None:
    """Dispatch private messages using owner authority or a bound personal identity."""
    message = _private_message(update, owner_id)
    if message is None:
        return
    chat_id: int = message["chat"]["id"]
    text = message.get("text")
    command, argument = _parse(text) if isinstance(text, str) else (None, "")
    owner = chat_id == owner_id
    if not owner or command in PERSONAL_COMMANDS:
        handle = message["from"].get("username")
        try:
            user, reached = await telegram_accounts.resolve(
                session, telegram_id=chat_id,
                handle=handle if isinstance(handle, str) else None, owner=owner,
            )
        except DomainError:
            await session.rollback()
            if owner:
                await api.send_message(
                    chat_id, "Could not set up your account; check the Users panel."
                )
            return
        if user is None:
            return
        if command in OWNER_COMMANDS:
            await api.send_message(chat_id, "That command is owner-only. " + PERSONAL_USAGE)
            return
        await _personal(session, api, chat_id, user, command, argument, base_url=base_url)
        if reached is not None:
            await api.send_message(chat_id, _personal_reach(reached))
        return
    if command in {"/users", "/removeuser", "/connectuser"}:
        await _accounts(session, api, chat_id, command, argument)
        return
    if command == "/adduser" and argument.strip().startswith("@"):
        await _admit(session, api, chat_id, argument, base_url=base_url)
        return
    handler = _COMMANDS.get(command) if command is not None else None
    if handler is None:
        await api.send_message(chat_id, USAGE)
        return
    await handler(session, api, chat_id, argument, base_url=base_url)


def _private_message(update: dict[str, Any], owner_id: int) -> dict[str, Any] | None:
    """Only a direct human message in that sender's own private chat is actionable."""
    if type(owner_id) is not int or owner_id <= 0:
        return None
    message = update.get("message")
    if not isinstance(message, dict):
        return None
    # Forwarded, under either of the Bot API's two shapes for it: the words are another
    # account's, whoever pressed forward.
    if any(key in message for key in (
        "forward_origin", "forward_date", "sender_chat", "via_bot", "business_connection_id"
    )):
        return None
    sender, chat = message.get("from"), message.get("chat")
    if not isinstance(sender, dict) or not isinstance(chat, dict):
        return None
    sender_id = _id_of(sender)
    if sender_id is None or not 0 < sender_id < 2**63 or _id_of(chat) != sender_id:
        return None
    if sender.get("is_bot") is not False:
        return None
    if chat.get("type") != "private":
        return None
    return message


async def _admit(session, api, chat_id, argument, *, base_url):
    try:
        # A single username per admission makes the binding unambiguous.
        telegram_accounts.username(argument.strip())
    except DomainError as exc:
        await api.send_message(chat_id, exc.message)
        return
    await api.send_message(chat_id, ADDING)
    try:
        user, reached = await telegram_accounts.admit(session, argument.strip())
    except DomainError as exc:
        await session.rollback()
        await api.send_message(chat_id, exc.message)
        return
    blocks = [
        f"Approved {user.nickname}. They can message this bot with /start.\n"
        "Their current Telegram account will bind on their first private message.\n\n"
        + await _links_block(session, base_url, user),
        _personal_reach(reached),
        *(_not_updated_block(name, kind) for name, kind in reached.not_updated()),
    ]
    for text in _messages(blocks):
        await api.send_message(chat_id, text)


async def _accounts(session, api, chat_id, command, argument):
    try:
        if command == "/connectuser":
            parts = argument.split()
            if len(parts) != 2 or not parts[1].startswith("@"):
                await api.send_message(
                    chat_id, "Use /connectuser <user-id> @username; copy the User ID from /users."
                )
                return
            user = await telegram_accounts.connect(session, parts[0], parts[1])
            handle = telegram_accounts.username(parts[1])
            await api.send_message(
                chat_id, f"Connected @{handle} to {user.nickname}. Existing links kept.\n"
                "They can message this bot with /links."
            )
            return
        if command == "/removeuser":
            user = await telegram_accounts.target(session, argument.strip(), owner_id=chat_id)
            outcome = await revocation.revoke_user(session, user_id=user.id)
            for text in _messages([outcome.summary()]):
                await api.send_message(chat_id, text)
            return
        rows = await telegram_accounts.inventory(session)
        blocks = [f"Users ({len(rows)}):"]
        for user, account, active_links in rows:
            is_owner = account is not None and account.telegram_id == chat_id
            telegram = "not connected"
            if account is not None:
                state = "revoked" if not user.is_active else (
                    "ready" if account.telegram_id is not None else "awaiting first message"
                )
                identity = "owner" if is_owner else (
                    f"@{account.username}" if account.username else "account"
                )
                telegram = f"{identity} — {state}"
            state = "active" if user.is_active else "revoked"
            action = f"\n/removeuser {user.id}" if user.is_active and not is_owner else ""
            if user.is_active and account is None:
                action = f"\n/connectuser {user.id} @username" + action
            blocks.append(
                f"{user.nickname} — {state}\nLinks: {active_links} / {user.effective_link_limit}\n"
                f"Telegram: {telegram}\nUser ID: {user.id}{action}"
            )
        if not rows:
            blocks.append("No users yet. Use /adduser @username.")
        for text in _messages(blocks):
            await api.send_message(chat_id, text)
    except DomainError as exc:
        await session.rollback()
        await api.send_message(chat_id, exc.message)


def _personal_reach(outcome: onboarding.ReachOutcome) -> str:
    if not outcome.complete:
        return "Link saved, but setup is not complete everywhere. Ask the owner to finish setup."
    if not outcome.nodes_updated:
        return "Link saved. This link has no configuration yet; ask the owner to finish setup."
    return "Link ready."


async def _personal_link_block(session, base_url, user, link):
    handed = await console.links_for(session, base_url, user, link.id)
    if handed is None:
        return "This link has been revoked."
    return "\n".join([
        link.label, *(f"{item.heading}: {item.url}" for item in handed.links),
        f"/removelink {link.id}",
    ])


async def _link_status(session: AsyncSession, user_id: str) -> str:
    active = select(func.count()).select_from(Subscription).where(
        Subscription.user_id == user_id, Subscription.revoked_at.is_(None)
    ).scalar_subquery()
    count, limit = (await session.execute(
        select(active, func.coalesce(User.link_limit, User.stored_limit)).where(User.id == user_id)
    )).one()
    return f"Your links: {count} / {limit}"


async def _personal(session, api, chat_id, user, command, argument, *, base_url):
    user_id = user.id

    async def reply_with_status(message: str) -> None:
        await api.send_message(chat_id, f"{message}\n{await _link_status(session, user_id)}")

    try:
        if command == "/addlink":
            # Validate expected user-facing errors before provisioning, so resource
            # failures can stay generic without exposing node names or pool details.
            label = argument.strip()
            if not label or len(label) > 64:
                await reply_with_status("Use /addlink <label>, from 1 to 64 characters.")
                return
            slot = _reserve_link_change(user.id)
            if slot is None:
                await reply_with_status("Too many link changes. Try again in a minute.")
                return
            await api.send_message(chat_id, "Adding your link…")
            link, reached = await links.create_link(session, user.id, label=label)
            blocks = [
                await _personal_link_block(session, base_url, user, link), _personal_reach(reached)
            ]
        elif command == "/removelink":
            # Object authorization happens in get_link/revoke_link using the bound
            # User ID, so a guessed link ID never changes whose link is touched.
            await links.get_link(session, user.id, argument.strip())
            if _reserve_link_change(user.id) is None:
                await reply_with_status("Too many link changes. Try again in a minute.")
                return
            await api.send_message(chat_id, "Revoking your link…")
            outcome = await links.revoke_link(session, user.id, argument.strip())
            blocks = ["Link revoked." if outcome.confirmed else (
                "Link URL revoked. Withdrawal from every node is not confirmed; "
                "ask the owner to finish it."
            )]
        elif command == "/links":
            active = [link for link in await links.list_links(session, user.id) if link.is_active]
            blocks = [await _link_status(session, user_id)]
            blocks.extend([
                await _personal_link_block(session, base_url, user, link) for link in active
            ])
            blocks.append(PERSONAL_USAGE)
        else:
            blocks = [PERSONAL_USAGE]
        if command != "/links":
            blocks.append(await _link_status(session, user_id))
        for text in _messages(blocks):
            await api.send_message(chat_id, text)
    except links.LinkLimitReached as exc:
        _link_changes.get(user.id, {}).pop(slot, None)
        await session.rollback()
        await api.send_message(
            chat_id, f"You have reached your limit of {exc.limit} active links.\n"
            f"Your links: {exc.active} / {exc.limit}",
        )
    except NotFound:
        await session.rollback()
        await reply_with_status("No such link in your account. Use /links.")
    except DomainError:
        await session.rollback()
        await reply_with_status("Could not complete that change. Check /links or ask the owner.")


def _id_of(record: dict[str, Any]) -> int | None:
    """The ``id`` field as the integer Telegram sends, or ``None`` for anything else."""
    value = record.get("id")
    return value if type(value) is int else None


def _parse(text: str) -> tuple[str | None, str]:
    """The command the text starts with and what follows it; ``None`` when it is not one.

    ``/command@botname`` is Telegram's own form for a command aimed at one bot — what a
    client sends in a group, and some send for a pick from the bot's menu — so the ``@``
    and everything after it on the token are dropped before dispatch: ``/adduser@x hank``
    adds ``hank``, and ``/adduser@x`` alone is a bare ``/adduser``. The tail is NOT
    compared to the bot's username: this module is never told it, and the only chat a
    message reaches here from is a private one, where there is no second bot
    the tail could be telling apart. Before this, the token ended at the first
    non-word character and ``@hashi_e2e_bot`` went on to be the nickname.
    """
    match = _COMMAND.match(text)
    if match is None:
        return None, text
    token, rest = match.group(1), match.group(2)
    return token.partition("@")[0], rest


async def _adduser(
    session: AsyncSession, api: TelegramApi, chat_id: int, argument: str, *, base_url: str
) -> None:
    """Add the people named, one per line, and hand their links over."""
    # The panel's own split of its box (``panel/routes.py``): a line is a nickname, blank
    # lines are nothing, and what the service then refuses it refuses for both doors.
    wanted = [line.strip() for line in argument.splitlines() if line.strip()]
    if not wanted:
        await api.send_message(chat_id, USAGE)
        return
    # Sent BEFORE the add, and not inside a ``try``: see the module header for why a
    # failure here means no add.
    await api.send_message(chat_id, ADDING)
    try:
        outcome = await onboarding.add_users(session, nicknames=wanted)
    except DomainError as exc:
        await api.send_message(chat_id, _refusal(exc))
        return

    blocks = [await _links_block(session, base_url, user) for user in outcome.users]
    # The outcome's own account when a node does not know them yet — and when no node was
    # told at all, which is the add whose link resolves to nothing until a node serves.
    # Not on the ordinary add: the links arriving after "adding" is the confirmation.
    if not outcome.complete:
        # Its numbers first, then one block per node not updated: the panel's sentence
        # for it, and the command that applies it. Rather than ``outcome.summary()`` as
        # one block: in a chat each node gets its own, so the offer sits under the node it
        # is for — and a node that took them is not offered, because there is nothing to
        # apply to it.
        blocks.append(outcome.headline())
        blocks.extend(_not_updated_block(name, kind) for name, kind in outcome.not_updated())
    elif not outcome.nodes_updated:
        blocks.append(outcome.summary())
    try:
        for text in _messages(blocks):
            await api.send_message(chat_id, text)
    except TelegramCallFailed as exc:
        logger.warning(
            "telegram: %d user(s) were added, but the reply with their links could not be "
            "sent (%s); their links, and which nodes took them, are on the panel",
            len(outcome.users),
            exc,
        )


def _not_updated_block(name: str, kind: NotUpdated) -> str:
    """One node the add could not update: why, in the panel's sentence, then how to apply it.

    Composed from the node's name and the failure's KIND only — ``onboarding``'s rule
    for the same sentence — never from the failure's own text, which can quote an
    upstream checker's output and with it a private key.
    """
    return f"{onboarding.why_not_reached(kind, name=name)}\n{APPLY_IT.format(name=name)}"


def _behind_block(node: console.BehindNode) -> str:
    """One node that is behind: the console's sentence for it alone, then how to apply it.

    Once per node rather than once for all of them, which is ``console.not_pushed``'s
    shape: the offer under a line has to be about the node that line
    names, and a lead naming them all, then a name with an offer under each, said the
    common one-node reply's name three times. The singular is filled in by hand because
    the line is being said of exactly one node.
    """
    sentence = console.NOT_PUSHED.format(nodes=node.name, is_="is", it="it")
    return f"{sentence}\n{APPLY_IT.format(name=node.name)}"


async def _nodes(
    session: AsyncSession, api: TelegramApi, chat_id: int, argument: str, *, base_url: str
) -> None:
    """Name the serving nodes whose host does not hold what would be pushed, each with the
    command that applies it; one sentence when there is none.

    What follows ``/nodes`` on the line is ignored: the command takes nothing, and a
    stray word after it is not a reason to withhold the answer.
    """
    behind = await console.nodes_missing_what_they_would_be_given(session)
    if not behind:
        await api.send_message(chat_id, NOTHING_BEHIND)
        return
    for text in _messages([_behind_block(node) for node in behind]):
        await api.send_message(chat_id, text)


async def _apply(
    session: AsyncSession, api: TelegramApi, chat_id: int, argument: str, *, base_url: str
) -> None:
    """Apply the one node named — the Nodes screen's Apply — and say what that did.

    The whole of what follows ``/apply`` is the name (a name may hold spaces); only the
    whitespace around it is the separator. Nothing is lowered and nothing is matched
    loosely: ``relocation.node_by_name`` finds the node called exactly that, which is
    the lookup the shell's ``relocate-node`` resolves a name with, and its refusal is the
    sentence sent back. ``name`` is read off the row before the apply and never off the
    object after it, for the reason the panel's button gives: a refusal out of the
    fan-out an apply runs rolls the session back, and ``node.name`` on an expired object
    is lazy IO on an async session.
    """
    name = argument.strip()
    if not name:
        await api.send_message(chat_id, USAGE)
        return
    try:
        node = await relocation.node_by_name(session, name)
    except NotFound as exc:
        await api.send_message(chat_id, exc.message)
        return
    node_id, node_name = node.id, node.name
    # Sent BEFORE the apply, and not inside a ``try``, for ``ADDING``'s reason: an
    # acknowledgement that could not reach its author means no apply, and the failure
    # propagates for the caller to log.
    await api.send_message(chat_id, APPLYING.format(name=node_name))
    try:
        applied = await apply.apply_node(session, node_id=node_id)
    except ConfigRefused as exc:
        # The one message that may carry a checker's words, and with them a key — the
        # module header says why it is the exception. Said from the kind and the name, as
        # the add's reply says it; the kind is asked of ``apply`` rather than fixed here,
        # so a render refused for a missing resolver gets the sentence naming the resolver.
        await api.send_message(
            chat_id, onboarding.why_not_reached(apply.why_not_updated(exc), name=node_name)
        )
        return
    except DomainError as exc:
        # A refusal (nothing to apply, a state the machine will not let serve) or a
        # failure (not reached, not serving what it was given): the sentence the API
        # envelope carries, which is the one the panel's banner shows, and the node's row
        # already records whatever the apply did to its state.
        await api.send_message(chat_id, exc.message)
        return
    except Exception:
        # One fixed sentence, then the failure itself, untouched, for the caller to log —
        # the module header says why this differs from the add. Best effort: a Telegram
        # that cannot be reached here must not replace the apply's own failure as the
        # thing that propagates.
        with contextlib.suppress(TelegramCallFailed):
            await api.send_message(chat_id, APPLY_DID_NOT_COMPLETE.format(name=node_name))
        raise
    # The panel's own two answers, chosen the way its button chooses: an apply that
    # could not take the serving reading for a config is not said the way a measured one
    # is — "applied" alone reads as "applied and checked".
    if applied.unmeasured:
        text = console.applied_unmeasured(
            node_name, sorted(applied.configs), applied.unmeasured
        )
    else:
        text = console.applied_toast(node_name, sorted(applied.configs), applied.restarted)
    # Not guarded the way the links reply is: the apply's own log line already says what
    # happened to the node, and the Nodes screen shows it, so a reply that could not be
    # sent is the caller's one line and nothing a reader of the log cannot reconstruct.
    await api.send_message(chat_id, text)


def _refusal(exc: DomainError) -> str:
    """The service's own sentence, then that nothing was added — and, when the person
    already exists, where they are.

    Told apart by the exception's TYPE, not its sentence: ``users.NicknameTaken`` is the
    service's own word for "this person exists", which is what the panel shows; every
    other refusal is the list itself being wrong, and the panel has nothing to show for
    that. Matching the sentence was rejected — it would hold until the service reworded
    it, and nothing here would go red. So was keying on ``Conflict``: a name twice on one
    list is a conflict too, and the pointer under it was the same non-sequitur.
    """
    if isinstance(exc, users.NicknameTaken):
        return f"{exc.message}\n\n{NOTHING_ADDED} {SEE_THE_PANEL}"
    return f"{exc.message}\n\n{NOTHING_ADDED}"


async def _links_block(session: AsyncSession, base_url: str, user: User) -> str:
    """One person's links as plain text: their nickname, then one labelled link per line.

    The same set the panel's dialog hands over after an add, and only the links: the
    dialog's sentences about what each one carries and who may hold it are read once on
    a screen, and would be read once per person in a chat. ``links_for`` answers ``None``
    for a person with no live subscription, which an add never produces; said rather than
    assumed, because this is the one place the bot would otherwise print nothing.
    """
    handed = await console.links_for(session, base_url, user)
    if handed is None:
        return f"{user.nickname}: no live subscription — see the panel"
    return "\n".join([user.nickname, *(f"{link.heading}: {link.url}" for link in handed.links)])


def _messages(blocks: Sequence[str], *, limit: int = TELEGRAM_MESSAGE_LIMIT) -> list[str]:
    """Pack blocks into messages no longer than ``limit``, in order, blank lines between.

    A block that fits is never split; see ``_pieces`` for the two that do not.
    """
    messages: list[str] = []
    current = ""
    for text, glue in _pieces(blocks, limit):
        if current and len(current) + len(glue) + len(text) <= limit:
            current += glue + text
        else:
            if current:
                messages.append(current)
            current = text
    if current:
        messages.append(current)
    return messages


def _pieces(blocks: Sequence[str], limit: int) -> Iterator[tuple[str, str]]:
    """Each block with what joins it to the text before it, cut only where it must be.

    A block that fits a message is one piece, joined by a blank line. One that does not
    is its lines, joined by a newline, so each stays whole; a line that does not fit on
    its own is slices of the limit, joined by nothing, so no character is lost.
    """
    for block in blocks:
        if len(block) <= limit:
            yield block, "\n\n"
            continue
        glue = "\n\n"
        for line in block.splitlines():
            for start in range(0, max(len(line), 1), limit):
                yield line[start : start + limit], glue
                glue = ""
            glue = "\n"


_COMMANDS: dict[str, Handler] = {
    "/adduser": _adduser,
    "/nodes": _nodes,
    "/apply": _apply,
}
