#!/usr/bin/env python3
"""HTTP/3 against aioquic at the version requirements.txt pins, in both roles.

Each side sends requests whose fields are static table entries, repeated custom fields and
values longer than the dynamic table, with a body larger than the receiver's flow control
windows and trailers. The server answers with the same fields, body and trailers. The oracle
is what aioquic itself encoded or decoded, and hashlib for the bodies.

Each server also refuses one upload with a whole response while the body is still arriving, and
stops the rest with H3_NO_ERROR (RFC 9114 section 4.1). aioquic stops one reply half way. Only
that request may end: those before, beside and after it finish.

A field section uses the dynamic table exactly when its Required Insert Count is not zero, so
its first byte is not zero (RFC 9204 section 4.5.1). Every direction must show such a section.

Certificates are checked throughout. aioquic trusts only an authority made for this run, and
Hirsel pins the leaf that authority issued. A second authority and a wrong pin are refused.

Usage: interop.py --endpoint BINARY --certs DIR
DIR is the directory the endpoint was built to read.
"""
import argparse
import asyncio
import datetime
import hashlib
import sys
from pathlib import Path

from aioquic.asyncio import QuicConnectionProtocol, connect, serve
from aioquic.h3.connection import H3Connection
from aioquic.h3.events import DataReceived, HeadersReceived
from aioquic.quic.configuration import QuicConfiguration
from aioquic.quic.events import ConnectionTerminated, StreamReset
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

DEADLINE = 30
ROUNDS = 6
BODY = 300_000
H3_NO_ERROR = 0x100
H3_REQUEST_REJECTED = 0x10B
H3_REQUEST_CANCELLED = 0x10C
H3_MESSAGE_ERROR = 0x10E

FIELDS = [
    # Whole static table entries (RFC 9204 Appendix A).
    ('accept', '*/*'),
    ('accept-encoding', 'gzip, deflate, br'),
    ('accept-ranges', 'bytes'),
    ('cache-control', 'public, max-age=31536000'),
    ('content-type', 'application/x-www-form-urlencoded'),
    ('content-type', 'text/plain;charset=utf-8'),
    ('range', 'bytes=0-'),
    ('strict-transport-security', 'max-age=31536000; includesubdomains; preload'),
    ('vary', 'origin'),
    ('x-content-type-options', 'nosniff'),
    ('access-control-allow-credentials', 'TRUE'),
    ('access-control-allow-methods', 'get, post, options'),
    ('alt-svc', 'clear'),
    ('content-security-policy', "script-src 'none'; object-src 'none'; base-uri 'none'"),
    ('early-data', '1'),
    ('purpose', 'prefetch'),
    ('x-frame-options', 'sameorigin'),
    # Static names with other values.
    ('age', '86399'),
    ('if-none-match', '"5d8c72a5edda8"'),
    ('referer', 'https://localhost/a?b=c&d=%20'),
    ('user-agent', 'interop/1.0 (loopback)'),
    ('x-forwarded-for', '192.0.2.7, 2001:db8::7'),
    # Names outside the static table, repeated in every request.
    ('x-tenant', 'tenant-0042'),
    ('x-request-class', 'interactive'),
    ('x-empty', ''),
    ('x-punctuation', '\\^`~|{}<>[]"'),
    ('x-utf8', 'caf\u00e9 \u2603'),
    ('x-long', 'abcdefghijklmnopqrstuvwxyz0123456789' * 28),
    ('x-longer-than-the-table', '~{long}|' * 1000),
]
TRAILERS = [('x-body-check', 'complete'), ('x-tenant', 'tenant-0042'), ('server-timing', 'total;dur=12.5')]


def wire(fields):
    return [(name.encode(), value.encode()) for name, value in fields]


