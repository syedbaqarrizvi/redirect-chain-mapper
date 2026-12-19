#!/usr/bin/env python3
"""Redirect chain mapper.

Follows every redirect hop by hop for a list of URLs, flags chains, loops,
temporary redirects and broken destinations, and writes a one-hop fix list
that developers can turn straight into redirect rules.

    python redirect_mapper.py https://example.com/old-page
    python redirect_mapper.py --input urls.txt --output report.csv
    python redirect_mapper.py --sitemap https://example.com/sitemap.xml

https://github.com/syedbaqarrizvi/redirect-chain-mapper
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from urllib.parse import urljoin, urlsplit

import requests

__version__ = "1.0.0"

USER_AGENT = (
    "Mozilla/5.0 (compatible; RedirectChainMapper/%s; "
    "+https://baqarrizvi.net/tools/redirect-chain-checker/)" % __version__
)
REDIRECT_CODES = {301, 302, 303, 307, 308}
PERMANENT_CODES = {301, 308}


@dataclass
class Hop:
    url: str
    status: int | None
    location: str | None = None


@dataclass
class Result:
    source: str
    hops: list[Hop] = field(default_factory=list)
    final_url: str | None = None
    final_status: int | None = None
    redirects: int = 0
    issues: list[str] = field(default_factory=list)
    fix: str | None = None
    error: str | None = None

    @property
    def chain(self) -> str:
        parts = []
        for hop in self.hops:
            parts.append(f"{hop.url} [{hop.status if hop.status is not None else 'ERR'}]")
        return " -> ".join(parts)


def _fetch(session: requests.Session, url: str, timeout: float, retries: int = 1) -> requests.Response:
    """HEAD first (cheap); fall back to GET when a server rejects HEAD.

    Connection errors and timeouts are retried once, so a single network
    blip is not reported as an unreachable URL.
    """
    for attempt in range(retries + 1):
        try:
            return _fetch_once(session, url, timeout)
        except (requests.ConnectionError, requests.Timeout):
            if attempt == retries:
                raise
    raise AssertionError("unreachable")


def _fetch_once(session: requests.Session, url: str, timeout: float) -> requests.Response:
    resp = session.head(url, allow_redirects=False, timeout=timeout)
    if resp.status_code in (403, 405, 501) or (
        resp.status_code >= 400 and resp.status_code not in (404, 410)
    ):
        resp = session.get(url, allow_redirects=False, timeout=timeout, stream=True)
        resp.close()
    return resp


def trace(url: str, session: requests.Session | None = None,
          max_hops: int = 10, timeout: float = 10.0) -> Result:
    """Follow redirects from ``url`` one hop at a time and diagnose the chain."""
    session = session or new_session()
    result = Result(source=url)
    seen: set[str] = set()
    current = url

    for _ in range(max_hops + 1):
        if current in seen:
            result.hops.append(Hop(current, None))
            result.issues.append("loop")
            result.error = "Redirect loop"
            break
        seen.add(current)
        try:
            resp = _fetch(session, current, timeout)
        except requests.RequestException as exc:
            result.hops.append(Hop(current, None))
            result.error = type(exc).__name__
            result.issues.append("unreachable")
            break

        location = resp.headers.get("Location")
        hop = Hop(current, resp.status_code, location)
        result.hops.append(hop)

        if resp.status_code in REDIRECT_CODES and location:
            result.redirects += 1
            if resp.status_code not in PERMANENT_CODES and "temporary" not in result.issues:
                result.issues.append("temporary")
            nxt = urljoin(current, location)
            if urlsplit(current).scheme == "https" and urlsplit(nxt).scheme == "http":
                if "https-to-http" not in result.issues:
                    result.issues.append("https-to-http")
            current = nxt
            continue

        result.final_url = current
        result.final_status = resp.status_code
        break
    else:
        result.issues.append("too-many-hops")
        result.error = f"More than {max_hops} redirects"

    if result.redirects > 1:
        result.issues.insert(0, "chain")
    if result.final_status is not None and result.final_status >= 400:
        result.issues.append(f"broken-destination-{result.final_status}")
    if result.redirects and result.final_status is not None and result.final_status < 400:
        if result.redirects > 1 or "temporary" in result.issues:
            result.fix = f"301 {url} -> {result.final_url}"
    return result


def new_session(user_agent: str = USER_AGENT) -> requests.Session:
    session = requests.Session()
    session.headers["User-Agent"] = user_agent
    return session


def urls_from_sitemap(sitemap_url: str, session: requests.Session,
                      timeout: float = 15.0, _depth: int = 0) -> list[str]:
    """Read a sitemap or sitemap index (one level of nesting is followed)."""
    resp = session.get(sitemap_url, timeout=timeout)
    resp.raise_for_status()
    root = ET.fromstring(resp.content)
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    if root.tag.endswith("sitemapindex") and _depth == 0:
        urls: list[str] = []
        for loc in root.findall("sm:sitemap/sm:loc", ns):
            urls += urls_from_sitemap(loc.text.strip(), session, timeout, _depth + 1)
        return urls
    return [loc.text.strip() for loc in root.findall("sm:url/sm:loc", ns) if loc.text]


def run(urls: list[str], workers: int = 8, max_hops: int = 10,
        timeout: float = 10.0) -> list[Result]:
    session = new_session()
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return list(pool.map(lambda u: trace(u, session, max_hops, timeout), urls))


def write_csv(results: list[Result], fh) -> None:
    writer = csv.writer(fh)
    writer.writerow(["source", "redirects", "final_url", "final_status",
                     "issues", "fix", "chain"])
    for r in results:
        writer.writerow([r.source, r.redirects, r.final_url or "", r.final_status or "",
                         ";".join(r.issues), r.fix or "", r.chain])


def write_json(results: list[Result], fh) -> None:
    data = []
    for r in results:
        item = asdict(r)
        item["chain"] = r.chain
        data.append(item)
    json.dump(data, fh, indent=2)


def summary(results: list[Result]) -> str:
    def count(tag: str) -> int:
        return sum(1 for r in results if any(i.startswith(tag) for i in r.issues))
    lines = [
        f"Checked {len(results)} URLs",
        f"  redirect chains (2+ hops): {count('chain')}",
        f"  temporary redirects (302/303/307): {count('temporary')}",
        f"  loops: {count('loop')}",
        f"  broken destinations: {count('broken-destination')}",
        f"  unreachable: {count('unreachable')}",
        f"  fixes suggested: {sum(1 for r in results if r.fix)}",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Trace redirect chains and export a one-hop fix list.")
    p.add_argument("urls", nargs="*", help="URLs to check")
    p.add_argument("-i", "--input", help="text file with one URL per line")
    p.add_argument("-s", "--sitemap", help="sitemap or sitemap index URL")
    p.add_argument("-o", "--output", help="write results to this .csv or .json file")
    p.add_argument("--max-hops", type=int, default=10)
    p.add_argument("--timeout", type=float, default=10.0)
    p.add_argument("--workers", type=int, default=8, help="parallel requests (default 8)")
    p.add_argument("--only-issues", action="store_true", help="only output URLs with issues")
    p.add_argument("--version", action="version", version=__version__)
    args = p.parse_args(argv)

    urls = list(args.urls)
    if args.input:
        with open(args.input, encoding="utf-8") as fh:
            urls += [line.strip() for line in fh if line.strip() and not line.startswith("#")]
    if args.sitemap:
        urls += urls_from_sitemap(args.sitemap, new_session())
    urls = list(dict.fromkeys(urls))
    if not urls:
        p.error("give at least one URL, --input or --sitemap")

    results = run(urls, args.workers, args.max_hops, args.timeout)
    if args.only_issues:
        results = [r for r in results if r.issues]

    if args.output:
        with open(args.output, "w", newline="", encoding="utf-8") as fh:
            (write_json if args.output.lower().endswith(".json") else write_csv)(results, fh)
        print(f"Saved {len(results)} rows to {args.output}", file=sys.stderr)
    else:
        write_csv(results, sys.stdout)
    print(summary(results), file=sys.stderr)
    return 1 if any(r.issues for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
