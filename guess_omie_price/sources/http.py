"""Shared HTTP client with bounded retries for idempotent GET requests."""
import logging

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)


class SourceError(RuntimeError):
    """Acquisition failed; callers must not treat this as an empty series."""

    def __init__(self, message, *, status_code=None):
        super().__init__(message)
        self.status_code = status_code


class HttpClient:
    def __init__(self, timeout=(5, 30), retries=2):
        self.timeout = timeout
        self.session = requests.Session()
        policy = Retry(
            total=retries, connect=retries, read=retries, status=retries,
            allowed_methods=frozenset({"GET"}),
            status_forcelist=(429, 500, 502, 503, 504),
            backoff_factor=0.5,
            # Bound automatic backoff; Retry-After can specify arbitrary waits.
            respect_retry_after_header=False,
        )
        for scheme in ("https://", "http://"):
            self.session.mount(scheme, HTTPAdapter(max_retries=policy))

    def get(self, url, **kwargs):
        kwargs.setdefault("timeout", self.timeout)
        try:
            response = self.session.get(url, **kwargs)
            response.raise_for_status()
            return response
        except requests.RequestException as exc:
            # Do not log full URLs or chained exceptions containing tokens.
            # An error Response is falsey; test for None, not truthiness.
            status = exc.response.status_code if exc.response is not None else None
            detail = type(exc).__name__
            if status is not None:
                detail += f", HTTP {status}"
            message = f"HTTP acquisition failed ({detail})"
            logger.warning("%s", message)
            raise SourceError(message, status_code=status) from None

    def close(self):
        self.session.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
