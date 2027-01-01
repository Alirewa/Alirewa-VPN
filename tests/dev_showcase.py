"""Showcase site preview: python tests/dev_showcase.py (http://localhost:2097)"""
import functools, http.server, os, sys, tempfile
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, root + "/panel")
sys.dont_write_bytecode = True
import panel as P
P.APP, P.SITES = root, tempfile.mkdtemp()
P.showcase_files("example.com", "استودیو نمونه", "hello@example.com")
http.server.ThreadingHTTPServer(("127.0.0.1", 2097), functools.partial(
    http.server.SimpleHTTPRequestHandler, directory=P.SITES + "/example.com")).serve_forever()
