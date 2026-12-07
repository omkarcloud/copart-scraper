"""Configuration for the Copart Scraper. Everything can be set with an environment
variable; the defaults work out of the box.

    PORT           port the API listens on (default 8000)
    COPART_PROXY   proxy URL for every request, e.g. http://user:pass@host:port
                   (default: none, requests go out from your own connection).
                   Copart answers a plain connection, so you need no proxy:
                   set one only if your own IP ever gets refused.
    CACHE          0 fetches anew on every call (default 1: an answer is kept in memory for
                   a while)

Everything else below is a plain constant with a working default.
"""
import os

PORT = int(os.environ.get("PORT", "8000"))

COPART_PROXY = os.environ.get("COPART_PROXY") or None


# ---- what the code reads off config: defaults for a direct run ----
CACHE_ENABLED = os.environ.get("CACHE", "1").lower() not in ("0", "false", "no", "off")   # answers kept in memory for a while (cache.py)
COPART_EXIT = COPART_PROXY      # the exit every session leaves through: your proxy, or direct
COPART_MEMBERS_ONLY_VALUES = False
MAX_RETRIES = 3
RETRY_BACKOFF = 2
