#!/usr/bin/env python3
"""Repeatable browser and static-site audit for The Showa House.

Uses only Python's standard library and an installed Google Chrome.
It does not edit public HTML/CSS and never updates baseline screenshots unless
both --approve-baseline and SHOWA_APPROVE_BASELINE=1 are supplied.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlparse
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_ROOT = ROOT / "verification-screenshots"
CURRENT_DIR = OUTPUT_ROOT / "current"
BASELINE_DIR = OUTPUT_ROOT / "baseline"
DIFF_DIR = OUTPUT_ROOT / "diff"
REPORT_JSON = OUTPUT_ROOT / "site-audit-report.json"
REPORT_MD = OUTPUT_ROOT / "site-audit-report.md"
BASELINE_REPORT = BASELINE_DIR / "audit-results.json"
VIEWPORTS = ((390, 844), (768, 1024), (1440, 900))
PAGES = (("home", "/"), ("a-week", "/a-week-in-japan.html"))
AIRBNB_PATH = "/rooms/9668171"


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, _format, *_args):
        pass


class HTMLFacts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.images = []
        self.ids = set()
        self.base = None
        self.title = ""
        self._in_title = False
        self.metas = []
        self.scripts = []

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if data.get("id"):
            self.ids.add(data["id"])
        if tag == "a" and data.get("href"):
            self.links.append(data["href"])
        elif tag == "img" and data.get("src"):
            self.images.append(data["src"])
        elif tag == "source" and data.get("srcset"):
            self.images.extend(part.strip().split()[0] for part in data["srcset"].split(","))
        elif tag == "base" and data.get("href"):
            self.base = data["href"]
        elif tag == "meta":
            self.metas.append(data)
        elif tag == "script":
            self.scripts.append(data)
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


class CDP:
    def __init__(self, ws_url):
        parsed = urlparse(ws_url)
        self.sock = socket.create_connection((parsed.hostname, parsed.port), timeout=15)
        self.sock.settimeout(30)
        self.next_id = 0
        self.events = []
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            f"GET {parsed.path} HTTP/1.1\r\nHost: {parsed.hostname}:{parsed.port}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(request.encode())
        response = b""
        while b"\r\n\r\n" not in response:
            response += self.sock.recv(4096)
        if b" 101 " not in response.split(b"\r\n", 1)[0]:
            raise RuntimeError(response.decode(errors="replace"))

    def _send_frame(self, payload, opcode=1):
        raw = payload if isinstance(payload, bytes) else payload.encode()
        mask = os.urandom(4)
        size = len(raw)
        header = bytearray([0x80 | opcode])
        if size < 126:
            header.append(0x80 | size)
        elif size < 65536:
            header.extend((0x80 | 126,))
            header.extend(struct.pack("!H", size))
        else:
            header.extend((0x80 | 127,))
            header.extend(struct.pack("!Q", size))
        header.extend(mask)
        header.extend(bytes(byte ^ mask[index % 4] for index, byte in enumerate(raw)))
        self.sock.sendall(header)

    def _receive(self):
        first = self.sock.recv(2)
        if len(first) < 2:
            raise EOFError("Chrome DevTools socket closed")
        opcode, size = first[0] & 0x0F, first[1] & 0x7F
        if size == 126:
            size = struct.unpack("!H", self.sock.recv(2))[0]
        elif size == 127:
            size = struct.unpack("!Q", self.sock.recv(8))[0]
        data = bytearray()
        while len(data) < size:
            data.extend(self.sock.recv(size - len(data)))
        if opcode == 9:
            self._send_frame(bytes(data), opcode=10)
            return self._receive()
        return json.loads(data.decode())

    def call(self, method, params=None):
        self.next_id += 1
        call_id = self.next_id
        self._send_frame(json.dumps({"id": call_id, "method": method, "params": params or {}}))
        while True:
            message = self._receive()
            if message.get("id") == call_id:
                if "error" in message:
                    raise RuntimeError(message["error"])
                return message.get("result", {})
            self.events.append(message)

    def evaluate(self, expression, await_promise=False):
        result = self.call(
            "Runtime.evaluate",
            {"expression": expression, "awaitPromise": await_promise, "returnByValue": True},
        )
        if result.get("exceptionDetails"):
            details = result["exceptionDetails"]
            raise RuntimeError(details.get("exception", {}).get("description") or details.get("text") or details)
        return result.get("result", {}).get("value")


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def chrome_path():
    candidates = (
        Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        Path("/usr/bin/google-chrome"),
        Path("/usr/bin/chromium"),
        Path("/usr/bin/chromium-browser"),
    )
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    for name in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    raise RuntimeError("Google Chrome or Chromium was not found")


def wait_json(port, path="/json", timeout=12):
    deadline = time.time() + timeout
    url = f"http://127.0.0.1:{port}{path}"
    while time.time() < deadline:
        try:
            with urlopen(url, timeout=1) as response:
                return json.load(response)
        except Exception:
            time.sleep(0.15)
    raise RuntimeError(f"Chrome DevTools did not start at {url}")


def add_check(case, name, status, detail, category="browser"):
    case["checks"].append({"name": name, "status": status, "detail": detail, "category": category})


def week_thresholds(viewport_width):
    """Keep responsive limits explicit instead of weakening them per failure."""
    return {
        "content_max": min(1120, viewport_width),
        "map_max": min(500, viewport_width),
        "title_min": 36 if viewport_width < 600 else 40,
        "title_max": 44,
    }


def prepare_page(cdp):
    expression = """(async()=>{
      document.querySelectorAll('img').forEach(img=>img.loading='eager');
      for(let y=0;y<document.documentElement.scrollHeight;y+=Math.max(450,innerHeight*.75)){
        scrollTo(0,y); await new Promise(resolve=>setTimeout(resolve,60));
      }
      await Promise.all([...document.images].map(img=>img.complete
        ? img.decode().catch(()=>{})
        : new Promise(resolve=>{img.addEventListener('load',resolve,{once:true});img.addEventListener('error',resolve,{once:true})})));
      scrollTo(0,0); await new Promise(resolve=>setTimeout(resolve,250)); return true;
    })()"""
    cdp.evaluate(expression, await_promise=True)


def capture_full_page(cdp, output):
    metrics = cdp.call("Page.getLayoutMetrics")["cssContentSize"]
    result = cdp.call(
        "Page.captureScreenshot",
        {
            "format": "png",
            "fromSurface": True,
            "captureBeyondViewport": True,
            "clip": {"x": 0, "y": 0, "width": metrics["width"], "height": metrics["height"], "scale": 1},
        },
    )
    output.write_bytes(base64.b64decode(result["data"]))
    return {"width": metrics["width"], "height": metrics["height"]}


def runtime_facts(cdp, page_name):
    page_specific = "" if page_name != "home" else """
      hero:sel('.hero'),night:sel('.night-cta'),
      interior:[...document.querySelectorAll('.house-grid img')].map(box).filter(Boolean),
      floorDialog:!!document.querySelector('.floor-plan-dialog'),
      videoButton:!!document.querySelector('.room-tour-load')
    """
    week_specific = "" if page_name != "a-week" else """
      weekHero:sel('.week-hero'),weekMap:sel('.week-hero__map'),
      weekTitleSize:parseFloat(getComputedStyle(document.querySelector('.week-hero h1')).fontSize)
    """
    expression = f"""(()=>{{
      const box=e=>e?{{left:+e.getBoundingClientRect().left.toFixed(2),width:+e.getBoundingClientRect().width.toFixed(2),height:+e.getBoundingClientRect().height.toFixed(2)}}:null;
      const sel=s=>box(document.querySelector(s));
      const visible=e=>!!(e.offsetWidth||e.offsetHeight||e.getClientRects().length);
      const broken=[...document.images].filter(i=>!i.complete||i.naturalWidth===0).map(i=>i.currentSrc||i.src);
      const distorted=[...document.images].filter(i=>{{if(!i.naturalWidth||!i.naturalHeight)return false;const s=getComputedStyle(i);if(['cover','contain'].includes(s.objectFit))return false;const r=i.getBoundingClientRect();return r.height>0&&Math.abs((r.width/r.height)/(i.naturalWidth/i.naturalHeight)-1)>.04}}).map(i=>i.currentSrc||i.src);
      const clipped=[...document.querySelectorAll('h1,h2,h3,p,a,li,td,th')].filter(e=>visible(e)&&e.scrollWidth>e.clientWidth+2&&['hidden','clip'].includes(getComputedStyle(e).overflowX)).slice(0,20).map(e=>e.tagName+'.'+e.className);
      const airbnb=[...document.querySelectorAll('a[href*="airbnb."]')].map(a=>a.href);
      const menu=document.querySelector('.menu-button');
      const gaConfigured=typeof window.gtag==='function'&&Array.isArray(window.dataLayer)&&window.dataLayer.some(entry=>entry&&entry[0]==='config'&&entry[1]==='G-9S9R03QQG8');
      return {{viewport:{{width:document.documentElement.clientWidth,height:innerHeight}},page:{{width:document.documentElement.scrollWidth,height:document.documentElement.scrollHeight}},broken,distorted,clipped,airbnb,menuVisible:!!menu&&visible(menu),ga4:{{script:[...document.scripts].some(s=>s.src.includes('googletagmanager.com/gtag/js')),config:gaConfigured}}, {page_specific}{week_specific} }};
    }})()"""
    return cdp.evaluate(expression)


def test_menu(cdp):
    return cdp.evaluate("""(()=>{const b=document.querySelector('.menu-button'),n=document.querySelector('.nav-panel');if(!b||!n)return {applicable:false};if(!(b.offsetWidth||b.offsetHeight))return {applicable:false};b.click();const opened=n.classList.contains('open')&&b.getAttribute('aria-expanded')==='true';b.click();const closed=!n.classList.contains('open')&&b.getAttribute('aria-expanded')==='false';return {applicable:true,opened,closed}})()""")


def test_home_interactions(cdp):
    dialog = cdp.evaluate("""(()=>{const o=document.querySelector('.floor-plan-open'),d=document.querySelector('.floor-plan-dialog'),c=document.querySelector('.floor-plan-close');if(!o||!d||!c)return {applicable:false};o.click();const opened=d.open;c.click();return {applicable:true,opened,closed:!d.open}})()""")
    video = cdp.evaluate("""(()=>{const b=document.querySelector('.room-tour-load');if(!b)return {applicable:false};b.click();const f=document.querySelector('.room-tour-player iframe');return {applicable:true,loaded:!!f,src:f?f.src:''}})()""")
    return dialog, video


def browser_case(cdp, base_url, page_name, page_path, width, height):
    case = {"page": page_name, "path": page_path, "viewport": width, "checks": []}
    cdp.events.clear()
    cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": width < 600})
    cdp.call("Page.navigate", {"url": base_url + page_path})
    deadline = time.time() + 10
    while time.time() < deadline:
        if cdp.evaluate("document.readyState") == "complete":
            break
        time.sleep(0.1)
    prepare_page(cdp)
    facts = runtime_facts(cdp, page_name)
    screenshot = CURRENT_DIR / f"{page_name}-{width}.png"
    case["screenshot"] = str(screenshot.relative_to(ROOT))
    case["screenshot_size"] = capture_full_page(cdp, screenshot)

    layout_width = facts["viewport"]["width"]
    overflow = facts["page"]["width"] > layout_width + 1
    add_check(case, "horizontal_scroll", "fail" if overflow else "pass", f"page {facts['page']['width']}px / viewport {facts['viewport']['width']}px")
    add_check(case, "image_loading", "fail" if facts["broken"] else "pass", "broken: " + (", ".join(facts["broken"]) if facts["broken"] else "none"))
    add_check(case, "image_aspect_ratio", "fail" if facts["distorted"] else "pass", "suspect: " + (", ".join(facts["distorted"]) if facts["distorted"] else "none"))
    add_check(case, "text_clipping", "fail" if facts["clipped"] else "pass", "clipped: " + (", ".join(facts["clipped"]) if facts["clipped"] else "none"))
    bad_airbnb = [url for url in facts["airbnb"] if urlparse(url).netloc not in ("www.airbnb.jp", "airbnb.jp") or urlparse(url).path != AIRBNB_PATH]
    add_check(case, "airbnb_links", "fail" if bad_airbnb or not facts["airbnb"] else "pass", f"{len(facts['airbnb'])} link(s); invalid: {bad_airbnb or 'none'}")
    add_check(case, "ga4_tag", "pass" if facts["ga4"]["script"] and facts["ga4"]["config"] else "fail", json.dumps(facts["ga4"]))

    menu = test_menu(cdp)
    if menu["applicable"]:
        add_check(case, "mobile_menu", "pass" if menu["opened"] and menu["closed"] else "fail", json.dumps(menu))
    else:
        add_check(case, "mobile_menu", "manual", "not applicable at this width")

    if page_name == "home":
        hero, night = facts["hero"], facts["night"]
        hero_full = abs(hero["left"]) <= 1 and abs(hero["width"] - layout_width) <= 1
        night_full = abs(night["left"]) <= 1 and abs(night["width"] - layout_width) <= 1
        add_check(case, "hero_full_bleed", "pass" if hero_full else "fail", json.dumps(hero))
        add_check(case, "night_full_bleed", "pass" if night_full else "fail", json.dumps(night))
        interior_ok = all(item["width"] <= layout_width - 24 for item in facts["interior"])
        add_check(case, "interior_photo_margins", "pass" if interior_ok else "fail", f"widths: {[item['width'] for item in facts['interior']]}")
        dialog, video = test_home_interactions(cdp)
        add_check(case, "floor_plan_dialog", "pass" if dialog.get("opened") and dialog.get("closed") else "fail", json.dumps(dialog))
        video_ok = video.get("loaded") and "youtube-nocookie.com/embed/rdedzRemeRs" in video.get("src", "")
        add_check(case, "room_tour_button", "pass" if video_ok else "fail", json.dumps(video))
    else:
        limits = week_thresholds(layout_width)
        content_ok = facts["weekHero"]["width"] <= limits["content_max"] + .5
        map_ok = facts["weekMap"]["width"] <= limits["map_max"] + .5
        title_ok = limits["title_min"] - .5 <= facts["weekTitleSize"] <= limits["title_max"] + .5
        add_check(case, "week_content_width", "pass" if content_ok else "fail", f"actual {facts['weekHero']['width']}px / max {limits['content_max']}px")
        add_check(case, "week_map_width", "pass" if map_ok else "fail", f"actual {facts['weekMap']['width']}px / max {limits['map_max']}px")
        add_check(case, "week_title_size", "pass" if title_ok else "fail", f"actual {facts['weekTitleSize']}px / allowed {limits['title_min']}-{limits['title_max']}px")

    exceptions = [event for event in cdp.events if event.get("method") == "Runtime.exceptionThrown"]
    add_check(case, "javascript_errors", "fail" if exceptions else "pass", f"{len(exceptions)} uncaught exception(s)")
    add_check(case, "visual_layout", "manual", "review the saved full-page screenshot")
    return case


def parse_html(path):
    parser = HTMLFacts()
    parser.feed(path.read_text(encoding="utf-8"))
    return parser


def public_html_files():
    excluded = {"googled8bbbb716a7e9ff1.html", "昭和ハウス ホームページ レビュー.html", "journal/article-template.html"}
    return [path for path in ROOT.rglob("*.html") if path.relative_to(ROOT).as_posix() not in excluded and "verification-screenshots" not in path.parts]


def resolve_local(source, reference, base_href=None):
    if reference.startswith(("mailto:", "tel:", "javascript:", "data:")):
        return None
    parsed = urlparse(reference)
    if parsed.scheme in ("http", "https"):
        if parsed.netloc not in ("theshowahouse.github.io", "www.theshowahouse.github.io"):
            return None
        reference = parsed.path + (("#" + parsed.fragment) if parsed.fragment else "")
    source_url = "https://theshowahouse.github.io/" + source.relative_to(ROOT).as_posix()
    effective_base = urljoin(source_url, base_href) if base_href else source_url
    resolved = urlparse(urljoin(effective_base, reference))
    path = unquote(resolved.path).lstrip("/")
    candidate = ROOT / path
    if not path or resolved.path.endswith("/"):
        candidate = candidate / "index.html"
    return candidate, resolved.fragment


def static_audit():
    files = public_html_files()
    facts = {path: parse_html(path) for path in files}
    broken_links, broken_images, missing_anchors, seo = [], [], [], []
    for path, page in facts.items():
        rel = path.relative_to(ROOT).as_posix()
        for href in page.links:
            resolved = resolve_local(path, href, page.base)
            if not resolved:
                continue
            target, fragment = resolved
            if not target.exists():
                broken_links.append(f"{rel}: {href}")
            elif fragment and target.suffix == ".html":
                target_facts = facts.get(target) or parse_html(target)
                if fragment not in target_facts.ids:
                    missing_anchors.append(f"{rel}: {href}")
        for src in page.images:
            resolved = resolve_local(path, src, page.base)
            if resolved and not resolved[0].exists():
                broken_images.append(f"{rel}: {src}")

        names = {meta.get("name", "").lower(): meta.get("content", "") for meta in page.metas}
        props = {meta.get("property", "").lower(): meta.get("content", "") for meta in page.metas}
        canonical = any(link.lower().startswith("canonical") for link in [])
        text = path.read_text(encoding="utf-8")
        canonical = 'rel="canonical"' in text or "rel='canonical'" in text
        missing = []
        if not page.title.strip(): missing.append("title")
        if not names.get("description"): missing.append("description")
        if not canonical: missing.append("canonical")
        for key in ("og:title", "og:description", "og:url"):
            if not props.get(key): missing.append(key)
        if missing and rel != "404.html":
            seo.append(f"{rel}: {', '.join(missing)}")
    return {
        "html_pages": len(files),
        "broken_internal_links": broken_links,
        "missing_internal_anchors": missing_anchors,
        "broken_image_references": broken_images,
        "seo_missing": seo,
    }


def baseline_status():
    result = []
    for current in sorted(CURRENT_DIR.glob("*.png")):
        baseline = BASELINE_DIR / current.name
        if not baseline.exists():
            status = "baseline_missing"
        else:
            digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
            status = "same" if digest(current) == digest(baseline) else "changed"
        result.append({"file": current.name, "status": status})
    return result


def generate_visual_diffs(cdp, base_url):
    """Create magenta-highlighted PNGs using the already-running Chrome canvas."""
    DIFF_DIR.mkdir(parents=True, exist_ok=True)
    for old_diff in DIFF_DIR.glob("*.png"):
        old_diff.unlink()
    results = []
    for current in sorted(CURRENT_DIR.glob("*.png")):
        baseline = BASELINE_DIR / current.name
        if not baseline.exists():
            results.append({"file": current.name, "status": "baseline_missing", "diff": None})
            continue
        digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        if digest(current) == digest(baseline):
            results.append({"file": current.name, "status": "same", "diff": None})
            continue
        current_url = f"{base_url}/{current.relative_to(ROOT).as_posix()}"
        baseline_url = f"{base_url}/{baseline.relative_to(ROOT).as_posix()}"
        expression = f"""(async()=>{{
          const load=src=>new Promise((resolve,reject)=>{{const image=new Image();image.onload=()=>resolve(image);image.onerror=reject;image.src=src}});
          const [current,baseline]=await Promise.all([load({json.dumps(current_url)}),load({json.dumps(baseline_url)})]);
          const width=Math.max(current.width,baseline.width),height=Math.max(current.height,baseline.height);
          const canvas=document.createElement('canvas');canvas.width=width;canvas.height=height;
          const context=canvas.getContext('2d');context.fillStyle='#fff';context.fillRect(0,0,width,height);context.drawImage(current,0,0);
          const currentPixels=context.getImageData(0,0,width,height);
          const other=document.createElement('canvas');other.width=width;other.height=height;
          const otherContext=other.getContext('2d');otherContext.fillStyle='#fff';otherContext.fillRect(0,0,width,height);otherContext.drawImage(baseline,0,0);
          const baselinePixels=otherContext.getImageData(0,0,width,height);
          let changed=0;
          for(let index=0;index<currentPixels.data.length;index+=4){{
            const delta=Math.max(Math.abs(currentPixels.data[index]-baselinePixels.data[index]),Math.abs(currentPixels.data[index+1]-baselinePixels.data[index+1]),Math.abs(currentPixels.data[index+2]-baselinePixels.data[index+2]));
            if(delta>16){{currentPixels.data[index]=230;currentPixels.data[index+1]=0;currentPixels.data[index+2]=150;currentPixels.data[index+3]=210;changed++;}}
            else{{const grey=Math.round((currentPixels.data[index]+currentPixels.data[index+1]+currentPixels.data[index+2])/3);currentPixels.data[index]=grey;currentPixels.data[index+1]=grey;currentPixels.data[index+2]=grey;currentPixels.data[index+3]=90;}}
          }}
          context.putImageData(currentPixels,0,0);
          return {{data:canvas.toDataURL('image/png'),changed,total:width*height,width,height}};
        }})()"""
        result = cdp.evaluate(expression, await_promise=True)
        diff_path = DIFF_DIR / current.name
        diff_path.write_bytes(base64.b64decode(result["data"].split(",", 1)[1]))
        results.append({
            "file": current.name,
            "status": "changed",
            "diff": str(diff_path.relative_to(ROOT)),
            "changed_pixels": result["changed"],
            "total_pixels": result["total"],
        })
    return results


def check_key(page, viewport, name):
    return f"browser:{page}:{viewport}:{name}"


def result_index(report):
    index = {}
    for case in report.get("browser_cases", []):
        for check in case.get("checks", []):
            index[check_key(case["page"], case["viewport"], check["name"])] = check["status"]
    for name, values in report.get("static", {}).items():
        if name == "html_pages":
            continue
        index[f"static:{name}"] = "fail" if values else "pass"
    return index


def classify_against_baseline(report):
    if not BASELINE_REPORT.exists():
        return {"status": "baseline_missing", "pre_existing": [], "regressions": [], "resolved": []}
    baseline = json.loads(BASELINE_REPORT.read_text(encoding="utf-8"))
    before, now = result_index(baseline), result_index(report)
    pre_existing, regressions, resolved = [], [], []
    for key, status in sorted(now.items()):
        previous = before.get(key)
        if status == "fail" and previous == "fail":
            pre_existing.append(key)
        elif status == "fail" and previous != "fail":
            regressions.append(key)
        elif status != "fail" and previous == "fail":
            resolved.append(key)
    return {"status": "compared", "pre_existing": pre_existing, "regressions": regressions, "resolved": resolved}


def write_report(report):
    REPORT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = ["# The Showa House Site Audit", "", f"Generated: {time.strftime('%Y-%m-%d %H:%M:%S')}", ""]
    counts = {"pass": 0, "fail": 0, "manual": 0}
    for case in report["browser_cases"]:
        lines += [f"## {case['page']} — {case['viewport']}px", "", f"Screenshot: `{case['screenshot']}`", "", "| Result | Check | Detail |", "|---|---|---|"]
        for check in case["checks"]:
            counts[check["status"]] += 1
            lines.append(f"| {check['status'].upper()} | {check['name']} | {check['detail'].replace('|', '/')} |")
        lines.append("")
    static = report["static"]
    lines += ["## Static audit", "", f"HTML pages checked: {static['html_pages']}", ""]
    lines += ["| Result | Check | Count |", "|---|---|---:|"]
    for key in ("broken_internal_links", "missing_internal_anchors", "broken_image_references", "seo_missing"):
        status = "fail" if static[key] else "pass"
        counts[status] += 1
        lines.append(f"| {status.upper()} | {key} | {len(static[key])} |")
    lines.append("")
    for key in ("broken_internal_links", "missing_internal_anchors", "broken_image_references", "seo_missing"):
        values = static[key]
        lines.append(f"### {key}")
        lines.append("")
        lines.extend(f"- {value}" for value in values) if values else lines.append("- None")
        lines.append("")
    lines += ["## Baseline comparison", "", "No baseline is approved automatically.", ""]
    for item in report["baseline"]:
        suffix = f" — diff: `{item['diff']}`" if item.get("diff") else ""
        if item.get("changed_pixels") is not None:
            percent = item["changed_pixels"] / item["total_pixels"] * 100
            suffix += f" ({percent:.2f}% highlighted)"
        lines.append(f"- {item['file']}: {item['status']}{suffix}")
    history = report["history"]
    lines += ["", "## Failure history", ""]
    if history["status"] == "baseline_missing":
        lines.append("- No approved baseline audit result; failures cannot yet be classified as pre-existing or regressions.")
    else:
        lines.append(f"- Pre-existing failures: {len(history['pre_existing'])}")
        lines.extend(f"  - {item}" for item in history["pre_existing"])
        lines.append(f"- New regressions: {len(history['regressions'])}")
        lines.extend(f"  - {item}" for item in history["regressions"])
        lines.append(f"- Resolved failures: {len(history['resolved'])}")
        lines.extend(f"  - {item}" for item in history["resolved"])
    lines += ["", f"Summary: PASS {counts['pass']} / FAIL {counts['fail']} / MANUAL {counts['manual']}", ""]
    REPORT_MD.write_text("\n".join(lines), encoding="utf-8")
    return counts


def approve_baseline():
    if os.environ.get("SHOWA_APPROVE_BASELINE") != "1":
        raise RuntimeError("Baseline update requires SHOWA_APPROVE_BASELINE=1 and owner approval")
    if not REPORT_JSON.exists():
        raise RuntimeError("Run the audit before approving a baseline")
    BASELINE_DIR.mkdir(parents=True, exist_ok=True)
    for screenshot in CURRENT_DIR.glob("*.png"):
        shutil.copy2(screenshot, BASELINE_DIR / screenshot.name)
    report = json.loads(REPORT_JSON.read_text(encoding="utf-8"))
    BASELINE_REPORT.write_text(json.dumps({"browser_cases": report.get("browser_cases", []), "static": report.get("static", {})}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--approve-baseline", action="store_true", help="Copy current screenshots to baseline; owner approval required")
    args = parser.parse_args()
    CURRENT_DIR.mkdir(parents=True, exist_ok=True)
    if args.approve_baseline:
        approve_baseline()
        print(f"Baseline updated in {BASELINE_DIR}")
        return 0

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), lambda *a, **k: QuietHandler(*a, directory=str(ROOT), **k))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    chrome_port = free_port()
    profile = Path("/tmp/showa-site-audit-profile")
    shutil.rmtree(profile, ignore_errors=True)
    chrome_log = open("/tmp/showa-site-audit-chrome.log", "w")
    chrome = subprocess.Popen(
        [chrome_path(), "--headless=new", "--disable-gpu", "--no-sandbox", f"--remote-debugging-port={chrome_port}", "--remote-allow-origins=*", f"--user-data-dir={profile}", "--window-size=1440,900", f"http://127.0.0.1:{server.server_port}/"],
        stdout=chrome_log,
        stderr=chrome_log,
    )
    try:
        targets = wait_json(chrome_port)
        ws = next(target["webSocketDebuggerUrl"] for target in targets if target["type"] == "page")
        cdp = CDP(ws)
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        base_url = f"http://127.0.0.1:{server.server_port}"
        cases = [browser_case(cdp, base_url, name, path, width, height) for name, path in PAGES for width, height in VIEWPORTS]
        report = {"browser_cases": cases, "static": static_audit()}
        report["baseline"] = generate_visual_diffs(cdp, base_url)
        report["history"] = classify_against_baseline(report)
        counts = write_report(report)
        print(f"Audit complete: PASS {counts['pass']} / FAIL {counts['fail']} / MANUAL {counts['manual']}")
        print(f"Report: {REPORT_MD.relative_to(ROOT)}")
        return 1 if counts["fail"] else 0
    finally:
        chrome.terminate()
        try: chrome.wait(timeout=5)
        except subprocess.TimeoutExpired: chrome.kill()
        chrome_log.close()
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    sys.exit(main())
