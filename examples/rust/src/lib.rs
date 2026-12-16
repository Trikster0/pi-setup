use opentelemetry::{global, trace::Tracer, KeyValue};

pub fn deposit(balance: u32, amount: u32) -> u32 {
    global::tracer("account").in_span("Пополнение", |cx| {
        use opentelemetry::trace::TraceContextExt;
        cx.span().set_attributes([
            KeyValue::new("component", "Счёт"),
            KeyValue::new("code.file.path", file!()),
            KeyValue::new("code.function.name", "deposit"),
            KeyValue::new("code.line.number", line!() as i64),
        ]);
        balance + amount
    })
}
