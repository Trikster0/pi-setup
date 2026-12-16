from opentelemetry import trace


def shipping_fee(total: int) -> int:
    with trace.get_tracer(__name__).start_as_current_span(
        "Расчёт доставки",
        attributes={"component": "Доставка", "code.function.name": "shipping_fee"},
    ):
        return 0 if total >= 3000 else 250
