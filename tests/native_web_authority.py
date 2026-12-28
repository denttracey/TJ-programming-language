#!/usr/bin/env python3
"""Strict regression for loopback Host authority and targeted session cookies.

Imported from the reviewer-provided fixture; former gaps must now pass. The
local server rejects foreign authorities before dispatch (including streams).
Unrelated cookies must not disrupt a valid session; duplicate or malformed
session cookies must never authenticate. --strict keeps failure mandatory.
"""
import argparse, re, socket, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from native_web import build                     # also chdirs to the repo root
from native_web_extended import Server

SERVER = '''import "lib/web"
import "lib/http"
import "lib/tcp"
import "lib/web_features"
import "lib/sse"
import "lib/ws"
fn root(request: http::Request) -> http::Response:
    return http::text(200,"root")
fn login(store: webfeatures::Sessions, request: http::Request) -> http::Response:
    let session = webfeatures::createSession(store,"alice",600)
    let response = http::text(200,"logged in")
    webfeatures::setSessionCookie(response,session,false)
    return response
fn whoami(store: webfeatures::Sessions, request: http::Request) -> http::Response:
    match webfeatures::sessionFromRequest(store,request,"tj_session"):
        Option[webfeatures::Session].Some(session):
            return http::text(200,"user:"+session.principal)
        None:
            return http::text(403,"anonymous")
fn events(stream: tcp::Stream, reader: http::Reader, request: http::Request):
    if sse::start(stream,request,tcp::deadline(3000)):
        sse::event(stream,"status","1","secret-stream",tcp::deadline(3000))
        sse::finish(stream,tcp::deadline(3000))
fn socketRoute(stream: tcp::Stream, reader: http::Reader, request: http::Request):
    if ws::upgrade(stream,request,"",tcp::deadline(3000)):
        ws::sendClose(stream,1000,tcp::deadline(3000))
fn main():
    let port = toInt(arg(0))
    let store = webfeatures::sessions(64)
    let router = web::router()
    web::add(router,"GET","/",fnref[http::Request,http::Response](root))
    web::add(router,"POST","/login",bind[webfeatures::Sessions,http::Request,http::Response](login,store))
    web::add(router,"GET","/whoami",bind[webfeatures::Sessions,http::Request,http::Response](whoami,store))
    web::addStream(router,"/events",fnref[tcp::Stream,http::Reader,http::Request,void](events))
    web::useFilter(router,fnref[http::Request,http::Response,http::Response](webfeatures::securityHeaders))
    web::addStream(router,"/socket",fnref[tcp::Stream,http::Reader,http::Request,void](socketRoute))
    #HOSTGUARD
    let listener = tcp::listenLocal(port)
    try:
        println("Listening on 127.0.0.1:",listener.port)
        web::serve(listener,router,0,8,3000,100)
    finally:
        tcp::closeListener(listener)
'''

LEAK_MARKERS = (b'root', b'secret-stream', b'user:alice', b'logged in')
TESTS = []

def test(gap=False, probe=False):
    def register(fn):
        TESTS.append((fn.__name__, gap, probe, fn))
        return fn
    return register

def exchange(server, payload, timeout=8):
    """Send raw bytes, read until close. Returns (status|None, headers, body)."""
    with socket.create_connection(('127.0.0.1', server.port), timeout=timeout) as s:
        s.settimeout(timeout)
        s.sendall(payload)
        data = bytearray()
        while True:
            try:
                part = s.recv(65536)
            except ConnectionResetError:
                break
            if not part:
                break
            data += part
    if not data:
        return None, {}, b''
    head, _, body = bytes(data).partition(b'\r\n\r\n')
    lines = head.split(b'\r\n')
    status = int(lines[0].split()[1])
    headers = {}
    for line in lines[1:]:
        if b':' in line:
            k, v = line.split(b':', 1)
            headers[k.strip().lower()] = v.strip()
    return status, headers, body

class Ctx:
    def __init__(self, server):
        self.server = server
        self.port = server.port
    def fill(self, text):
        return text.replace('{p}', str(self.port)).replace('{q}', str(self.port + 1))
    def req(self, path='/', method='GET', host='127.0.0.1:{p}', headers=(), body=b'', version='1.1'):
        out = bytearray(('%s %s HTTP/%s\r\n' % (method, path, version)).encode())
        if host is not None:
            out += ('Host: %s\r\n' % self.fill(host)).encode()
        out += b'Connection: close\r\n'
        if method == 'POST':
            out += b'Content-Length: %d\r\n' % len(body)
        for k, v in headers:
            out += (k.encode() if isinstance(k, str) else k) + b': ' + (v.encode('latin-1') if isinstance(v, str) else v) + b'\r\n'
        out += b'\r\n' + body
        return exchange(self.server, bytes(out))
    def login(self):
        status, headers, _ = self.req('/login', 'POST', host='localhost')
        assert status == 200, ('login failed', status)
        cookie = headers.get(b'set-cookie', b'').decode()
        m = re.match(r'tj_session=([^;]+)', cookie)
        assert m, ('no session cookie', cookie)
        return m.group(1)
    def whoami(self, cookie_header):
        return self.req('/whoami', headers=[('Cookie', cookie_header)])

