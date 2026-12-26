# HTTP/3 for Hirsel

`hirsel.ai/h3` provides HTTP/3 request and response streams over `hirsel.ai/quic`,
QPACK field compression, and RFC 9218 priorities. It requires Hirsel 0.6.0 and
reaches only `Net`, `Clock`, `Random` and `Secret`.

This package serves one connection at a time on an endpoint you own.
[examples/connection](examples/connection/main.hirsel) does so with just those four
rights. To serve many connections over several cores, add
[`hirsel.ai/h3_server`](server/README.md) from this repository.

## Which package to add

| You write | Add | Rights the program needs |
|---|---|---|
| a client, or a server on an endpoint you own | `h3`, and `quic` for the endpoint | `Net`, `Clock`, `Random`, `Secret` |
| a server on several cores | `h3_server`, `h3` and `quic` | also `Tasks`, `Cores`, `Stderr` |

```sh
hirsel add github:hirsel-lang/h3 --allow Net,Clock,Random,Secret
hirsel add github:hirsel-lang/quic@COMMIT --allow Net,Clock,Random,Secret
# server on several cores
hirsel add github:hirsel-lang/h3/server --allow Net,Clock,Random,Secret,Tasks,Cores,Stderr
```

COMMIT is the `rev` of `quic` in this package's [`hirsel.hdata`](hirsel.hdata); another revision
is refused, because one program holds one `quic`.

## Use

Call `h3.start` on a QUIC connection negotiated with ALPN `h3`. Feed that
connection's QUIC events to `h3.receive`, or one at a time to `h3.receive_event`.
The server receives a decoded request in `Requested(id, request, end)`. When `end` is
true the request ended with its headers, and no `Finished` follows.
Read a request with `h3.message.method`, `h3.message.path`, `h3.message.authority` and
`h3.message.fields`. They are views into the request, so nothing is copied.
A field list is an `h3.qpack.Fields`. Make one with `h3.qpack.fields(bytes, count)`, add to it
with `h3.qpack.push` and empty it with `h3.qpack.clear`. A response field list that is
cleared and filled again allocates nothing once it is large enough.
Hand a batch of events back with `h3.recycle` after you have read it, and the next request on
that connection reuses its field storage. `h3_server` does this for you.
The client receives informational and final response fields separately.
Read a body as it arrives with `h3.read_data`; one call takes all the DATA that has
arrived and fits. Use `h3.respond` for response headers,
including 103 Early Hints, and `h3.send_data` to queue a shared payload slice.
If the whole body is ready, `h3.finish_with` sends the headers, the body and the end of the
stream in one call. It copies the body and keeps whatever does not fit yet.
On the server, call `h3.release` once the handler finishes, including after a
cancellation. Stream closure alone cannot replenish a handler's slot.
A request body still arriving is then stopped with `H3_NO_ERROR`; the response
continues.

Call `h3.begin_shutdown` to send the first GOAWAY. Once `h3.goaway_acknowledged`
is true, call `h3.finish_shutdown` to send the final request cutoff. Use `h3.quiescent` to check when the request
exchanges have drained. If a response fails partway through, call
`h3.reset_stream` to discard queued response bytes and reset the stream.

On the client, the first `Goaway` stops new requests. Keep driving the endpoint
and reading responses below the cutoff, including those waiting for QPACK.
`Cancelled(id, H3_REQUEST_REJECTED)` identifies an unprocessed request that
the caller can retry on another connection. The endpoint never retries it.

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

Run the package laws with `hirsel test . --all --locked --grant Tasks`. The
[header-byte benchmark](bench/README.md) and [release loopback suite](bench/loopback/README.md) run separately.
`interop.py` runs a client and a server of this package against two stock aioquic versions.
The default requirements exercise a peer whose decoder advertises zero capacity.
Use `requirements-dynamic.txt` and `--require-dynamic` for dynamic QPACK in both directions.

The [interop workflow](.github/workflows/interop.yml) also pins h3spec 0.1.15 on Linux x86-64.
Pass `--h3spec /path/to/h3spec` to `interop.py` with the same endpoint and certificate directory
to run both HTTP/3 cases that expect a successful GET response (`TE: trailers` and an unknown
extension frame). Each case must negotiate `h3` and pass exactly once. An unrelated CA must
produce `TLSUnknownCa`. This check covers those two requests only and excludes the transport
and protocol error suites.
