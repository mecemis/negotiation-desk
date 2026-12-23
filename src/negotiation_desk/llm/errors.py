class ModelUnavailable(Exception):  # noqa: N818
    """No configured model gave a usable answer."""


class UnusableAnswer(ModelUnavailable):
    """The model was reached, but its answer did not fit the schema, twice."""


class ModelUnreachable(ModelUnavailable):
    """The model could not be asked at all: an outage, a timeout, a refused request."""


class QuotaExhausted(ModelUnavailable):
    """The subscription behind a CLI has reached its usage limit."""


class ModelSetupError(Exception):
    """Something the user has to fix: a missing program, login, key or package."""
