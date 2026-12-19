# Redirect Chain Mapper

**A free Python script that finds redirect chains, redirect loops, temporary (302) redirects and broken redirect destinations, then gives you a one-hop fix list.**

Use it before and after a site migration, after changing your URL structure, or as part of a technical SEO audit. Every redirect is followed one hop at a time, so you see the full path a URL takes, not just where it ends up.

**Try it in your browser first:** [Redirect Chain Checker on baqarrizvi.net](https://baqarrizvi.net/tools/redirect-chain-checker/)

```
$ python redirect_mapper.py http://example.com/old-page
source,redirects,final_url,final_status,issues,fix,chain
http://example.com/old-page,3,https://www.example.com/new-page/,200,chain;temporary,301 http://example.com/old-page -> https://www.example.com/new-page/,...
Checked 1 URLs
  redirect chains (2+ hops): 1
  temporary redirects (302/303/307): 1
  ...
```

## Why redirect chains matter for SEO

- **Crawl budget.** Every extra hop is another request Googlebot has to make before it reaches the content.
- **Slower pages.** Each hop adds a round trip for real visitors, which is worst on mobile.
- **Lost signals.** Long chains and temporary redirects make it less clear which URL should get the credit.
- **Crawlers stop following.** Google documents that Googlebot follows up to 10 redirect hops; other crawlers, including AI crawlers, set their own limits. A long chain risks the page never being fetched at all.

The fix is always the same: point every old URL straight at its final destination with a single 301.

## What it checks

| Issue | What it means | Typical fix |
|---|---|---|
| `chain` | Two or more redirects before the final page | Redirect the source straight to the final URL |
| `temporary` | A 302, 303 or 307 somewhere in the path | Use a 301 (or 308) if the move is permanent |
| `loop` | The redirects end up back at a URL already visited | Remove or correct one of the rules |
| `broken-destination-404` | The redirects end at an error page | Point the source at a live page |
| `https-to-http` | An HTTPS URL redirects to HTTP | Keep every hop on HTTPS |
| `too-many-hops` | More than `--max-hops` redirects (default 10) | Shorten the chain |
| `unreachable` | DNS, connection or timeout error (retried once) | Check the host is up |

When a chain or temporary redirect ends on a working page, the `fix` column gives the exact rule to add, for example `301 /old -> https://example.com/new/`.

## Install

Python 3.10 or newer.

```bash
git clone https://github.com/syedbaqarrizvi/redirect-chain-mapper.git
cd redirect-chain-mapper
pip install -r requirements.txt
```

## Usage

```bash
# One or more URLs
python redirect_mapper.py https://example.com/old-page https://example.com/promo

# A list of URLs, one per line (lines starting with # are skipped)
python redirect_mapper.py --input urls.txt --output report.csv

# Every URL in a sitemap or sitemap index
python redirect_mapper.py --sitemap https://example.com/sitemap.xml --only-issues -o issues.csv

# JSON output with every hop
python redirect_mapper.py --input urls.txt -o report.json
```

| Option | Default | Description |
|---|---|---|
| `-i`, `--input` | | Text file with one URL per line |
| `-s`, `--sitemap` | | Sitemap or sitemap index URL |
| `-o`, `--output` | stdout | Save to `.csv` or `.json` |
| `--only-issues` | off | Only output URLs that have a problem |
| `--workers` | 8 | Parallel requests. Lower it for small servers |
| `--max-hops` | 10 | Stop following after this many redirects |
| `--timeout` | 10 | Seconds per request |

The script exits with code `1` when any URL has an issue, so you can use it in CI to stop a deploy that introduces redirect chains.

**Tip for migrations:** run it on your old sitemap before launch, then again after launch. Every row with a `fix` is a rule your developer should add.

## Output columns

| Column | Description |
|---|---|
| `source` | The URL you gave |
| `redirects` | Number of redirect hops |
| `final_url` | Where the URL ends up |
| `final_status` | HTTP status of the final URL |
| `issues` | Semicolon-separated issue codes (see above) |
| `fix` | A one-hop 301 rule, when one is needed |
| `chain` | Every hop with its status code |

## How it works

For each URL it sends a `HEAD` request without following redirects, reads the `Location` header and repeats until it reaches a page that is not a redirect. If a server rejects `HEAD`, it falls back to `GET`. Relative `Location` headers are resolved correctly. Nothing except `requests` is needed.

## Run the tests

```bash
python -m unittest -v
```

The tests start a small local web server with known chains, loops, 302s and broken destinations, so they need no internet connection.

## Need help with a migration?

I'm Baqar Rizvi, a Senior SEO & GEO Manager in Dubai. If you need a redirect plan, a migration audit or a custom script for your team, see [my SEO consulting](https://baqarrizvi.net/seo-consultant-dubai/) or the rest of [my free SEO tools](https://baqarrizvi.net/tools/).

## Licence

MIT. See [LICENSE](LICENSE).
