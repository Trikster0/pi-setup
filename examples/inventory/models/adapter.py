"""Map the real Stock API to observable JSON values; no oracle logic here."""

from src.inventory import Stock


def create():
    return Stock(3)


def apply(app, action):
    return app.reserve(action["order"], action["quantity"])


def snapshot(app):
    return {"available": app.available, "reservations": dict(app.reservations)}
