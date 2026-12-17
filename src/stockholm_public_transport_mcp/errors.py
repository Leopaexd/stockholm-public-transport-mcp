"""Errors raised when SL data cannot be used."""


class SLAPIError(Exception):
    """The SL API failed, or its payload could not be used."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class PlaceNotFound(SLAPIError):
    """No stop matched the user's place text."""


class AmbiguousPlace(SLAPIError):
    """Several stops matched, so the caller must pick a site id."""

    def __init__(self, query: str, labels: list[str]) -> None:
        self.candidates = labels
        listed = "; ".join(labels)
        super().__init__(f"Multiple stops match {query!r}: {listed}. Use search_stops and pass a site id.")
