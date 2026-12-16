from opentelemetry import trace


def deposit(balance, amount):
    with trace.get_tracer(__name__).start_as_current_span(
        "Пополнение", attributes={"component": "Счёт", "code.function.name": "deposit"}
    ):
        return balance + amount
