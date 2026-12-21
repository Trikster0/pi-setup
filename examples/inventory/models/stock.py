"""Independent finite specification: two order IDs, stock initially three."""

INITIAL = {"available": 3, "reservations": {}}
ACTIONS = [
    {"order": order, "quantity": quantity}
    for order in ("A", "B")
    for quantity in (0, 1, 2, 4)
]


def repeated(state, action):
    return action["order"] in state["reservations"]


def admissible(state, action):
    return not repeated(state, action) and 0 < action["quantity"] <= state["available"]


def reserve(state, action):
    quantity = action["quantity"]
    return True, {
        "available": state["available"] - quantity,
        "reservations": {**state["reservations"], action["order"]: quantity},
    }


RULES = [
    {
        "id": "repeat",
        "when": repeated,
        "apply": lambda s, a: (s["reservations"][a["order"]] == a["quantity"], s),
    },
    {"id": "reserve", "when": admissible, "apply": reserve},
    {
        "id": "reject",
        "when": lambda s, a: not repeated(s, a) and not admissible(s, a),
        "apply": lambda s, a: (False, s),
    },
]
