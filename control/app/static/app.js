// The console's behaviours, in plain JavaScript against HTMX.
//
// WHAT: the toast timer, dialog dismissal, the copy button, showing the field group
//       a select chose, and the failure a request raises when it does not come back —
//       stated under the header, scrolled into view there, and inside the dialog as
//       well when one is open in front of it.
// WHY:  design/README.md asks for a toast that auto-dismisses and shows one at a
//       time, dialogs that close on the backdrop, and a copy button that works. None
//       of those is expressible in HTML alone, and the stack rule (CLAUDE.md) is
//       Jinja2 + HTMX with no framework and no bundler — so this is the whole of the
//       panel's client-side code, and it is deliberately small enough to read.
// HOW:  delegated listeners on `document`, so nothing has to be re-bound after HTMX
//       swaps a fragment in. Every element it touches is addressed by a class this
//       repository's own templates set.
//
// Nothing here logs, reports, measures or fetches. The one value it handles that
// matters is the subscription URL in the link dialog: it is read from the DOM and
// written to the clipboard, and it never becomes a URL, an attribute or a message.

(() => {
  "use strict";

  // design/README.md: 2200ms, one at a time — "a new toast clears the pending timer".
  // The navigation is replaced out of band. Keep the selected tab in
  // view without scrolling a restored page away from its history position.
  function syncScreen() {
    const current = document.querySelector("#console-nav [aria-current]");
    if (!current) return;
    const nav = current.parentElement;
    if (nav.scrollWidth > nav.clientWidth) {
      nav.scrollLeft = current.offsetLeft - (nav.clientWidth - current.offsetWidth) / 2;
    }
    const density = document.querySelector("[data-density-label]");
    if (density) density.textContent = slot("app").dataset.density === "compact"
      ? "Compact" : "Comfortable";
  }
  document.addEventListener("htmx:afterSettle", (event) => {
    if (event.detail.target?.id === "main") {
      const title = document.querySelector(".console-header h2");
      if (title) document.title = "hashi — " + title.textContent;
      syncScreen();
    }
  });
  document.addEventListener("htmx:historyRestore", syncScreen);
  window.addEventListener("resize", syncScreen);
  document.addEventListener("DOMContentLoaded", syncScreen);

  document.addEventListener("click", (event) => {
    const opener = event.target.closest("[data-open]");
    if (opener) {
      const dialog = document.getElementById(opener.dataset.open);
      dialog.querySelector("#default-limit")?.form.reset();
      dialog.showModal();
      dialog.querySelector("#default-limit")?.focus();
    }
    const modal = event.target.closest("dialog.choices");
    if (modal && event.target.closest("[data-dismiss]")) modal.close();
    if (modal === event.target) {
      const rect = modal.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right ||
          event.clientY < rect.top || event.clientY > rect.bottom) modal.close();
    }
    if (event.target.closest("[data-switch-density]")) {
      const app = slot("app");
      app.dataset.density = app.dataset.density === "compact" ? "comfortable" : "compact";
      syncScreen();
      flash("density updated");
    }
  });
  document.addEventListener("htmx:beforeRequest", (event) => {
    // The limit form displays validation errors in place. Other choices launch a dialog.
    const modal = event.detail.elt.closest("dialog.choices");
    if (modal && modal.id !== "default-limit-dialog") modal.close();
  });

  const TOAST_MS = 2200;
  let toastTimer = null;

  const slot = (name) => document.querySelector("." + name);

  function armToast() {
    const host = slot("toast-slot");
    if (!host) return;
    clearTimeout(toastTimer);
    if (!host.firstElementChild) return;
    toastTimer = setTimeout(() => { host.innerHTML = ""; }, TOAST_MS);
  }

  function closeDialog() {
    const host = slot("dialog-slot");
    if (host) host.innerHTML = "";
  }

  // A failure element: the accent-weighted frame and the word that says what it is.
  // The same shape is used under the header and inside a dialog, so a failure looks
  // the same wherever the operator meets it — see .banner-failure in app.css, and
  // note that the ordinary notice (`.banner` alone) is deliberately quieter. The two
  // were identical, which is how a failure came to read as an informational message.
  function failure(text) {
    const box = document.createElement("div");
    box.className = "banner banner-failure";
    box.setAttribute("role", "alert");
    const label = document.createElement("span");
    label.className = "banner-label";
    label.textContent = "failed";
    const words = document.createElement("span");
    // textContent, never innerHTML: this string can carry a server's own words.
    words.textContent = text;
    box.append(label, words);
    return box;
  }

  function showFailure(text, origin) {
    origin?.closest?.("#default-limit-dialog")?.close();
    // The banner slot lives under the header, which is BEHIND an open dialog. A 5xx
    // during add-user therefore explained itself where the operator was not looking.
    // So a failure raised from inside a dialog is stated inside that dialog too —
    // both, not either: the banner is what remains once the dialog is closed.
    const dialog = origin && origin.closest ? origin.closest(".dialog") : null;
    if (dialog) {
      clearDialogFailure();
      const inside = failure(text);
      inside.dataset.dialogFailure = "true";
      const actions = origin.closest("#node-review")?.querySelector(".dialog-actions") ||
        origin.closest("form")?.querySelector(".dialog-actions:not([hidden] *)") ||
        dialog.querySelector(".dialog-actions:not([hidden] *)");
      if (actions) actions.before(inside);
      else dialog.append(inside);
      inside.scrollIntoView({block: "nearest"});
    }
    const host = slot("banner-slot");
    if (host) host.replaceChildren(failure(text));
  }

  function clearDialogFailure() {
    const host = slot("dialog-slot");
    if (!host) return;
    for (const stale of host.querySelectorAll("[data-dialog-failure]")) stale.remove();
  }

  function clearBanner() {
    const host = slot("banner-slot");
    if (host) host.replaceChildren();
    clearDialogFailure();
  }

  // --- copy ------------------------------------------------------------------

  async function copyFrom(button) {
    const source = document.getElementById(button.dataset.copyFrom);
    if (!source) return;
    const text = source.textContent.trim();
    let copied = false;
    try {
      // Only available in a secure context. The console is reached over plain HTTP
      // at an address behind the management tunnel, where it is not — hence the
      // fallback below rather than a promise nobody catches.
      await navigator.clipboard.writeText(text);
      copied = true;
    } catch {
      copied = selectAndCopy(source);
    }
    button.dispatchEvent(new CustomEvent("hashi:copied", {
      bubbles: true,
      detail: { copied },
    }));
  }

  function selectAndCopy(node) {
    const range = document.createRange();
    range.selectNodeContents(node);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    try {
      return document.execCommand("copy");
    } catch {
      return false;
    }
  }

  function flash(message) {
    const host = slot("toast-slot");
    if (!host) return;
    const toast = document.createElement("div");
    toast.className = "toast blueprint";
    toast.setAttribute("role", "status");
    toast.textContent = message;
    for (const corner of ["tl", "tr", "bl", "br"]) {
      const mark = document.createElement("i");
      mark.className = "corner " + corner;
      toast.append(mark);
    }
    host.replaceChildren(toast);
    armToast();
  }

  // --- wiring ----------------------------------------------------------------

  document.addEventListener("click", (event) => {
    const backdrop = event.target.closest(".dialog-backdrop");
    // A click that landed on the backdrop itself, not inside the dialog — which is
    // the design's "click-outside closes; content click stops propagation".
    if (backdrop && !event.target.closest(".dialog")) {
      closeDialog();
      return;
    }
    if (event.target.closest("[data-close-dialog]")) {
      event.preventDefault();
      closeDialog();
      return;
    }
    const copyButton = event.target.closest("[data-copy-from]");
    if (copyButton) {
      event.preventDefault();
      copyFrom(copyButton);
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeDialog();
  });

  document.addEventListener("hashi:copied", (event) => {
    flash(event.detail.copied
      ? "link copied"
      : "this browser would not copy — the link is selected, press copy yourself");
  });

  // The confirmation lives in the same form so the SSH key never has
  // to make a round trip in the response or go into browser storage.
  document.body.addEventListener("htmx:afterSwap", (event) => {
    const review = event.detail.target;
    if (event.detail.xhr?.status === 422) {
      document.querySelector('#default-limit-dialog[open] [aria-invalid="true"]')?.focus();
    }
    if (review.id !== "node-review") return;
    const dialog = review.closest(".dialog");
    dialog.setAttribute("aria-labelledby", "review-title");
    dialog.querySelector(".node-inputs").hidden = true;
    review.querySelector("#review-title").focus();
  });
  document.body.addEventListener("click", (event) => {
    if (!event.target.closest("[data-revise-node]")) return;
    const dialog = event.target.closest(".dialog");
    dialog.querySelector("#node-review").replaceChildren();
    dialog.setAttribute("aria-labelledby", "add-node-title");
    dialog.querySelector(".node-inputs").hidden = false;
    dialog.querySelector("#node-name").focus();
  });

  // A screen change closes any open dialog (design/README.md: "Modals close on
  // route change") and clears a stale failure banner.
  document.body.addEventListener("htmx:beforeRequest", (event) => {
    if (event.detail.elt.closest(".sidenav-list")) {
      closeDialog();
      clearBanner();
      return;
    }
    // A retry from inside a dialog drops the last failure it printed there, so the
    // operator never reads a stale explanation of a request that is still in flight.
    if (event.detail.elt.closest(".dialog")) clearDialogFailure();
  });

  // Observed rather than driven off an htmx event, deliberately. Both slots are
  // filled by OUT-OF-BAND swaps as well as by ordinary ones, and which event htmx
  // fires for an oob swap is a detail of its version — a MutationObserver is true
  // for every route into these two elements, including one written by this file.
  function watch(className, onFilled) {
    const host = slot(className);
    if (!host) return;
    new MutationObserver(() => onFilled(host)).observe(host, { childList: true });
  }

  watch("toast-slot", armToast);
  // A BANNER THE OPERATOR CANNOT SEE IS NOT AN ANSWER — M18.1's review. The slot sits
  // under the console header, inside a #main that does not scroll with the page, so an
  // apply pressed from a row below the fold answered above the operator's scroll
  // position: no toast, no dialog, and a table that re-fetched to an identical render.
  // They press again. It is the same shape M17's acceptance found inside the transports
  // dialog, where the fix was to put the message where the eye already was; here the
  // message cannot move, so the view does.
  //
  // `block: "nearest"` scrolls the least that makes it visible and does nothing at all
  // when it already is — so a banner answered from the top of the screen does not jump.
  // Not while a dialog is open: the banner is behind it, showFailure already states the
  // failure inside it, and scrolling what is behind a modal moves nothing the operator
  // is looking at.
  watch("banner-slot", (host) => {
    const shown = host.firstElementChild;
    if (!shown) return;
    const dialog = slot("dialog-slot");
    if (dialog && dialog.firstElementChild) return;
    shown.scrollIntoView({ block: "nearest" });
  });
  let returnFocus;
  document.addEventListener("htmx:beforeRequest", (event) => {
    if (event.detail.target?.id === "dialog-slot" && !event.detail.elt.closest(".dialog")) {
      returnFocus = event.detail.elt;
    }
  });
  watch("dialog-slot", (host) => {
    const dialog = host.querySelector(".dialog");
    const app = document.querySelector(".app");
    if (app) app.inert = !!dialog?.matches(".dialog-sheet");
    if (!dialog && returnFocus) {
      if (returnFocus.isConnected) returnFocus.focus();
      returnFocus = null;
    }
    if (!dialog) return;
    // A REFUSED CONTROL FIRST, and only then the first one. A dialog taller than the
    // window comes back from a 422 scrolled to the top, because the swap replaced the
    // scroll container itself — so on the enable form, whose refusal lands under the
    // LAST box, the operator saw a dialog that had not visibly moved, pressed again and
    // got the same nothing. Focusing the control that was refused scrolls it into view
    // and, for a screen reader, announces the sentence its aria-describedby points at.
    //
    // Not specific to that form: every dialog in this console marks a refused control
    // with aria-invalid, so the hop dialog's twenty-four boxes and the replace-params
    // dialog get it too. The selector names the three element types on purpose — an
    // attribute selector alone would match a div that carried it and could not be
    // focused, and a comma list returns the first match in DOCUMENT order rather than
    // the first selector's, which is why this is two queries and not one.
    const refused = dialog.querySelector(
      'input[aria-invalid="true"], select[aria-invalid="true"], ' +
      'textarea[aria-invalid="true"]'
    );
    const error = refused || dialog.querySelector("[data-access-error]");
    if (error) {
      const details = error.closest("details");
      if (details) details.open = true;
      error.focus();
      (error.closest(".field, .tuning-field") || error).scrollIntoView({block: "center"});
      return;
    }
    // A close button precedes the fields. Start in the first editable box,
    // leaving closed disclosures and unavailable choices out of the search.
    const first = dialog.querySelector("[data-initial-focus]") ||
      dialog.querySelector(":is(input:not([type=hidden], [readonly]), textarea, select)" +
        ":not(:disabled, [hidden] *, details:not([open]) *)") ||
      dialog.querySelector(".dialog-actions button:enabled") || dialog.querySelector(".access-close");
    first?.focus();
  });

  // Native validation can reject a value after its disclosure was closed.
  document.addEventListener("invalid", (event) => {
    const details = event.target.closest(".dlg-content details");
    if (details) details.open = true;
  }, true);

  // A form that renders one group of fields per choice, and shows the chosen one.
  // Generic on purpose: the select says which group it drives with
  // `data-transport-select`, each group names the value it belongs to with
  // `data-transport-group`, and nothing here knows what the values are. Presentation
  // ONLY — the server filters the submitted fields to the chosen transport's own
  // list, so a browser with this script dead still establishes the right hop.
  document.body.addEventListener("change", (event) => {
    const input = event.target;
    if (input.matches(".access-dialog [name=allPublic], .access-dialog [name=scope]")) {
      const all = input.name === "allPublic";
      const choices = input.form.querySelector(all ? "#individualPublic" : "[data-node-picks]");
      choices.hidden = choices.disabled = all ? input.checked : input.value !== "pick";
    }
    if (input.matches("#node-visibility")) {
      const field = input.form.querySelector("[data-node-recipient]");
      field.hidden = field.querySelector("select").disabled = input.value !== "private";
    }
    if (event.target.matches("#node-owner")) {
      event.target.form.querySelector('[type="submit"]').disabled = !event.target.value;
    }
    if (input.matches("#enable-node, [data-transport-select]")) {
      const effect = input.form?.querySelector("#enable-effect");
      if (effect) {
        const {node_id, transport_name} = input.form.elements;
        const scope = node_id.selectedOptions[0]?.dataset.audience;
        const delivery = transport_name.selectedOptions[0]?.dataset.delivery;
        effect.textContent = scope && delivery ? scope + " " + delivery : "";
      }
    }
    const select = event.target.closest("[data-transport-select]");
    if (!select) return;
    const form = select.closest("form");
    if (!form) return;
    for (const group of form.querySelectorAll("[data-transport-group]")) {
      group.hidden = group.dataset.transportGroup !== select.value;
      if (group.matches("fieldset")) group.disabled = group.hidden;
    }
  });

  // A refused form. htmx does not swap a non-2xx response by default, which would
  // leave a field-level validation message unrendered — so exactly one status is
  // allowed through, and it is marked "not an error" so the failure banner below
  // does not also fire on a mistyped nickname. Widening this list would turn every
  // server error into a swap, which is the reason it is a list of one.
  document.body.addEventListener("htmx:beforeSwap", (event) => {
    if (event.detail.xhr.status === 422) {
      event.detail.shouldSwap = true;
      event.detail.isError = false;
    } else if (event.detail.shouldSwap) {
      event.detail.target.closest("#default-limit-dialog")?.close();
    }
  });

  // A request that never came back, or came back as a server error. HTMX swaps
  // nothing in either case, so without this the operator presses a button and the
  // panel simply does not move.
  // `event.detail.elt` is the element whose request failed — the form inside the
  // add-user dialog, say — which is how showFailure knows whether a dialog is in
  // front of the banner.
  // A lost confirmation may have committed. Discard its ticket before retrying.
  function unknownHop(event) {
    const form = event.detail.elt.closest("[data-hop-review]");
    if (!form) return false;
    form.querySelector("[name=confirmation]")?.remove();
    form.querySelectorAll("button:not([data-close-dialog])").forEach(button => button.remove());
    const reload = document.createElement("a");
    reload.href = window.location.href.split("#")[0];
    reload.textContent = "reload configuration";
    form.querySelector(".dialog-actions").append(reload);
    showFailure("Hop outcome unknown. Reload and review the current configuration again.", form);
    return true;
  }
  const failed = (message) => (event) => {
    if (!unknownHop(event)) showFailure(message, event.detail.elt);
  };
  document.body.addEventListener("htmx:sendError", failed(
    "the panel could not reach the control plane. Nothing was changed — check that " +
    "the service is running, then try again."
  ));
  document.body.addEventListener("htmx:timeout", failed(
    "the control plane did not answer in time. It may still be finishing the " +
    "action — reload before trying it again."
  ));
  // What this one may NOT say is "Nothing was changed", which it said until an
  // acceptance walk caught it: a 5xx means the control plane started answering and
  // stopped, and from out here there is no way to know how far it got. It was drawn
  // over a rotation that had already re-keyed a node — the operator was told the
  // opposite of what happened and had no reason to look. The send-error handler above
  // may say it, and does: a request that never left the browser changed nothing by
  // construction, and the timeout between them says the honest version of this one.
  document.body.addEventListener("htmx:responseError", (event) => {
    if (unknownHop(event)) return;
    const code = event.detail.xhr.status;
    if (code === 403 && event.detail.elt.closest(".access-dialog") &&
        !event.detail.elt.matches('form[action$="/link-limit"]')) {
      showFailure("Reopen the dialog and try again.", event.detail.elt);
      return;
    }
    if (code === 403 && event.detail.elt.matches('form[action$="/link-limit"]')) {
      showFailure("Reopen the link limit form and try again.", event.detail.elt);
      return;
    }
    showFailure(
      `the control plane could not complete that request (${code}). It may have got ` +
      "part way, so reload the page and check before trying it again; the container's " +
      "log has the reason.",
      event.detail.elt
    );
  });
  // A banner is cleared by the answer that replaces it, not from here. Every console
  // mutation answers the banner slot — with a failure, or with nothing (see
  // panel/mutation_result.html) — and this file used to empty the same slot on any
  // successful exchange, which fires after the swap: the banner the server had just
  // written was wiped by the request that delivered it.
})();
