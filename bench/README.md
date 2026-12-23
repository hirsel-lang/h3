# QPACK header bytes

Build with `hirsel build bench --release --grant Stdout -o h3-bench` and run it. The client encodes 168 GET requests for
distinct modules twice, using the same ordered field lists at capacities 0 and 4,096.
The measurements count complete HEADERS frames and encoder instructions upstream.
The peer receives encoder instructions before each field section and acknowledges each
dynamic section. QUIC packet overhead and downstream acknowledgments are outside the count.