def is_rejection(res):
    status, _, body = res
    return status in (None, 400, 403, 421) and not any(m in body for m in LEAK_MARKERS)

def served_session(res):
    return res[0] == 200 and res[2] == b'user:alice'

# ------------------------------------------------------------------ Host header
FOREIGN_HOSTS = ('evil.example:{p}', 'evil.example', '127.0.0.1.evil.example:{p}',
                 'localhost.evil.example:{p}', '127.0.0.1@evil.example', 'evil.example:{p}@127.0.0.1')

@test()
def host_allows_loopback_names(c):
    # 'localhost' without a port is what the existing test helpers send; keep accepting it.
    for host in ('127.0.0.1:{p}', 'localhost:{p}', 'LOCALHOST:{p}', 'Localhost', '127.0.0.1'):
        status, _, body = c.req(host=host)
        assert status == 200 and body == b'root', (host, status, body[:60])

@test()
def host_http10_without_host_still_works(c):
    status, _, body = c.req(host=None, version='1.0')
    assert status == 200 and body == b'root', (status, body[:60])

@test()
def host_duplicate_header_rejected(c):
    raw = c.fill('GET / HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nHost: 127.0.0.1:{p}\r\nConnection: close\r\n\r\n').encode()
    status, _, body = exchange(c.server, raw)
    assert status in (None, 400) and b'root' not in body, (status, body[:60])

@test()
def host_rejection_leaves_server_healthy(c):
    c.req(host='evil.example:{p}')
    status, _, body = c.req()
    assert status == 200 and body == b'root', (status, body[:60])

@test()
def host_rejects_foreign_names(c):
    for host in FOREIGN_HOSTS:
        res = c.req(host=host)
        assert is_rejection(res), ('served foreign Host', host, res[0], res[2][:60])

@test()
def host_rejected_on_every_route(c):
    sid = c.login()
    for method, path in (('GET', '/'), ('GET', '/whoami'), ('GET', '/nope'), ('GET', '/events'), ('POST', '/login')):
        res = c.req(path, method, host='evil.example:{p}', headers=[('Cookie', 'tj_session=' + sid)])
        assert is_rejection(res), ('route reachable with foreign Host', method, path, res[0], res[2][:60])

@test()
def host_rebinding_scenario_cannot_read_session_data(c):
    sid = c.login()
    res = c.req('/whoami', host='evil.example:{p}',
                headers=[('Cookie', 'tj_session=' + sid), ('Origin', 'http://evil.example:' + str(c.port))])
    assert not served_session(res) and is_rejection(res), (res[0], res[2][:60])

@test()
def host_wrong_port(c):
    status, _, body = c.req(host='127.0.0.1:{q}')
    assert status == 400, status
    return 'status %s' % status

@test()
def host_ipv6_loopback(c):
    status, _, body = c.req(host='[::1]:{p}')
    assert status == 400, status
    return 'status %s' % status

@test()
def host_rejected_before_websocket_upgrade(c):
    def request(host):
        return exchange(c.server, ('GET /socket HTTP/1.1\r\nHost: '+c.fill(host)+'\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n').encode())
    assert request('localhost:{p}')[0] == 101
    assert is_rejection(request('evil.example:{p}'))

@test()
def host_checked_on_every_pipelined_request(c):
    raw = c.fill('GET / HTTP/1.1\r\nHost: localhost:{p}\r\n\r\nGET /events HTTP/1.1\r\nHost: evil.example:{p}\r\nConnection: close\r\n\r\n').encode()
    status, _, body = exchange(c.server, raw)
    assert status == 200 and b'HTTP/1.1 400' in body and b'secret-stream' not in body, (status,body)

# ------------------------------------------------------------------ cookies
JUNK = ('analytics={"a":1}', 'pref=a,b', 'q="quoted value"', 'x=a b', '=novalue', 'bad name=1', 'flag')

@test()
def cookie_session_baseline(c):
    sid = c.login()
    res = c.whoami('tj_session=' + sid)
    assert served_session(res), (res[0], res[2][:60])

@test()
def cookie_session_flags(c):
    status, headers, _ = c.req('/login', 'POST', host='localhost')
    flags = headers.get(b'set-cookie', b'').lower()
    assert b'httponly' in flags and b'samesite=' in flags, flags

@test()
def cookie_missing_or_unknown_is_anonymous(c):
    assert c.req('/whoami')[0] == 403
    assert c.whoami('tj_session=0000000000000000000000000000000000000000000000000000000000000000')[0] == 403

@test()
def cookie_unrelated_valid_cookie_is_fine(c):
    sid = c.login()
    assert served_session(c.whoami('theme=dark; tj_session=%s; lang=en' % sid))

@test()
def cookie_oversized_header_is_clean_400(c):
    status, _, _ = c.whoami('tj_session=x; pad=' + 'a' * 20000)
    assert status in (None, 400, 431), status

