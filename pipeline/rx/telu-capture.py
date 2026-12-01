#!/usr/bin/env python3
"""Capture captive-portal pages (TelU-Guest) for analysis. Follows HTTP + meta/JS redirects."""
import warnings; warnings.filterwarnings("ignore")
import os, re, time, json, urllib.request, http.cookiejar, html.parser
OUT = "/var/log/telu-portal"; os.makedirs(OUT, exist_ok=True)
ts = time.strftime("%Y%m%d-%H%M%S")
cj = http.cookiejar.CookieJar()
import ssl; ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE; ctx.set_ciphers("DEFAULT:@SECLEVEL=0"); ctx.minimum_version = ssl.TLSVersion.TLSv1
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj), urllib.request.HTTPSHandler(context=ctx))
op.addheaders = [("User-Agent", "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 Chrome/120 Safari/537.36")]

class Forms(html.parser.HTMLParser):
    def __init__(s): super().__init__(); s.forms=[]; s.cur=None
    def handle_starttag(s, t, a):
        a = dict(a)
        if t == "form": s.cur = {"attrs": a, "fields": []}; s.forms.append(s.cur)
        elif t in ("input","select","textarea","button") and s.cur is not None: s.cur["fields"].append({"tag": t, **a})
    def handle_endtag(s, t):
        if t == "form": s.cur = None

log = []; url = "http://neverssl.com/"
for step in range(5):
    try:
        r = op.open(url, timeout=10); body = r.read().decode("utf-8", "replace"); final = r.geturl(); code = r.status
    except Exception as e:
        log.append({"step": step, "url": url, "error": repr(e)}); break
    fn = f"{OUT}/{ts}-step{step}.html"; open(fn, "w").write(body)
    f = Forms(); f.feed(body)
    log.append({"step": step, "req": url, "final": final, "code": code, "file": fn, "forms": f.forms})
    m = re.search(r'http-equiv=["\']?refresh["\']?[^>]*url=([^"\'>]+)', body, re.I) or \
        re.search(r'location(?:\.href)?\s*=\s*["\']([^"\']+)', body)
    if "/eportal/" in final:
        # save same-origin scripts + Ruijie pageInfo
        for src in set(re.findall(r'<(?:script|iframe|frame)[^>]+src=["\']([^"\']+)', body, re.I)):
            u = urllib.parse.urljoin(final, src)
            if urllib.parse.urlparse(u).netloc != urllib.parse.urlparse(final).netloc: continue
            try:
                js = op.open(u, timeout=10).read().decode("utf-8","replace")
                open(f"{OUT}/{ts}-js-{os.path.basename(urllib.parse.urlparse(u).path)}", "w").write(js)
            except Exception as e: log.append({"js": u, "error": repr(e)})
        # visitor page + one level of linked .jsp, with their scripts
        def grab(u, tag):
            try:
                b = op.open(u, timeout=10).read().decode("utf-8","replace")
            except Exception as e:
                log.append({"grab": u, "error": repr(e)}); return ""
            open(f"{OUT}/{ts}-{tag}.html", "w").write(b)
            for src in set(re.findall(r'<(?:script|iframe|frame)[^>]+src=["\']([^"\']+)', b, re.I)):
                su = urllib.parse.urljoin(u, src)
                if urllib.parse.urlparse(su).netloc != urllib.parse.urlparse(final).netloc: continue
                try: open(f"{OUT}/{ts}-js-{tag}-{os.path.basename(urllib.parse.urlparse(su).path)}", "w").write(op.open(su, timeout=10).read().decode("utf-8","replace"))
                except Exception as e: log.append({"js": su, "error": repr(e)})
            return b
        vu = urllib.parse.urljoin(final, "/eportal/module/style_guest_register.jsp?indexUrl=" + final)
        vb = grab(vu, "visitor")
        seen = set()
        for n, link in enumerate(sorted(set(re.findall(r'["\']([^"\']*\.jsp[^"\']*)["\']', vb)))[:15]):
            lu = urllib.parse.urljoin(vu, link)
            if lu in seen or urllib.parse.urlparse(lu).netloc != urllib.parse.urlparse(final).netloc: continue
            seen.add(lu); grab(lu, f"sub{n}")
        log.append({"visitor_links": sorted(seen)})
        q = urllib.parse.urlparse(final).query
        base = final.split("/eportal/")[0] + "/eportal/InterFace.do?method="
        for meth in ("pageInfo", "getOnlineUserInfo"):
            try:
                d = urllib.parse.urlencode({"queryString": urllib.parse.quote(q)}).encode()
                res = op.open(base + meth, data=d, timeout=10).read().decode("utf-8","replace")
                open(f"{OUT}/{ts}-api-{meth}.json", "w").write(res)
            except Exception as e: log.append({"api": meth, "error": repr(e)})
        break
    if not m: break
    url = urllib.parse.urljoin(final, m.group(1).strip())
json.dump({"ts": ts, "steps": log, "cookies": [c.name for c in cj]}, open(f"{OUT}/{ts}-summary.json", "w"), indent=1)
# keep last 30 files
fs = sorted(os.listdir(OUT)); [os.remove(f"{OUT}/{x}") for x in fs[:-80]]
