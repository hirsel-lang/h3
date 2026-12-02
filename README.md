# HTTP/3 for Hirsel

`hirsel.ai/h3` provides HTTP/3 request and response streams over `hirsel.ai/quic`,
QPACK field compression, and RFC 9218 priorities. It requires Hirsel 0.4.4.

Call `h3.start` on a QUIC connection negotiated with ALPN `h3`. Feed that
connection's QUIC events to `h3.receive`. The server receives a decoded request,
and the client receives informational and final response fields separately.
Read DATA as it arrives with `h3.read_data`. Use `h3.respond` for response headers,
including 103 Early Hints, and `h3.send_data` to queue a shared payload slice.
On the server, call `h3.release` once the handler finishes, including after a
cancellation. Stream closure alone cannot replenish a handler's slot.

Call `h3.begin_shutdown` to send the first GOAWAY, then `h3.finish_shutdown` to
send the final request cutoff. Already admitted exchanges can drain.

The caller supplies limits through `h3.Limits`. The defaults allow 32 KiB of
decoded fields, 64 KiB of encoded fields, 1 KiB of SETTINGS, 256 bytes per
PRIORITY_UPDATE, 100 early priority updates, and 256 KiB of pending frame
prefixes. QPACK advertises a zero-capacity table and zero blocked streams.
To opt in, set the advertised capacity and blocked-stream limit explicitly.
The maximum table capacity defaults to 4,096 bytes. The encoder tracks at
most 128 unacknowledged dynamic sections by default.

Run the package laws with `hirsel test . --locked`. The
[header-byte benchmark](bench/README.md) runs separately.
