"""Demo host: the help panel of a fictional bank's counter software."""

from __future__ import annotations

from server import Host, serve

HOST = Host(
    key="bank",
    name="Tamarind counter desk",
    users={
        "officer": ("Branch officer", ["branch_officer"]),
        "visitor": ("Trainee without a branch role", []),
    },
    tasks={
        "Open the cash counter": {"task_id": "T-CASH-OPEN"},
        "Check a customer's identity": {"task_id": "T-KYC-CHECK"},
        "Fire alarm": {"task_id": "T-FIRE-ALARM"},
        "Unattended bag": {"task_id": "T-UNATTENDED-ITEM"},
    },
)

if __name__ == "__main__":
    serve(HOST)
