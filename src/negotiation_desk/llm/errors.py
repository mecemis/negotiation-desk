class ModelUnavailable(Exception):  # noqa: N818
    """No configured model gave a usable answer."""


class QuotaExhausted(ModelUnavailable):
    """The subscription behind a CLI has reached its usage limit."""


class ModelSetupError(Exception):
    """Something the user has to fix: a missing program, login, key or package."""
