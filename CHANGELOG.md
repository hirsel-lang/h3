# Changelog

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
