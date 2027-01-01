"""The panel in its first seconds, when it knows nothing yet: python tests/dev_cold.py (port 2098)"""
import os, sys
os.environ["ALIREWA_COLD"] = "1"
sys.argv[1:] = ["iran"]
import dev_panel
dev_panel.P.PANEL = 2098
dev_panel.P.ThreadingHTTPServer(("127.0.0.1", 2098), dev_panel.P.Handler).serve_forever()
