# HTTP/3 server groups for Hirsel

`hirsel.ai/h3_server` serves [`hirsel.ai/h3`](../README.md) connections across bounded
units. It needs `Tasks`, `Cores` and `Stderr` besides the rights of `h3`.

A program adds this package, [`h3`](../README.md#which-package-to-add) and `quic`. A client needs
only `h3` and `quic`.

Call `h3_server.bind(net, address, limits)` once and use `h3_server.local_addr(group)` for the
assigned port. One unit owns one UDP socket. With two or more units, one socket
group steers QUIC connection IDs to their issuing units. Each member has
`queue_per_unit` datagram slots of 1,536 bytes. Choose a power of two from 1 to
32,768. A full queue discards new datagrams. Each endpoint allows at most
`connections_per_unit` connections including incomplete handshakes.

Pass the group to `h3_server.serve` with a clock, tasks, stderr, random source, one
`quic.handshake.Identity`, a control, one seed per unit, a factory and a handler.
The supervisor checks the certificate against its TLS signing key and shares
the same generation and sealed QUIC keys across units. The factory receives
the owned seed and zero-based index. Return `Some((h3_server.options(transport), state))`
with only `h3` in the ALPN list and at least three unidirectional streams, or
`None` to refuse startup. Adjust the HTTP and QUIC settings on the returned
options before use. Budget each unit with `unit_bytes`. For dedicated placement
give the supervisor one available core per unit in `Control.cores`.

The handler receives mutable unit state, a QUIC connection handle, mutable H3
and QUIC state and one H3 event. It runs on the endpoint loop, so waiting in
the handler delays every connection on its unit. Call `h3.release` when done
with a request. Returning an error for a request's event resets that request with
`H3_INTERNAL_ERROR` and releases it. No more events come from it, and the other
requests on the connection go on. An error for `Goaway` closes the connection. A
handler trap or budget failure loses the unit. During drain the supervisor reports each cause
kind at most once to stderr, with its site and any capacity figures. It omits
request data, header values and failure text. Cancellation is silent.

Use capacity-one channels for `ready` and `stop`. The supervisor sends one
`()` after every member is ready. A failed start closes the channel without
a value and reclaims the group. Send `Never` to allow the full drain period
or `At(clock, deadline)` to shorten it. Closing the stop channel alone leaves
service running. On stop, members stop admitting connections, send the initial
GOAWAY, wait for its acknowledgement, send the final cutoff and finish accepted
exchanges. The supervisor cancels remaining work at the deadline and joins
all units. Both `startup_ns` and `drain_ns` are positive durations.

Run the laws with `hirsel test server --all --locked --grant Tasks --grant Cores=2 --grant Random --grant Clock --grant Net`.