@test()
def cookie_duplicate_session_cookie_never_authenticates(c):
    first, second = c.login(), c.login()
    for header in ('tj_session=%s; tj_session=%s' % (first, second), 'tj_session=%s; tj_session=%s' % (second, first)):
        res = c.whoami(header)
        assert not served_session(res) and res[0] in (None, 400, 403), ('cookie tossing accepted', header[:40], res[0], res[2][:40])

@test()
def cookie_server_survives_junk(c):
    for junk in JUNK:
        c.whoami(junk)
    assert c.req()[0] == 200

@test()
def cookie_foreign_junk_does_not_break_session(c):
    sid = c.login()
    for junk in JUNK:
        for header in ('tj_session=%s; %s' % (sid, junk), '%s; tj_session=%s' % (junk, sid)):
            res = c.whoami(header)
            assert served_session(res), ('junk cookie broke session lookup', junk, res[0], res[2][:60])

@test()
def cookie_many_foreign_cookies(c):
    sid = c.login()
    header = '; '.join('a%d=%d' % (i, i) for i in range(70)) + '; tj_session=' + sid
    res = c.whoami(header)
    assert served_session(res), ('more than 64 cookies broke session lookup', res[0], res[2][:60])

@test()
def cookie_duplicate_unrelated_names(c):
    sid = c.login()
    res = c.whoami('x=1; x=2; tj_session=' + sid)
    assert served_session(res), ('duplicate unrelated cookie broke session lookup', res[0], res[2][:60])

@test()
def cookie_malformed_session_value_is_not_a_500(c):
    for value in ('"abc"', 'a,b', 'a b', ''):
        res = c.whoami('tj_session=' + value)
        assert res[0] in (None, 400, 403), ('malformed session cookie -> %s' % res[0], value)

@test(probe=True)
def cookie_non_ascii_foreign_value(c):
    sid = c.login()
    res = c.req('/whoami', headers=[('Cookie', b'tj_session=' + sid.encode() + b'; name=caf\xc3\xa9')])
    assert res[0] is None or res[0] < 500, res[0]
    return 'status %s (%s)' % (res[0], 'session served' if served_session(res) else 'not served')

@test()
def cookie_same_value_twice_for_session(c):
    sid = c.login()
    res = c.whoami('tj_session=%s; tj_session=%s' % (sid, sid))
    assert res[0] in (None,400,403) and not served_session(res), res[0]

@test()
def cookie_malformed_target_never_authenticates(c):
    sid = c.login()
    for header in ('tj_session ='+sid, 'tj_session='+sid+'; tj_session', 'tj_session='+sid+'; tj_session =x'):
        assert c.whoami(header)[0] in (None,400,403)

# ------------------------------------------------------------------ runner
def run_compiler(compiler, args, results):
    name = Path(compiler).name
    with tempfile.TemporaryDirectory(prefix='tj-web-hardening-') as t:
        temp = Path(t)
        source = temp / 'hardening_server.tj'
        guard = ('    ' + args.host_guard) if args.host_guard else '    # default-on Host guard expected'
        source.write_text(SERVER.replace('    #HOSTGUARD', guard))
        exe = temp / 'server'
        build(compiler, str(source), exe, args.profile)
        for tname, gap, probe, fn in TESTS:
            if args.only and not re.search(args.only, tname):
                continue
            outcome, detail = 'pass', ''
            try:
                with Server(exe) as server:
                    detail = fn(Ctx(server)) or ''
            except AssertionError as error:
                outcome, detail = 'fail', str(error)[:240]
            except Exception as error:
                outcome, detail = 'fail', '%s: %s' % (type(error).__name__, str(error)[:200])
            results.append((name, tname, gap, probe, outcome, detail))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('compilers', nargs='*', default=['./tjc', './tjc-stage2-rebuilt'])
    ap.add_argument('--strict', action='store_true', help='treat remaining gaps as failures')
    ap.add_argument('--host-guard', default='', help='TJ statement that enables the Host guard (if opt-in)')
    ap.add_argument('--profile', default='-O3')
    ap.add_argument('--only', help='regex selecting test names')
    args = ap.parse_args()
    results = []
    for compiler in args.compilers:
        print(compiler, flush=True)
        run_compiler(compiler, args, results)
    failed = fixed = gaps = 0
    for name, tname, gap, probe, outcome, detail in results:
        if probe:
            label = 'PROBE ' if outcome == 'pass' else 'FAIL  '
            failed += outcome != 'pass'
        elif gap and outcome == 'fail':
            label = 'FAIL  ' if args.strict else 'GAP   '
            failed += args.strict
            gaps += 1
        elif gap and outcome == 'pass':
            label = 'FIXED '
            fixed += 1
        else:
            label = 'ok    ' if outcome == 'pass' else 'FAIL  '
            failed += outcome != 'pass'
        if label.strip() != 'ok':
            print('%s %-14s %-52s %s' % (label, name, tname, detail))
    total = len(results)
    print('%d results: %d failures, %d known gaps, %d fixed (remove the gap marker)' % (total, failed, gaps, fixed))
    sys.exit(1 if failed or (fixed and not args.strict) else 0)

if __name__ == '__main__':
    main()
