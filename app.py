"""WSGI entry point for LexForge.

Run locally with ``python app.py``. Catalyst AppSail and Cloud Run both use
this module, and both inject a port (``X_ZOHO_CATALYST_LISTEN_PORT`` / ``PORT``).
"""

from __future__ import annotations

import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Dependencies are vendored for Catalyst AppSail (see requirements.txt).
VENDOR_DIR = os.path.join(BASE_DIR, "vendor")
if os.path.isdir(VENDOR_DIR):
    sys.path.insert(0, VENDOR_DIR)

from lexforge import create_app  # noqa: E402  (path setup must happen first)

app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("X_ZOHO_CATALYST_LISTEN_PORT", os.environ.get("PORT", "5000")))
    app.run(host="0.0.0.0", port=port, debug=False)
