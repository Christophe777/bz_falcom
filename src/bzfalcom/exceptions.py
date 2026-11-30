"""Exceptions raised by bzfalcom."""


class BZError(Exception):
    """Base exception for all bzfalcom errors."""


class TruncatedDataError(BZError):
    """Raised when the input ends before a complete chunk/payload/token."""


class InvalidHeaderError(BZError):
    """Raised when the .BZ size header is inconsistent with the file size."""


class DecodeError(BZError):
    """Raised when a token cannot be decoded (bad offset, bad length, …)."""


__all__ = ["BZError", "TruncatedDataError", "InvalidHeaderError", "DecodeError"]
