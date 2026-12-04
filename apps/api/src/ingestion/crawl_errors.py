"""Crawl failure definitions, HTTP status mappings, and safe error formatting."""

from ..security.outbound import UnsafeUrlError

GENERIC_FETCH_FAILURE_MESSAGE = (
    "The website could not be fetched. Check the URL and try again."
)
UNSAFE_URL_FAILURE_MESSAGE = "The website address could not be safely reached."
CONNECTION_FAILURE_MESSAGE = (
    "The website could not be reached due to a connection or timeout error."
)
INTERNAL_ERROR_MESSAGE = "Ingestion failed due to an internal error."

HTTP_STATUS_FAILURE_MESSAGES: dict[int, str] = {
    401: "The website requires authentication (HTTP 401).",
    403: "The website returned 403 Forbidden.",
    404: "The website page was not found (HTTP 404).",
    429: "The website rate limited this crawl (HTTP 429). Try again later.",
}


class FetchError(RuntimeError):
    """Base error raised when fetching a remote web resource fails."""


class CrawlFailure(FetchError):
    """A crawl failure with a safe, user-facing explanation."""


class RobotsDeniedError(CrawlFailure):
    """Raised when the site's robots.txt disallows crawling the target URL."""

    def __init__(self) -> None:
        super().__init__("Crawling is disallowed by the website's robots.txt policy.")


def classify_http_status(status_code: int) -> CrawlFailure | None:
    """Return a user-facing CrawlFailure for HTTP error status codes, if applicable."""
    if status_code < 400:
        return None
    message = HTTP_STATUS_FAILURE_MESSAGES.get(status_code)
    if message is not None:
        return CrawlFailure(message)
    if 500 <= status_code < 600:
        return CrawlFailure(f"The website returned a server error (HTTP {status_code}).")
    return CrawlFailure(f"The website returned HTTP {status_code}.")


def classify_fetch_exception(exc: Exception) -> CrawlFailure:
    """Translate low-level fetch exceptions into a safe CrawlFailure."""
    if isinstance(exc, CrawlFailure):
        return exc
    if isinstance(exc, UnsafeUrlError):
        return CrawlFailure(UNSAFE_URL_FAILURE_MESSAGE)
    # Do not persist raw exception text: it can include request details.
    return CrawlFailure(CONNECTION_FAILURE_MESSAGE)


def format_source_error(exc: Exception) -> str:
    """Return a safe user-facing error message for a failed ingestion source."""
    if isinstance(exc, CrawlFailure):
        return str(exc)
    return INTERNAL_ERROR_MESSAGE