def pattern(n):
    """Byte i is (31 i + 7) mod 256, as interop.hirsel writes it."""
    period = bytes((i * 31 + 7) & 0xFF for i in range(256))
    return (period * (n // 256 + 1))[:n]


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def issue(name, issuer=None):
    """A P-256 certificate and key: an authority, or a localhost leaf that `issuer` signs."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    signer, signer_key = issuer or (None, key)
    now = datetime.datetime.now(datetime.timezone.utc)
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(signer.subject if signer else subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(hours=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=signer is None, path_length=None), critical=True)
    )
    if signer:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost')]), critical=False)
    return builder.sign(signer_key, hashes.SHA256()), key


def insert_count_increment(n):
    """RFC 9204 section 4.4.3: 00, then n in a 6-bit prefix."""
    if n < 63:
        return bytes([n])
    out, n = [63], n - 63
    while n >= 128:
        out.append(n % 128 + 128)
        n //= 128
    return bytes(out + [n])


def prefixed(data, at, bits):
    """An RFC 7541 section 5.1 integer and where it ends. IndexError when it is cut short."""
    value, mask = data[at] & ((1 << bits) - 1), (1 << bits) - 1
    at += 1
    if value == mask:
        shift = 0
        while True:
            value += (data[at] & 127) << shift
            at, shift = at + 1, shift + 7
            if data[at - 1] < 128:
                break
    return value, at


class InsertCounts:
    """aioquic's QPACK decoder, and the Insert Count Increments that aioquic never sends."""

    def __init__(self, decoder, acknowledge):
        self.decoder, self.acknowledge, self.unread = decoder, acknowledge, b''

    def __getattr__(self, name):
        return getattr(self.decoder, name)

    def feed_encoder(self, data):
        unblocked = self.decoder.feed_encoder(data)
        self.unread += data
        inserts = 0
        while self.unread:
            try:
                end, inserted = self.instruction(self.unread)
            except IndexError:
                break
            if end > len(self.unread):
                break
            self.unread, inserts = self.unread[end:], inserts + inserted
        if inserts:
            self.acknowledge(inserts)
        return unblocked

    @staticmethod
    def instruction(data):
        """Where the first encoder instruction ends, and whether it inserts (section 4.3)."""
        if data[0] & 0x80:
            _, at = prefixed(data, 0, 6)
        elif data[0] & 0x40:
            name, at = prefixed(data, 0, 5)
            at += name
        else:
            _, at = prefixed(data, 0, 5)
            return at, not data[0] & 0x20
        value, at = prefixed(data, at, 7)
        return at + value, True


class RecordingH3(H3Connection):
    """aioquic's connection, noting which field sections used the dynamic table."""

    # aioquic offers its peer no table by default. It cannot resume a blocked section, so
    # Hirsel may only refer to entries that InsertCounts has acknowledged.
    _max_table_capacity = property(lambda self: 4096, lambda self, value: None)

    def __init__(self, *args, **kwargs):
        self.sent_dynamic = self.received_dynamic = False
        super().__init__(*args, **kwargs)
        self._decoder = InsertCounts(self._decoder, lambda n: self._send_qpack_instructions(
            self._local_decoder_stream_id, insert_count_increment(n)))

    def _encode_headers(self, stream_id, headers):
        section = super()._encode_headers(stream_id, headers)
        self.sent_dynamic |= section[0] != 0
        return section

    def _decode_headers(self, stream_id, frame_data):
        self.received_dynamic |= frame_data[0] != 0
        return super()._decode_headers(stream_id, frame_data)


class Peer(QuicConnectionProtocol):
    """One aioquic connection. As a server it echoes, except that it rejects its request number
    `reject` and answers its request number `refuse` with 413 half way through the body."""

    def __init__(self, *args, reject=None, refuse=None, made=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.http = RecordingH3(self._quic)
        self.reject, self.refuse, self.cancel = reject, refuse, None
        self.messages, self.done, self.finished = {}, {}, []
        self.closed = None
        if made is not None:
            made.append(self)

    def quic_event_received(self, event):
        if isinstance(event, ConnectionTerminated):
            self.closed = event
            for future in self.done.values():
                if not future.done():
                    future.set_exception(ConnectionError(str(event)))
        if isinstance(event, StreamReset) and event.stream_id in self.done:
            self.done[event.stream_id].set_result(event.error_code)
        for e in self.http.handle_event(event):
            if not isinstance(e, (HeadersReceived, DataReceived)):
                continue
            message = self.messages.setdefault(e.stream_id, {'sections': [], 'body': bytearray()})
            if isinstance(e, HeadersReceived):
                message['sections'].append(list(e.headers))
                if not self._quic.configuration.is_client and e.stream_id // 4 == self.reject:
                    self.http.terminate_request(e.stream_id, error_code=H3_REQUEST_REJECTED)
            else:
                message['body'] += e.data
                half = len(message['body']) >= BODY // 2
                if half and e.stream_id == self.cancel:
                    self.cancel = None
                    self._quic.stop_stream(e.stream_id, H3_REQUEST_CANCELLED)
                if half and not self._quic.configuration.is_client and e.stream_id // 4 == self.refuse:
                    self.refuse = None
                    self.http.send_headers(e.stream_id, [(b':status', b'413')], True)
                    self._quic.stop_stream(e.stream_id, H3_NO_ERROR)
            if e.stream_ended:
                self.finish(e.stream_id, message)
        self.transmit()

    def finish(self, stream_id, message):
        if stream_id in self.done:
            self.done[stream_id].set_result(message)
            return
        self.finished.append(message)
        head = [(n, v) for n, v in message['sections'][0] if not n.startswith(b':')]
        self.http.send_headers(stream_id, [(b':status', b'200')] + head)
        self.http.send_data(stream_id, bytes(message['body']), False)
        self.http.send_headers(stream_id, message['sections'][1], True)

    def request(self, extra=(), path=b'/echo', cancel=False):
        """The answer to come: a message, or the code that reset it. `cancel` stops the reply."""
        stream_id = self._quic.get_next_available_stream_id()
        if cancel:
            self.cancel = stream_id
        self.done[stream_id] = asyncio.get_running_loop().create_future()
        self.http.send_headers(stream_id, REQUEST + [(b':path', path)] + wire(FIELDS) + list(extra))
        self.http.send_data(stream_id, pattern(BODY), False)
        self.http.send_headers(stream_id, wire(TRAILERS), True)
        self.transmit()
        return self.done[stream_id]


REQUEST = [(b':method', b'POST'), (b':scheme', b'https'), (b':authority', b'localhost')]


def check_message(who, message, pseudo):
    """`message` is exactly the fields, body and trailers above, in order."""
    require(len(message['sections']) == 2, f'{who}: {len(message["sections"])} field sections, not a head and trailers')
    head, trailers = message['sections']
    require(sorted(head[:len(pseudo)]) == sorted(pseudo), f'{who}: pseudo-header fields {head[:len(pseudo)]}')
    require(head[len(pseudo):] == wire(FIELDS), f'{who}: fields {head[len(pseudo):]}')
    require(bytes(message['body']) == pattern(BODY), f'{who}: a body of {len(message["body"])} bytes differs')
    require(trailers == wire(TRAILERS), f'{who}: trailers {trailers}')


def check_dynamic(who, http):
    require(http.sent_dynamic, f'{who}: aioquic never used the dynamic table')
    require(http.received_dynamic, f'{who}: Hirsel never used the dynamic table')


async def start(*argv):
    return await asyncio.create_subprocess_exec(
        *map(str, argv), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT, limit=1 << 20)


async def stop(child):
    if child.returncode is None:
        child.kill()
    await child.wait()


async def hirsel_server(args, authority, other):
    child = await start(args.endpoint, 'server')
    try:
        line = (await child.stdout.readline()).decode().split()
        require(len(line) == 2 and line[0] == 'bound', f'the endpoint printed {line}')
        port = int(line[1])

        def configuration(trusted):
            c = QuicConfiguration(is_client=True, alpn_protocols=['h3'], server_name='localhost')
            c.load_verify_locations(cadata=trusted.public_bytes(serialization.Encoding.PEM))
            return c

        made = []
        try:
            async with connect('127.0.0.1', port, configuration=configuration(other),
                               create_protocol=lambda *a, **k: Peer(*a, made=made, **k)):
                pass
        except ConnectionError:
            pass
        else:
            raise AssertionError('aioquic accepted a certificate from another authority')
        require(made[0].closed is not None and 'certificate' in made[0].closed.reason_phrase,
                f'aioquic refused the other authority with {made[0].closed}')

        async with connect('127.0.0.1', port, configuration=configuration(authority), create_protocol=Peer) as peer:
            answers = [await peer.request() for _ in range(ROUNDS - 3)]
            # RFC 9114 section 4.2: a connection-specific field makes the request malformed.
            refused = await peer.request([(b'connection', b'close')])
            require(refused == H3_MESSAGE_ERROR, f'Hirsel answered a malformed request with {refused!r}')
            beside = asyncio.gather(*(peer.request() for _ in range(3)))
            stopped = await peer.request(cancel=True)
            require(stopped == H3_REQUEST_CANCELLED, f'Hirsel ended a stopped reply with {stopped!r}')
            early = await peer.request(path=b'/refused')
            require(isinstance(early, dict) and early['sections'] == [[(b':status', b'413')]] and not early['body'],
                    f'Hirsel refused an upload with {early!r:.200}')
            answers += await beside
            answers.append(await peer.request())
            for answer in answers:
                check_message('Hirsel server', answer, [(b':status', b'200')])
            check_dynamic('Hirsel server', peer.http)
    except BaseException:
        await stop(child)
        print((await child.stdout.read()).decode()[-2000:], file=sys.stderr)
        raise
    finally:
        await stop(child)


def parse_reports(lines):
    """The client's printed responses: a message each, or the code that refused the request."""
    reports, message = [], None
    for line in lines:
        tag, *rest = line.split(' ')
        if tag == 'head':
            message = {'sections': [[(b':status', rest[0].encode())], []]}
        elif tag in ('field', 'trailer'):
            message['sections'][tag == 'trailer'].append(tuple(bytes.fromhex(x) for x in rest))
        elif tag == 'body':
            message['body'] = rest
        elif tag == 'finished':
            reports.append(message)
        elif tag == 'cancelled':
            reports.append(int(rest[0]))
    return reports


async def hirsel_client(args, leaf, key):
    configuration = QuicConfiguration(is_client=False, alpn_protocols=['h3'])
    configuration.certificate, configuration.private_key = leaf, key
    made, rejected, refused = [], 2, 3
    server = await serve('127.0.0.1', 0, configuration=configuration,
                         create_protocol=lambda *a, **k: Peer(*a, reject=rejected, refuse=refused, made=made, **k))
    port = server._transport.get_extra_info('sockname')[1]
    fields = [f'{n}={v}' for n, v in FIELDS] + [f'+{n}={v}' for n, v in TRAILERS]

    async def run(pin):
        child = await start(args.endpoint, 'client', port, pin, ROUNDS, BODY, *fields)
        try:
            output, _ = await child.communicate()
            return output.decode().splitlines()
        finally:
            await stop(child)

    try:
        lines = await run('00' * 32)
        require(lines == ['closed pin'], f'a wrong pin ended with {lines}')
        made.clear()
        lines = await run(leaf.fingerprint(hashes.SHA256()).hex())
    finally:
        server.close()
    reports = parse_reports(lines)
    require(lines and lines[-1] == 'done' and len(reports) == ROUNDS,
            'the Hirsel client printed ' + ' | '.join(line[:80] for line in lines[-8:]))
    for i, report in enumerate(reports):
        if i == rejected:
            require(report == H3_REQUEST_REJECTED, f'the rejected request gave {report!r}')
            continue
        require(isinstance(report, dict), f'request {i} was cancelled with {report}')
        if i == refused:
            empty = {'sections': [[(b':status', b'413')], []], 'body': ['0', hashlib.sha256().hexdigest()]}
            require(report == empty, f'the refused upload gave {report!r:.200}')
            continue
        digest = [str(BODY), hashlib.sha256(pattern(BODY)).hexdigest()]
        require(report['body'] == digest, f'Hirsel client: body {report["body"]}, not {digest}')
        check_message('Hirsel client', report | {'body': pattern(BODY)}, [(b':status', b'200')])
    require(len(made) == 1 and len(made[0].finished) == ROUNDS - 2, 'aioquic did not finish every accepted request')
    for message in made[0].finished:
        check_message('aioquic server', message, REQUEST + [(b':path', b'/echo')])
    check_dynamic('Hirsel client', made[0].http)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--endpoint', type=Path, required=True)
    parser.add_argument('--certs', type=Path, required=True)
    args = parser.parse_args()
    args.endpoint = args.endpoint.resolve()
    authority, other = issue('interop authority'), issue('another authority')
    leaf, key = issue('localhost', authority)
    args.certs.mkdir(parents=True, exist_ok=True)
    (args.certs / 'cert.der').write_bytes(leaf.public_bytes(serialization.Encoding.DER))
    (args.certs / 'key.der').write_bytes(key.private_bytes(
        serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    failed = False
    for name, case in (('server', hirsel_server(args, authority[0], other[0])),
                       ('client', hirsel_client(args, leaf, key))):
        try:
            await asyncio.wait_for(case, DEADLINE)
            print(f'ok: Hirsel {name} against aioquic')
        except (AssertionError, ConnectionError, TimeoutError) as error:
            failed = True
            print(f'FAILED: Hirsel {name} against aioquic: {type(error).__name__} {str(error)[:2000]}')
    raise SystemExit(failed)


if __name__ == '__main__':
    asyncio.run(main())
