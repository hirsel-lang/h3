# HTTP/3 for Hirsel

`hirsel.ai/h3` provides HTTP/3 request and response streams over `hirsel.ai/quic`,
QPACK field compression, and RFC 9218 priorities. It requires Hirsel 0.6.0.

## Server groups

Call `h3.bind(net, address, limits)` once and use `h3.local_addr(group)` for the
assigned port. One unit owns one UDP socket. With two or more units, one socket
group steers QUIC connection IDs to their issuing units. Each member has
`queue_per_unit` datagram slots of 1,536 bytes. Choose a power of two from 1 to
32,768. A full queue discards new datagrams. Each endpoint allows at most
`connections_per_unit` connections including incomplete handshakes.

Pass the group to `h3.serve` with a clock, tasks, stderr, random source, one
`quic.handshake.Identity`, a control, one seed per unit, a factory and a handler.
The supervisor checks the certificate against its TLS signing key and shares
the same generation and sealed QUIC keys across units. The factory receives
the owned seed and zero-based index. Return `Some((h3.options(transport), state))`
with only `h3` in the ALPN list and at least three unidirectional streams, or
`None` to refuse startup. Adjust the HTTP and QUIC settings on the returned
options before use. Budget each unit with `unit_bytes`. For dedicated placement
give the supervisor one available core per unit in `Control.cores`.

The handler receives mutable unit state, a QUIC connection handle, mutable H3
and QUIC state and one H3 event. It runs on the endpoint loop, so waiting in
the handler delays every connection on its unit. Call `h3.release` when done
with a request. Returning an error closes that connection. A handler trap or
budget failure loses the unit. During drain the supervisor reports each cause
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

## Connection API

Call `h3.start` on a QUIC connection negotiated with ALPN `h3`. Feed that
connection's QUIC events to `h3.receive`. The server receives a decoded request,
and the client receives informational and final response fields separately.
Read DATA as it arrives with `h3.read_data`. Use `h3.respond` for response headers,
including 103 Early Hints, and `h3.send_data` to queue a shared payload slice.
On the server, call `h3.release` once the handler finishes, including after a
cancellation. Stream closure alone cannot replenish a handler's slot.
A request body still arriving is then stopped with `H3_NO_ERROR`; the response
continues.

Call `h3.begin_shutdown` to send the first GOAWAY, then `h3.finish_shutdown` to
send the final request cutoff. Use `h3.quiescent` to check when the request
exchanges have drained. If a response fails partway through, call
`h3.reset_stream` to discard queued response bytes and reset the stream.

Call `h3.set_default_priority` when applying a route's priority. It preserves
any PRIORITY_UPDATE the client sent, including one received before its request
headers. Read the effective priority with `h3.stream_priority`.
Construct priority values with `http_wire.priority.priority`.

A server advertises and accepts Extended CONNECT only when
`h3.Limits.enable_connect_protocol` is true. It defaults to false.

The caller supplies limits through `h3.Limits`. The defaults allow 32 KiB of
decoded fields, 64 KiB of encoded fields, 1 KiB of SETTINGS, 256 bytes per
PRIORITY_UPDATE, 100 early priority updates, and 256 KiB of pending frame
prefixes. QPACK advertises a 4,096-byte dynamic table and allows up to 128
blocked streams by default. Set `qpack_max_table_capacity` and
`qpack_blocked_streams` to zero to advertise static-only decoding. The
encoder honors the peer's SETTINGS and defaults to a 4,096-byte local
capacity limit and 128 unacknowledged dynamic sections.

Run the package laws with `hirsel test . --all --locked --grant Tasks --grant Cores=2 --grant Random --grant Clock --grant Net`. The
[header-byte benchmark](bench/README.md) runs separately.
