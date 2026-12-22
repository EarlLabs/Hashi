# M50 — carry-over

The independent review reported no critical and one high finding: with 50 users on a phone, a swipe on the map did not scroll the page. Fixed, along with the wheel on desktop and the list heading. Checked with emulated touch in Chromium, not on a physical phone.

Open, low: selecting a node while the `users` request is still in flight cancels that request, and the checkbox returns to match the map.

On the owner’s instruction of 2026-12-22 the pull request was merged before the CI stand run finished. That run on `main` then passed in full: 282 stand scenarios and both isolated walks.
