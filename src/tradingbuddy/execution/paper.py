"""Order submission is deliberately unavailable in v0."""


class PaperExecution:
    def __init__(self, *args: object, **kwargs: object) -> None:
        raise RuntimeError("Paper submission is disabled in v0; live_enabled: false")
