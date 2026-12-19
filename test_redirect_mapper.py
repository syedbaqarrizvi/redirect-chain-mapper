"""Tests for redirect_mapper. Run with:  python -m unittest -v"""
import io
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import redirect_mapper as rm

ROUTES = {
    "/ok": (200, None),
    "/one": (301, "/ok"),
    "/chain-a": (301, "/chain-b"),
    "/chain-b": (302, "/chain-c"),
    "/chain-c": (301, "/ok"),
    "/temp": (302, "/ok"),
    "/loop-a": (301, "/loop-b"),
    "/loop-b": (301, "/loop-a"),
    "/to-404": (301, "/missing"),
    "/relative": (301, "ok"),
    "/no-head": (301, "/ok"),
}


class Handler(BaseHTTPRequestHandler):
    def _reply(self, head_only):
        path = self.path
        if path == "/no-head" and head_only:
            self.send_response(405)
            self.end_headers()
            return
        if path == "/sitemap.xml":
            body = (
                '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                "<url><loc>%s/one</loc></url><url><loc>%s/ok</loc></url></urlset>"
                % (self.server.base, self.server.base)
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/xml")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not head_only:
                self.wfile.write(body)
            return
        status, location = ROUTES.get(path, (404, None))
        self.send_response(status)
        if location:
            self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_HEAD(self):
        self._reply(True)

    def do_GET(self):
        self._reply(False)

    def log_message(self, *args):
        pass


class RedirectMapperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]
        cls.server.base = cls.base
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def t(self, path, **kw):
        return rm.trace(self.base + path, **kw)

    def test_no_redirect(self):
        r = self.t("/ok")
        self.assertEqual(r.redirects, 0)
        self.assertEqual(r.final_status, 200)
        self.assertEqual(r.issues, [])
        self.assertIsNone(r.fix)

    def test_single_permanent_redirect_needs_no_fix(self):
        r = self.t("/one")
        self.assertEqual(r.redirects, 1)
        self.assertEqual(r.final_url, self.base + "/ok")
        self.assertEqual(r.issues, [])
        self.assertIsNone(r.fix)

    def test_chain_is_flagged_and_fixed_to_one_hop(self):
        r = self.t("/chain-a")
        self.assertEqual(r.redirects, 3)
        self.assertIn("chain", r.issues)
        self.assertIn("temporary", r.issues)
        self.assertEqual(r.fix, "301 %s/chain-a -> %s/ok" % (self.base, self.base))
        self.assertEqual(len(r.hops), 4)

    def test_temporary_redirect(self):
        r = self.t("/temp")
        self.assertEqual(r.issues, ["temporary"])
        self.assertIsNotNone(r.fix)

    def test_loop(self):
        r = self.t("/loop-a")
        self.assertIn("loop", r.issues)
        self.assertIsNone(r.final_url)
        self.assertIsNone(r.fix)

    def test_broken_destination(self):
        r = self.t("/to-404")
        self.assertIn("broken-destination-404", r.issues)
        self.assertIsNone(r.fix)

    def test_relative_location(self):
        r = self.t("/relative")
        self.assertEqual(r.final_url, self.base + "/ok")

    def test_head_rejected_falls_back_to_get(self):
        r = self.t("/no-head")
        self.assertEqual(r.final_status, 200)
        self.assertEqual(r.redirects, 1)

    def test_max_hops(self):
        r = self.t("/chain-a", max_hops=1)
        self.assertIn("too-many-hops", r.issues)

    def test_unreachable(self):
        r = rm.trace("http://127.0.0.1:9/", timeout=2)
        self.assertIn("unreachable", r.issues)

    def test_sitemap(self):
        urls = rm.urls_from_sitemap(self.base + "/sitemap.xml", rm.new_session())
        self.assertEqual(urls, [self.base + "/one", self.base + "/ok"])

    def test_outputs(self):
        results = rm.run([self.base + "/chain-a", self.base + "/ok"], workers=2)
        buf = io.StringIO()
        rm.write_csv(results, buf)
        lines = buf.getvalue().strip().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[0].startswith("source,redirects"))
        buf = io.StringIO()
        rm.write_json(results, buf)
        self.assertEqual(json.loads(buf.getvalue())[0]["redirects"], 3)
        self.assertIn("redirect chains (2+ hops): 1", rm.summary(results))

    def test_cli_exit_codes(self):
        self.assertEqual(rm.main([self.base + "/ok"]), 0)
        self.assertEqual(rm.main([self.base + "/chain-a", "--only-issues"]), 1)


if __name__ == "__main__":
    unittest.main()
