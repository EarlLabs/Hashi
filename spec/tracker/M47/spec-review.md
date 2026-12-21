# M47 — implementation checkpoint

Compare draft `6fe47d1` with sync `6362e14`. Both project review gates are automatic.

## Scope

The updated scenarios describe the selected transport profile and listener placement, collision and endpoint checks, the expected leaf address for a health fetch, the four isolated traffic walks, and the separate field decision. The generated 78-path contract was unchanged. No design question remains open.

The final spec check stopped on HT-11, the protected field decision. No test carries this ID yet. The checker reported 88 warnings about existing contract and metadata coverage. The Establish a hop screen capture remains for acceptance. Keep M47 open.

## Resume

1. Cover the decision safeguard in HT-11 without claiming field results. Check that the existing configured pair remains intact until explicitly changed. Rerun the final spec check and record its output.
2. Run independent stand acceptance and capture `establish-hop.png` on a disposable account.
3. Follow the [field checklist](../../../docs/deploy/m47-field-check.md) for missing evidence and decisions. No real host was measured or modified. Existing traffic stays in place. The owner selects the target and time and confirms their own devices before any separately authorized retirement.

## Integrated candidate

The automated regression supplies the HT-11 safeguard on the disposable stand. The integration review also verified invalid identity rejection, dedicated-only direct routing, asymmetric pair rotation, and transport isolation. The four TCP matrix runs, full behavioral verification and the final wording review passed. The wording follow-up reran control and the routing-screen E2E file and reused the unaffected earlier results. The [updated final spec check](spec-check.txt) records the integrated code and contract. The field decision and performance measurements still keep M47 open.
