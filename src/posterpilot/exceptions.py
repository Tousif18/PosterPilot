"""Domain-specific exceptions for PosterPilot."""


class PosterPilotError(Exception):
    """Base exception for all PosterPilot errors."""


class ConfigurationError(PosterPilotError):
    """Raised when required configuration or environment variables are invalid."""


class InvalidDateError(PosterPilotError):
    """Raised when an event MM-DD date string is malformed or invalid."""


class SheetReadError(PosterPilotError):
    """Raised when event metadata or settings cannot be read from Google Sheets."""


class PosterNotFoundError(PosterPilotError):
    """Raised when a poster object does not exist in Cloud Storage."""


class StorageError(PosterPilotError):
    """Raised when downloading a poster from Cloud Storage fails."""


class DeliveryStateError(PosterPilotError):
    """Raised when Firestore state read/write operations fail."""


class SecretAccessError(PosterPilotError):
    """Raised when credentials cannot be retrieved from Secret Manager."""


class EmailSendError(PosterPilotError):
    """Raised when sending an email through the Gmail API fails."""
