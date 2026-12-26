# HTTP/3 over loopback UDP

The same release client drives Hirsel, Quinn with h3, and quiche, one server at a time.
It uses TLS certificate pins, ALPN `h3`, a 1,200-byte QUIC datagram limit and no HTTP cache.
The Hirsel server holds the five files in memory. The packaged servers use their own file
serving paths. Results include those differences and the common client's cost.

## Build and create temporary files

From the repository root, set `HIRSEL` to the compiler. Keep this scratch directory outside the checkout.

```sh
run=$(mktemp -d)
mkdir -p "$run/data/certs" "$run/data/www"
"$HIRSEL" build bench/loopback --release --locked --grant Clock --grant Random --grant Stdout \
  --grant 'Net=UdpBind 127.0.0.1/32 0-65535;UdpSend 127.0.0.1/32 1-65535' --dir data -o "$run/h3bench"
cd "$run"
umask 077
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 2 \
  -subj /CN=localhost -addext subjectAltName=DNS:localhost \
  -keyout data/certs/priv.key -out data/certs/cert.pem
openssl x509 -in data/certs/cert.pem -outform DER -out data/certs/cert.der
openssl pkcs8 -topk8 -nocrypt -in data/certs/priv.key -outform DER -out data/certs/key.der
./h3bench fixtures
```

For a quick run start `./h3bench serve 4443` and use `./h3bench mixed 4443 1 5`
from the same directory in another terminal. Use `tickets` in place of `serve` for `early`.

## Matched server runs on Linux

Pick two idle CPUs on distinct physical cores. The commands below use 8 for the server and 10
for the client. Each server runs alone in a fresh network namespace. Use the same files,
CPU placement, warmups and repeat counts for all three.

```sh
quinn=stammw/quinn-interop@sha256:66fb3e1abbf45208592860c57011099067f9b6f2c3187671967617a127624667
quiche=cloudflare/quiche-qns@sha256:8e89617262cb43fe2244ed02fe76c00f29fecb4fe0d287e3d41381b29dc9dfec
opts=(--rm --name h3loop --network none --cpuset-cpus=8 -e RUST_LOG=error
      -v "$PWD/data/certs:/certs:ro" -v "$PWD/data/www:/www:ro")
```

Choose one command. For early data use `tickets` for Hirsel and append `--early-data`
for quiche. The Quinn binary serves HTTP/3 with `TESTCASE=http3`.

```sh
docker run -d "${opts[@]}" -v "$PWD:/work:ro" -w /work --entrypoint /work/h3bench "$quiche" serve 443
docker run -d "${opts[@]}" -e TESTCASE=http3 --entrypoint /h3-quinn/server "$quinn"
docker run -d "${opts[@]}" --entrypoint /quiche/quiche-server "$quiche" \
  --listen 127.0.0.1:443 --root /www --cert /certs/cert.pem --key /certs/priv.key \
  --no-retry --disable-pacing --disable-gso
```

Join only the network namespace. Run the client as your own user. Each command takes
a mode, port, warmup count and measured connection count. Check exit status and save
the JSON from each invocation. Run `early` on a ticket-enabled server separately.

```sh
pid=$(docker inspect -f '{{.State.Pid}}' h3loop)
net=(sudo nsenter -t "$pid" -n --)
client=("${net[@]}" setpriv --reuid="$(id -u)" --regid="$(id -g)" --init-groups taskset -c 10 ./h3bench)
"${client[@]}" bulk 443 2 15
"${client[@]}" fresh 443 5 100
"${client[@]}" mixed 443 2 15
"${client[@]}" priority 443 2 15
"${client[@]}" early 443 2 20
```

For paired loss runs, create a fresh isolated server for each condition. Place netem
under a token bucket with a burst smaller than two full datagrams so large UDP
segmentation offload batches split before the loss decision. Keep this configuration
on the control run with `loss=0%`. Never install a qdisc on the host. Record the
netem packet and drop counts. Stopping the container removes its namespace.

```sh
loss=0.1%
test "$(docker inspect -f '{{.HostConfig.NetworkMode}}' h3loop)" = none &&
  test "$(readlink /proc/self/ns/net)" != "$(sudo readlink /proc/"$pid"/ns/net)" &&
  "${net[@]}" tc qdisc add dev lo root handle 1: tbf rate 20gbit burst 1800 limit 4000000 &&
  "${net[@]}" tc qdisc add dev lo parent 1:1 handle 10: netem loss "$loss" seed 9234
"${client[@]}" mixed 443 2 15
"${net[@]}" tc -s qdisc show dev lo
"${client[@]}" priority 443 2 15
"${net[@]}" tc -s qdisc show dev lo
docker logs h3loop
docker stop h3loop
```

## Reading a sample

* `bulk` measures application goodput in decimal Gbit/s from issuing GET on stream 0
  through verified completion of 4 MiB. `get_ns` retains full precision.
* `fresh` reports serial full handshakes plus completed 1 KiB GETs per second over
  `wall_ns`, including new client endpoints, sockets and close. `connect_ns` ends at
  Connected and `total_ns` at verified response completion, both measured from dialing.
* `early` primes a new single-use ticket for each connection, issues an idempotent GET
  before Connected and requires resumed TLS with accepted early data. Compare `total_ns`,
  which excludes priming. The Hirsel server additionally reports receipt of early
  stream 0 via `early_stream_echo`. External peers have no such application marker.
  A refusal, missing ticket or timeout gives no sample.
* `mixed` submits four distinct 1 KiB GETs on streams 4, 8, 12 and 16 after at least
  64 KiB of the 4 MiB response has arrived and before its end. `injected_at` records
  the actual byte offset. Compare the four `get_ns` times and retain the bulk result.
  `priority` changes only the bulk request, sending RFC 9218 `priority: u=6, i`.
  This lets a peer schedule interactive traffic ahead of background data.
* The client requires one 200 response per expected stream, checks every chunk by
  offset against the path-specific fixture and requires exactly one Finished per stream.
  An optional `upload_stop` records the server's STOP_SENDING code. A response reset
  fails the trial even when the server also stopped the request.
  Response QPACK waits observed after each QUIC event and DATA read are included in time
  and reported as `blocks` and `blocked_ns`. These GETs expect no trailers.
  The Hirsel server logs outstanding request-side blocks with their required insert counts.
  A zero count says nothing about stalls internal to an external server.
