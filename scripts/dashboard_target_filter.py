#!/usr/bin/env python3
"""Make the bundled Grafana dashboard filterable by benchmark target.

The control plane labels every broker series with omb_target="<target name>".
This adds a "Target" dropdown to charts/omb/dashboards/redpanda.json and an
omb_target matcher to every metric selector in every panel query, so the
panels show only the selected cluster(s).

Safe to run again: queries that already filter are left alone. Re-run it
after replacing the dashboard with a newer upstream copy:

    python3 scripts/dashboard_target_filter.py

control-plane/tests/test_dashboard_target_filter.py checks the result.
"""
import json
import re
import sys
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parents[1] / "charts" / "omb" / "dashboards" / "redpanda.json"

VARIABLE = "omb_target"
MATCHER = f'{VARIABLE}=~"${VARIABLE}"'

_METRIC = re.compile(r"\b(?:redpanda|vectorized)_[A-Za-z0-9_]+\b")
# Clauses that list label names, which can look like metric names (redpanda_namespace).
_GROUPING = re.compile(r"\b(?:by|without|on|ignoring|group_left|group_right)\s*\(")

# Dropdowns that should only offer values belonging to the selected target.
_CHAINED = {
    "node": "instance",
    "exported_node": "exported_instance",
    "node_shard": "shard",
    "data_cluster": "redpanda_cloud_data_cluster_name",
}


def add_target_matcher(expr: str) -> str:
    """Add the omb_target matcher to every metric selector in a PromQL expression."""
    out = []
    i = 0
    while i < len(expr):
        ch = expr[i]

        # Label matchers: copy through untouched.
        if ch == "{":
            end = expr.index("}", i)
            out.append(expr[i:end + 1])
            i = end + 1
            continue

        # Grouping clause: copy its label list through untouched.
        grouping = _GROUPING.match(expr, i)
        if grouping and (i == 0 or not (expr[i - 1].isalnum() or expr[i - 1] == "_")):
            end = expr.index(")", grouping.end())
            out.append(expr[i:end + 1])
            i = end + 1
            continue

        metric = _METRIC.match(expr, i)
        if metric and (i == 0 or not (expr[i - 1].isalnum() or expr[i - 1] in "_:")):
            out.append(metric.group(0))
            i = metric.end()
            rest = expr[i:]
            gap = len(rest) - len(rest.lstrip())
            if rest.lstrip().startswith("{"):
                brace = i + gap
                end = expr.index("}", brace)
                inner = expr[brace + 1:end]
                if VARIABLE in inner:
                    out.append(expr[i:end + 1])
                elif inner.strip():
                    out.append(expr[i:brace + 1] + MATCHER + ", " + inner.lstrip() + "}")
                else:
                    out.append(expr[i:brace + 1] + MATCHER + "}")
                i = end + 1
            else:
                out.append("{" + MATCHER + "}")
            continue

        out.append(ch)
        i += 1
    return "".join(out)


def _rewrite_panels(panels: list) -> int:
    changed = 0
    for panel in panels:
        for target in panel.get("targets") or []:
            if "expr" in target:
                new = add_target_matcher(target["expr"])
                changed += new != target["expr"]
                target["expr"] = new
        changed += _rewrite_panels(panel.get("panels") or [])
    return changed


def _target_variable(template: dict) -> dict:
    """The Target dropdown, modelled on an existing query variable of this dashboard."""
    variable = dict(template)
    variable.update({
        "name": VARIABLE,
        "label": "Target",
        "description": "Benchmark target: the omb_target label the OMB control plane adds to each target's broker metrics.",
        "definition": f"label_values({VARIABLE})",
        "query": {"query": f"label_values({VARIABLE})", "refId": "StandardVariableQuery"},
        "includeAll": True,
        # "All" must also match series with no omb_target label at all.
        "allValue": ".*",
        "multi": True,
        "current": {},
        "options": [],
        # Refresh on time range change, so a target added mid-session shows up.
        "refresh": 2,
        "sort": 1,
    })
    return variable


def apply(dashboard: dict) -> int:
    """Modify the dashboard in place. Returns the number of changes made."""
    changed = _rewrite_panels(dashboard["panels"])
    variables = dashboard["templating"]["list"]
    by_name = {v["name"]: v for v in variables}

    if VARIABLE not in by_name:
        first_query = next(i for i, v in enumerate(variables) if v.get("type") == "query")
        variables.insert(first_query, _target_variable(variables[first_query]))
        changed += 1

    for name, label in _CHAINED.items():
        variable = by_name.get(name)
        if variable is None:
            continue
        query = f'label_values({{__name__=~"redpanda_.+", {MATCHER}}}, {label})'
        if variable["query"].get("query") != query:
            variable["query"]["query"] = query
            variable["definition"] = query
            # Re-evaluate when the Target selection changes.
            variable["refresh"] = 2
            changed += 1
    return changed


def main() -> int:
    original = DASHBOARD.read_text()
    dashboard = json.loads(original)
    changed = apply(dashboard)
    text = json.dumps(dashboard, indent=2)
    if original.endswith("\n"):
        text += "\n"
    DASHBOARD.write_text(text)
    print(f"{DASHBOARD.name}: {changed} change(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
