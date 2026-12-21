"""Independent two-state account model for the explicit finite CLI facade."""

INITIAL = 10
ACTIONS = ["deposit", "reset"]
RULES = [
    {
        "id": "credit",
        "when": lambda s, a: s == 10 and a == "deposit",
        "apply": lambda s, a: (15, 15),
    },
    {
        "id": "limit",
        "when": lambda s, a: s == 15 and a == "deposit",
        "apply": lambda s, a: (False, s),
    },
    {
        "id": "reset",
        "when": lambda s, a: a == "reset",
        "apply": lambda s, a: (True, 10),
    },
]
