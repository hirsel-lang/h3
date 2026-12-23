# HTTP/3 for Hirsel

`hirsel.ai/h3` provides HTTP/3 request and response streams over `hirsel.ai/quic`,
QPACK field compression, and RFC 9218 priorities. It requires Hirsel 0.6.0 and
reaches only `Net`, `Clock`, `Random` and `Secret`.

This package serves one connection at a time on an endpoint you own.
[examples/connection](examples/connection/main.hirsel) does so with just those four
rights. To serve many connections over several cores, add
[`hirsel.ai/h3_server`](server/README.md) from this repository.

Call `h3.start` on a QUIC connection negotiated with ALPN `h3`. Feed that
connection's QUIC events to `h3.receive`. The server receives a decoded request,
and the client receives informational and final response fields separately.
Read DATA as it arrives with `h3.read_data`. Use `h3.respond` for response headers,
including 103 Early Hints, and `h3.send_data` to queue a shared payload slice.
On the server, call `h3.release` once the handler finishes, including after a
cancellation. Stream closure alone cannot replenish a handler's slot.
A request body still arriving is then stopped with `H3_NO_ERROR`; the response
continues.

Call `h3.begin_shutdown` to send the first GOAWAY. Once `h3.goaway_acknowledged`
is true, call `h3.finish_shutdown` to send the final request cutoff. Use `h3.quiescent` to check when the request
exchanges have drained. If a response fails partway through, call
`h3.reset_stream` to discard queued response bytes and reset the stream.

Call `h3.set_default_priority` when applying a route's priority. It preserves
any PRIORITY_UPDATE the client sent, including one received before its request
headers. Read the effective priority with `h3.stream_priority`.
Construct priority values with `http_wire.priority.priority`.

A server advertises and accepts Extended CONNECT only when
`h3.Limits.enable_connect_protocol` is true. It defaults to false.

The caller supplies limits through `h3.Limits`, and `h3.limits_fit` tells whether
`h3.start` accepts them. The defaults allow 32 KiB of
decoded fields, 64 KiB of encoded fields, 1 KiB of SETTINGS, 256 bytes per
PRIORITY_UPDATE, 100 early priority updates, and 256 KiB of pending frame
prefixes. QPACK advertises a 4,096-byte dynamic table and allows up to 128
blocked streams by default. Set `qpack_max_table_capacity` and
`qpack_blocked_streams` to zero to advertise static-only decoding. The
encoder honors the peer's SETTINGS and defaults to a 4,096-byte local
capacity limit and 128 unacknowledged dynamic sections.

Run the package laws with `hirsel test . --all --locked`. The
[header-byte benchmark](bench/README.md) runs separately.
