"""An alert without instructions, or about a number that does not exist, helps nobody."""

from __future__ import annotations

import json
import re
from pathlib import Path

from prometheus_client import REGISTRY

from app.core import telemetry  # noqa: F401  (defines the metrics)
from app.jobs import watch

ROOT = Path(__file__).parents[3]
ALERTS = (ROOT / "infra/monitoring/alerts.yml").read_text()
RUNBOOKS = (ROOT / "docs/RUNBOOKS.md").read_text()
DASHBOARD = json.loads((ROOT / "infra/monitoring/grafana/service.json").read_text())


def test_each_alert_has_a_runbook_with_its_severity() -> None:
    alerts = re.findall(r"- alert: (\w+).*?severity: (\w+)", ALERTS, re.DOTALL)
    assert len(alerts) == ALERTS.count("- alert:")
    for name, severity in alerts:
        assert f"\n## {name}\n**{severity}.**" in RUNBOOKS, name


def test_alerts_and_dashboard_use_numbers_that_exist() -> None:
    known = set()
    for family in REGISTRY.collect():
        known |= {family.name, f"{family.name}_total", f"{family.name}_count"}
        known.add(f"{family.name}_bucket")
    known |= set(re.findall(r'"(swift_\w+)"', Path(watch.__file__).read_text()))
    asked = ALERTS + "".join(t["expr"] for p in DASHBOARD["panels"] for t in p["targets"])
    assert set(re.findall(r"swift_\w+", asked)) <= known
