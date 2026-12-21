// Explicit finite account facade over the real library; no universal Rust driver.
fn main() {
    let mut balance = 10;
    let mut answer = "null".to_string();
    for action in std::env::args().skip(1) {
        answer = match action.as_str() {
            "deposit" if balance <= 10 => {
                balance = scenario_example::deposit(balance, 5);
                balance.to_string()
            }
            "deposit" => "false".to_string(),
            "reset" => {
                balance = 10;
                "true".to_string()
            }
            _ => panic!("unknown action"),
        };
    }
    println!("{{\"answer\":{answer},\"snapshot\":{balance}}}");
}
