#!/usr/bin/env python3
"""TelU-Guest (Ruijie ePortal) visitor login with invitation code from /etc/telu-guest.code.
Works even when DNS is broken before login. Exit 0 = online/logged in, 1 = failed."""
import warnings; warnings.filterwarnings("ignore")
import os, re, ssl, sys, json, time, socket, struct, random, subprocess, syslog
import urllib.request, urllib.parse, http.cookiejar
CODE_FILE = "/etc/telu-guest.code"
PORTAL_HOST, PORTAL_FALLBACK_IP = "tune.telkomuniversity.ac.id", "192.168.8.3"
OUT = "/var/log/telu-portal"
syslog.openlog("telu-login")
def log(m): syslog.syslog(syslog.LOG_INFO, m); print(m)

def gateway():
    try:
        for l in open("/proc/net/route").read().splitlines()[1:]:
            f = l.split()
            if f[1] == "00000000": return socket.inet_ntoa(struct.pack("<L", int(f[2], 16)))
    except Exception: pass
def dns_query(name, server):
    """Minimal A-record lookup over UDP."""
    tid = random.randint(0, 65535)
    q = struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0) + b"".join(
        bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0" + struct.pack(">HH", 1, 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(3)
    try:
        s.sendto(q, (server, 53)); d = s.recv(2048)
    finally: s.close()
    an = struct.unpack(">H", d[6:8])[0]; i = 12
    while d[i]: i += d[i] + 1
    i += 5
    for _ in range(an):
        i += 2 if d[i] & 0xC0 == 0xC0 else (d.index(b"\0", i) + 1 - i)
        t, _c, _ttl, l = struct.unpack(">HHIH", d[i:i+10]); i += 10
        if t == 1 and l == 4: return socket.inet_ntoa(d[i:i+4])
        i += l
_orig = socket.getaddrinfo
def _gai(host, *a, **k):
    try:
        return _orig(host, *a, **k)
    except socket.gaierror:
        if host != PORTAL_HOST: raise
        ip = None; gw = gateway()
        if gw:
            try: ip = dns_query(host, gw)
            except Exception: ip = None
        ip = ip or PORTAL_FALLBACK_IP
        log(f"DNS failed for {host}, using {ip} (gw {gw})")
        return _orig(ip, *a, **k)
socket.getaddrinfo = _gai

def dump_dns():
    try:
        os.makedirs(OUT, exist_ok=True)
        r = subprocess.run(["resolvectl", "status", "wlan0"], capture_output=True, text=True, timeout=5)
        open(f"{OUT}/dns-{time.strftime('%Y%m%d-%H%M%S')}.txt", "w").write(r.stdout + r.stderr)
    except Exception: pass

ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
ctx.set_ciphers("DEFAULT:@SECLEVEL=0"); ctx.minimum_version = ssl.TLSVersion.TLSv1
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
                                 urllib.request.HTTPSHandler(context=ctx))
op.addheaders = [("User-Agent", "Mozilla/5.0 (X11; Linux aarch64) Chrome/120 Safari/537.36")]
try:
    code = open(CODE_FILE).read().strip()
except OSError:
    log(f"no code in {CODE_FILE}"); sys.exit(1)

body, errs = None, []
for probe in ("http://connectivitycheck.gstatic.com/generate_204", "http://neverssl.com/",
              "http://123.123.123.123/", "http://1.1.1.1/"):
    try:
        r0 = op.open(probe, timeout=8)
        if r0.status == 204:
            log("online (204), no login needed"); sys.exit(0)
        body = r0.read().decode("utf-8", "replace")
        if "/eportal/index.jsp?" in r0.geturl():
            body += f"<script>top.self.location.href='{r0.geturl()}'</script>"
        if "/eportal/" in body or "/eportal/" in r0.geturl(): break
    except Exception as e:
        errs.append(f"{probe.split('/')[2]}: {e!r}"[:120]); body = None
        if "name resolution" in repr(e) and len(errs) == 1: dump_dns()
if body is None:
    log("probe failed: " + " | ".join(errs)); sys.exit(1)
m = re.search(r"location\.href\s*=\s*['\"]([^'\"]*?/eportal/index\.jsp\?[^'\"]+)", body)
if not m:
    log("no portal redirect found (unknown page): " + body[:120].replace("\n", " ")); sys.exit(1)
idx = m.group(1); base = idx.split("/eportal/")[0] + "/eportal/"
query = urllib.parse.urlparse(idx).query
try:
    op.open(idx, timeout=10).read()  # JSESSIONID
    data = ("qrCode=" + urllib.parse.quote(code, safe="") +
            "&queryString=" + urllib.parse.quote(query, safe="-_.!~*'()")).encode()
    req = urllib.request.Request(base + "InterFace.do?method=loginWithQrCode", data=data,
          headers={"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8", "Referer": idx})
    res = op.open(req, timeout=10).read().decode("utf-8", "replace")
except Exception as e:
    log(f"login request failed: {e!r}"); sys.exit(1)
try:
    r = json.loads(res)
except ValueError:
    log("unexpected response: " + res[:200]); sys.exit(1)
log(f"result={r.get('result')} message={r.get('message')!r}")
sys.exit(0 if r.get("result") == "success" else 1)
