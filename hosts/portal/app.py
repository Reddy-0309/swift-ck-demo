"""Demo host: the partner portal of a fictional delivery company."""

from __future__ import annotations

from server import Host, serve

HOST = Host(
    key="portal",
    name="Delivery partner portal",
    users={
        "rider": ("Delivery associate", ["delivery_associate"]),
        "supervisor": ("Hub supervisor", ["hub_supervisor"]),
    },
    tasks={
        "Pick up a parcel": {"task_id": "T-PICKUP"},
        "The packaging is damaged": {"task_id": "T-PICKUP", "situation_code": "DAMAGED_PACKAGE"},
        "Review a cash difference": {"task_id": "T-COD-REVIEW"},
        "Vehicle breakdown": {"task_id": "T-BREAKDOWN"},
        "Unsafe address": {"task_id": "T-UNSAFE-ADDRESS"},
    },
)

if __name__ == "__main__":
    serve(HOST)
