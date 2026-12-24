"""Opt-in, at-most-once notifications. Never format portfolio data into requests."""
import os
import re
import stat
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .config import Invalid, read, require


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def send(path, test=False):
    try:
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and not info.st_mode & 0o077, 'Use owner-only ntfy.toml')
        cfg = read(path)
        require(cfg.keys() == {'url', 'token'}
                and re.fullmatch(r'https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?/[a-zA-Z0-9_-]{1,64}', cfg['url'])
                and re.fullmatch(r'[a-zA-Z0-9_-]+', cfg['token']), 'Invalid ntfy settings')
        body = (b'ETF monitor test. No action needed.' if test else
                b'ETF review available. Check local status. No orders placed.')
        request = Request(cfg['url'], data=body, headers={
            'Authorization': 'Bearer ' + cfg['token'], 'Content-Type': 'text/plain'})
        with build_opener(NoRedirect).open(request, timeout=10) as response:
            require(200 <= response.status < 300, 'Push rejected')
    except Exception:
        # URLs, error bodies and even malformed credentials must stay private.
        raise Invalid('Push unconfirmed. Check ntfy.toml, permissions and connectivity') from None
