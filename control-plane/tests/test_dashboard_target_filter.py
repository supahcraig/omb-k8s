"""The bundled Grafana dashboard must be filterable by benchmark target.

Every broker series carries omb_target="<target name>" (services/scrape_config.py).
With more than one target scraped into the same Prometheus, a panel query that
does not filter on it silently mixes clusters together.
"""
import json
import re
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parents[2] / "charts" / "omb" / "dashboards" / "redpanda.json"
MATCHER = 'omb_target=~"$omb_target"'

_METRIC = re.compile(r"\b(?:redpanda|vectorized)_[A-Za-z0-9_]+\b")
_GROUPING = re.compile(r"\b(?:by|without|on|ignoring|group_left|group_right)\s*\([^)]*\)")
_SELECTOR = re.compile(r"\{[^}]*\}")


def _dashboard():
    return json.loads(DASHBOARD.read_text())


def _exprs(panels):
    for panel in panels:
        for target in panel.get("targets") or []:
            if "expr" in target:
                yield panel.get("title", "?"), target["expr"]
        yield from _exprs(panel.get("panels") or [])


def _metric_uses(expr):
    """Metric names in an expression, ignoring label names in selectors and grouping clauses."""
    without_labels = _SELECTOR.sub("{}", _GROUPING.sub("", expr))
    return _METRIC.findall(without_labels)


def test_dashboard_has_a_target_variable():
    variables = {v["name"]: v for v in _dashboard()["templating"]["list"]}

    target = variables["omb_target"]
    assert target["type"] == "query"
    assert target["query"]["query"] == "label_values(omb_target)"
    assert target["label"] == "Target"
    # "All" must also match series that have no omb_target label at all.
    assert target["includeAll"] is True and target["allValue"] == ".*"


def test_every_panel_query_filters_on_the_target():
    exprs = list(_exprs(_dashboard()["panels"]))
    assert len(exprs) >= 50

    unfiltered = [
        (title, expr) for title, expr in exprs
        if len(_metric_uses(expr)) != expr.count(MATCHER) or not _metric_uses(expr)
    ]

    assert unfiltered == []


def test_the_other_dropdowns_only_offer_values_from_the_selected_target():
    variables = {v["name"]: v for v in _dashboard()["templating"]["list"]}

    for name in ("node", "exported_node", "node_shard", "data_cluster"):
        assert MATCHER in variables[name]["query"]["query"], name


def test_dashboard_identity_is_unchanged():
    # The UI links to the dashboard by uid (frontend/src/lib/grafanaUtils.js).
    dashboard = _dashboard()

    assert dashboard["uid"] == "FejE4c6nz"
    assert dashboard["title"] == "Redpanda Ops Dashboard"
