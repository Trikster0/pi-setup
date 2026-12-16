use cucumber::{given, then, when, writer, World};
use opentelemetry::{
    context::FutureExt,
    global,
    trace::{TraceContextExt, Tracer},
    Context,
};
use opentelemetry_sdk::{
    error::OTelSdkResult,
    trace::{SdkTracerProvider, SpanData, SpanExporter},
};
use serde_json::{json, Value};
use std::{
    env,
    fs::File,
    sync::{Arc, Mutex},
    time::UNIX_EPOCH,
};

#[derive(Debug, Default, Clone)]
struct Trace(Arc<Mutex<Vec<Value>>>);

impl SpanExporter for Trace {
    async fn export(&self, batch: Vec<SpanData>) -> OTelSdkResult {
        for s in batch {
            let kind = match s.instrumentation_scope.name() {
                "scenario" => "scenario",
                "steps" => "step",
                _ => "operation",
            };
            let mut item = json!({
                "name":s.name, "kind":kind,
                "trace_id":s.span_context.trace_id().to_string(),
                "span_id":s.span_context.span_id().to_string(),
                "parent":s.parent_span_id.to_string(),
                "start_ns":s.start_time.duration_since(UNIX_EPOCH).unwrap().as_nanos(),
                "duration_ns":s.end_time.duration_since(s.start_time).unwrap_or_default().as_nanos(),
                "status": format!("{:?}",s.status),
            });
            if kind == "step" {
                item["component"] = json!("Cucumber Rust");
            }
            for attr in s.attributes {
                let key = attr.key.as_str();
                if matches!(
                    key,
                    "code.file.path"
                        | "code.function.name"
                        | "code.line.number"
                        | "component"
                        | "state.from"
                        | "state.to"
                ) {
                    item[key] = json!(attr.value.to_string());
                }
            }
            self.0.lock().unwrap().push(item);
        }
        Ok(())
    }
}

#[derive(Debug, Default, World)]
struct Account {
    balance: u32,
}

#[given("на счёте десять рублей")]
fn initial_balance(account: &mut Account) {
    global::tracer("steps").in_span("на счёте десять рублей", |_| {
        account.balance = 10
    });
}

#[when("поступает пять рублей")]
fn credit(account: &mut Account) {
    global::tracer("steps").in_span("поступает пять рублей", |_| {
        account.balance = scenario_example::deposit(account.balance, 5);
    });
}

#[then("на счёте пятнадцать рублей")]
fn check_balance(account: &mut Account) {
    global::tracer("steps").in_span("на счёте пятнадцать рублей", |_| {
        assert_eq!(account.balance, 15)
    });
}

#[tokio::main]
async fn main() {
    let output = File::create(env::var("SCENARIO_RESULT").unwrap()).unwrap();
    let trace = Trace::default();
    let provider = SdkTracerProvider::builder()
        .with_simple_exporter(trace.clone())
        .build();
    global::set_tracer_provider(provider.clone());
    let span = global::tracer("scenario").start(env::var("SCENARIO_ID").unwrap());
    let cx = Context::current_with_span(span);
    Account::cucumber()
        .with_writer(writer::Json::new(output))
        .fail_on_skipped()
        .run("spec/features")
        .with_context(cx.clone())
        .await;
    cx.span().end();
    provider.shutdown().unwrap();
    let file = File::create(env::var("SCENARIO_SPANS").unwrap()).unwrap();
    serde_json::to_writer(file, &*trace.0.lock().unwrap()).unwrap();
}
