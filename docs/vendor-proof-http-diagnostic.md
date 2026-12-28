# Narrow receiver diagnostic (OFF)

The fixed existing `invalid_response` category collapses non-200 status,
duplicate/malformed framing, content type, length and trailing bytes. In
`drain_old` / `drain_new`, this can arise before a durable claim or at the
independent proof GET after a claim. This information is not equivalent to a
provider review, an ACK, or a delivery. No replay or unwrap of source data.

Optional `WOKKER_VENDOR_PERIODIC_PROOF_HTTP_DIAG=1` adds one fixed-enum
warning for the existing failed proof GET only. Default OFF. No new request,
retry, cadence, source/VPS change, proof acceptance, claim or delivery change.
Never logs status reason text, response body, headers, URLs, credentials,
IDs or digests. Outer `invalid_response` and fail-closed behavior unchanged.

`stage=pre_claim|post_claim` distinguishes whether this invocation had
already committed a claim before this proof GET. `response=http_403` is
listener request refusal; `http_404` unrecognized endpoint;
`http_409` listener catch-all; `http_other_status` other noncanonical status;
`status_line`, `header_syntax`, `duplicate_header`, `content_type`,
`transfer_encoding`, `length_syntax`, `length_cap`, `trailing_body`
are fixed response rejection classes. `unknown` contains no raw detail.

A 409 does not reveal the source-side exception. Current listener
`Slot.get_alerts` refuses invalid/expired active lease or changed grant,
unhealthy source (including checking), already ACKed digest, invalid
proof and other failures. Distinguish only with an authorized future
source-side aggregate diagnostic; never fetch a snapshot solely for diagnosis
because GET may establish/freeze the active lease. No actual source status
concluded from this isolated patch.

Offline synthetic tests use a fake stream and sender, no source traffic.
Production activation and any later source-side diagnostic are separate
approvals.
