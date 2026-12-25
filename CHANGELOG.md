# Changelog

## h3 6.0.2 and h3_server 5.0.2

- Index active exchanges by stream ID with `swap_remove`, store per-exchange outgoing prefixes directly on `Exchange`, retain `encoder_buf` across dynamic QPACK bursts, and unblock only streams currently waiting in the QPACK decoder.
- Index pending QPACK encoder sections per stream to eliminate quadratic `can_block` scans and linear `receive_decoder` shifts while keeping decoder feedback and section discard allocation-free.
- Raise connection working-buffer retention to 8 KiB (bounded by `Limits`), pool up to four recycled `qpack.Fields`, buffer up to 16-byte frame heads in `stream.Reader` for single-read framing, and avoid detaching the shared read buffer on partial `HEADERS`.
- Add `SETTINGS_MAX_FIELD_SECTION_SIZE` inbound/outbound boundary laws and re-home static QPACK, Huffman, and reviewed QPACK corpus laws into `h3`.

## 6.0.1

- Move to `hirsel.ai/quic` 3.0.1 (`h3_server` 5.0.1).

## h3 6.0.0 and h3_server 5.0.0

- Use QUIC 3.0.0. A program that uses `quic` beside `h3` moves to it too. The API of `h3` is otherwise unchanged.
- With path_keys 1.0.1, opening and sealing a packet allocates nothing, and a full handshake takes about 106 fewer allocations on the server.

## h3 5.0.0 and h3_server 4.0.0

- `Limits.skip_scratch_bytes` is gone. A connection reads headers and skipped frames through one working buffer, which it keeps up to 1 KiB.
- `h3.stream.next` puts a header section in a buffer its caller passes, and `Headers` no longer carries one. The reader keeps frame heads in place and allocates only for a section that arrives in pieces.
- Reading a small request allocates nothing for its frames or its priority.
- Use QUIC 2.0.0. A program that uses `quic` beside `h3` moves to it too.

## h3 4.1.0 and h3_server 3.0.1

- `h3.finish_with` answers a request with its status, fields and whole body in one call. What fits leaves as one write that also ends the stream, and the library sends the rest as room returns. `h3.respond` and `h3.send_data` remain for replies whose body is not there yet.
- Use QUIC 1.10.0.

## h3 4.0.0 and h3_server 3.0.0

- A field list is an `h3.qpack.Fields`, which holds all names and values in one buffer. It replaces the list of fields in requests, responses and trailers, in both directions.
- `message.Request` is opaque. Its method, path, authority, scheme and protocol are views into its fields.
- `h3.recycle` takes a batch of events back after you have read it, so the next request on the connection reuses its field storage.

## h3 3.0.0 and h3_server 2.0.0

- `Requested(id, request, end)` says whether the request ended with its headers. If `end` is true, no `Finished` follows, so a server can answer at once from the request it was given. A server that waited for `Finished` must also answer on `end`.
- A request that ends with its headers and promises a body in `content-length` is malformed before it reaches the handler. Before, `Requested` came first and `Cancelled` after it.
- `h3.receive_event` takes one QUIC event. `h3_server` uses it and no longer makes lists for each event.

## h3 2.0.7 and h3_server 1.0.9

- A server unit waits for its next real deadline. Before, it woke every 5 ms while it had recent traffic, so a lone request cost about ten receive calls. A drain reaches a unit with open connections within 100 ms, and an idle one at once.
- Use QUIC 1.9.45.

## h3 2.0.6 and h3_server 1.0.8

A stop, a reset or a full queue on one request now ends only that request. Before, some of these closed the whole connection.

- When the peer stops a stream while a write is ready for it, the write is dropped and `Cancelled` follows. The connection used to close with `H3_INTERNAL_ERROR`. This affected a server that answers an upload early and a client that stops reading a reply.
- A full QPACK encoder queue gives `Error(Capacity)` for that write. The connection used to close with `H3_EXCESSIVE_LOAD`.
- QPACK decoder instructions that do not fit yet stay queued and go out later.
- `h3_server`: an error from the handler for a request's event resets that request with `H3_INTERNAL_ERROR`. An error for `Goaway` still closes the connection.
- Use QUIC 1.9.43.

## h3 2.0.5 and h3_server 1.0.7

The tests compare the QPACK static table with RFC 9204 Appendix A, and CI runs the client and
the server against aioquic. Behavior is unchanged.

## h3 2.0.4 and h3_server 1.0.6

- One `read_data` call goes on through every DATA frame that has arrived and fits, instead of stopping at the end of each frame. Events, limits and flow control stay the same.

A server receiving bodies in 1 KiB frames uses about a quarter fewer instructions. Bodies in frames of 8 KiB and up are unchanged.

## h3 2.0.3 and h3_server 1.0.5

- QPACK acknowledgments wait for the next head this side sends, so they share its packet. They go at once when 16 bytes are waiting, or with a cancellation.
- Use QUIC 1.9.42, which returns a request slot in the packet that ends the reply.

Together these take one small call at a time from three packets to two, counting both directions.

## h3 2.0.2 and h3_server 1.0.4

Use bitpack 1.1.2 and QUIC 1.9.41, so applications can share the newer bitpack. HTTP/3 behavior is unchanged.

## h3 2.0.1 and h3_server 1.0.3

Use QUIC 1.9.40 so applications can share one transport with the same pacing, stream scheduling and path probe behavior.
