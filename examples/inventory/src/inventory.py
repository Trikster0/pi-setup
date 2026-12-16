from dataclasses import dataclass, field

from opentelemetry import trace

tracer = trace.get_tracer(__name__)


@dataclass
class Stock:
    available: int
    reservations: dict[str, int] = field(default_factory=dict)

    def reserve(self, order: str, quantity: int) -> bool:
        attrs = {"component": "Склад", "code.function.name": "Stock.reserve"}
        with tracer.start_as_current_span("Проверка заявки", attributes=attrs):
            if order in self.reservations:
                return self.reservations[order] == quantity
            if not 0 < quantity <= self.available:
                return False
        with tracer.start_as_current_span("Резерв", attributes=attrs) as span:
            span.set_attribute("state.from", str(self.available))
            self.available -= quantity
            self.reservations[order] = quantity
            span.set_attribute("state.to", str(self.available))
        return True
