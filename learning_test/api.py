"""Talks to an FL-Net API of the sandbox: login, JSON requests, waiting. Knows no endpoints, see platform_api.py."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

LOCAL_HOSTS = ("localhost", "127.0.0.1")
REQUEST_TIMEOUT = 60
# the service (or nginx in front of it) is still starting
UNAVAILABLE = (502, 503, 504)


class TestFailure(Exception):
    """A check of the test failed or something did not happen in time."""


class ApiError(TestFailure):
    """The API answered with an error."""

    def __init__(self, method, url, status, body):
        self.status = status
        super().__init__(f"{method} {url} answered {status}: {body.strip()[:500] or '(empty)'}")


class ApiUnavailable(TestFailure):
    """The API could not be reached, e.g. because it is still starting."""


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


# No proxy and no redirects: the test login and its token must not leave this machine
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirects)


def _send(method, url, data=None, headers=None, read=lambda response: response.read()):
    if urllib.parse.urlsplit(url).hostname not in LOCAL_HOSTS:
        raise TestFailure(f"This test only runs against the local sandbox, not {url}")
    request = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with _opener.open(request, timeout=REQUEST_TIMEOUT) as response:
            return read(response)
    except urllib.error.HTTPError as e:
        with e:
            body = e.read().decode(errors="replace")
        if e.code in UNAVAILABLE:
            raise ApiUnavailable(f"{method} {url} answered {e.code}") from None
        raise ApiError(method, url, e.code, body) from None
    except OSError as e:  # includes URLError and timeouts
        raise ApiUnavailable(f"{method} {url} failed: {e}") from None


def _size(response):
    size = 0
    while chunk := response.read(1 << 20):
        size += len(chunk)
    return size


class Api:
    """JSON requests as one user, logged in with the password grant of a public Keycloak client."""

    def __init__(self, base_url, token_url, client_id, username, password):
        self.base_url = base_url
        self._token_url = token_url
        self._login = {"grant_type": "password", "client_id": client_id,
                       "username": username, "password": password}
        self._token = None

    def get(self, path, **params):
        return self._json("GET", path, params=params)

    def post(self, path, body=None):
        return self._json("POST", path, body)

    def put(self, path, body=None):
        return self._json("PUT", path, body)

    def download_size(self, path):
        """Downloads a file without keeping it and returns its size in bytes."""
        return self._authorized("GET", self.base_url + path, None, {}, _size)

    def _json(self, method, path, body=None, params=None):
        url = self.base_url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"Accept": "application/json"}
        data = None
        if method != "GET":
            headers["Content-Type"] = "application/json"
            data = b"" if body is None else json.dumps(body).encode()
        answer = self._authorized(method, url, data, headers, lambda response: response.read())
        try:
            return json.loads(answer) if answer else None
        except ValueError:
            # e.g. the index.html of the frontend, which nginx returns for unknown paths
            raise TestFailure(f"{method} {url} did not answer with JSON, is the path right?") from None

    def _authorized(self, method, url, data, headers, read):
        if self._token is None:
            self._log_in()
        try:
            return _send(method, url, data, self._with_token(headers), read)
        except ApiError as e:
            if e.status != 401:
                raise
        # the token expired
        self._log_in()
        return _send(method, url, data, self._with_token(headers), read)

    def _with_token(self, headers):
        return {**headers, "Authorization": f"Bearer {self._token}"}

    def _log_in(self):
        answer = _send("POST", self._token_url, urllib.parse.urlencode(self._login).encode(),
                       {"Content-Type": "application/x-www-form-urlencoded"})
        self._token = json.loads(answer)["access_token"]


def wait_until(what, probe, timeout, interval=5):
    """Calls probe until it returns something other than None or False and returns that.

    An API that is not reachable (yet) is tried again, any other error is raised. The probe always runs at least once.
    """
    deadline = time.monotonic() + timeout
    while True:
        unavailable = None
        try:
            result = probe()
            if result is not None and result is not False:
                return result
        except ApiUnavailable as e:
            unavailable = e
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            reason = f" ({unavailable})" if unavailable else ""
            raise TestFailure(f"Timed out waiting for {what}{reason}")
        time.sleep(min(interval, remaining))
