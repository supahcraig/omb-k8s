"""The Prometheus scrape config built from all targets."""
import pytest
import yaml

from services.scrape_config import (
    ScrapeConfigError,
    _build_scrape_yaml,
    broker_scrape_targets,
    find_job_name_collision,
    scrape_job_names,
)

BYOC_REDACTED = """job_name: redpandaCloud-prometheus
static_configs:
  - targets: ['console.example.com']
metrics_path: /api/cloud/prometheus/public_metrics
basic_auth:
  username: prometheus
  password: __REDACTED__
"""


def self_hosted(*targets):
    return {"mode": "self-hosted", "scrape_targets_str": ",".join(targets)}


def byoc(scrape_yaml, password=None):
    return {"mode": "byoc", "scrape_yaml": scrape_yaml, "scrape_yaml_password": password}


def target(id, name, prometheus):
    return {"id": id, "name": name, "prometheus": prometheus}


def build(*targets):
    return yaml.safe_load(_build_scrape_yaml(list(targets)))


def test_self_hosted_job_uses_public_metrics_and_carries_the_target_label():
    jobs = build(target(4, "alpha", self_hosted("10.0.0.1:9644", " 10.0.0.2:9644")))

    assert jobs == [{
        "job_name": "redpanda-target-4",
        "metrics_path": "/public_metrics",
        "static_configs": [{
            "targets": ["10.0.0.1:9644", "10.0.0.2:9644"],
            "labels": {"omb_target": "alpha"},
        }],
    }]


def test_nothing_to_scrape_clears_the_secret():
    assert _build_scrape_yaml([]) == ""
    assert _build_scrape_yaml([target(1, "alpha", None), target(2, "beta", self_hosted())]) == ""


def test_several_targets_get_unique_jobs_each_with_its_own_label():
    jobs = build(
        target(1, "alpha", self_hosted("a:9644")),
        target(2, "beta", self_hosted("b:9644")),
        target(3, "no-metrics", None),
        target(4, "cloud", byoc(BYOC_REDACTED, "hunter2")),
    )

    assert [j["job_name"] for j in jobs] == ["redpanda-target-1", "redpanda-target-2", "redpandaCloud-prometheus"]
    labels = {j["job_name"]: [sc["labels"]["omb_target"] for sc in j["static_configs"]] for j in jobs}
    assert labels == {
        "redpanda-target-1": ["alpha"],
        "redpanda-target-2": ["beta"],
        "redpandaCloud-prometheus": ["cloud"],
    }


def test_byoc_job_keeps_its_settings_and_gets_its_password_back():
    (job,) = build(target(4, "cloud", byoc(BYOC_REDACTED, "hunter2")))

    assert job["metrics_path"] == "/api/cloud/prometheus/public_metrics"
    assert job["basic_auth"] == {"username": "prometheus", "password": "hunter2"}
    assert job["static_configs"] == [{"targets": ["console.example.com"], "labels": {"omb_target": "cloud"}}]


def test_byoc_label_is_added_to_every_static_config_and_keeps_existing_labels():
    scrape_yaml = """
- job_name: one
  static_configs:
    - targets: ['a:1']
      labels: {env: prod}
    - targets: ['b:1']
- job_name: two
  static_configs:
    - targets: ['c:1']
"""
    jobs = build(target(9, "cloud", byoc(scrape_yaml)))

    assert [sc["labels"] for sc in jobs[0]["static_configs"]] == [
        {"env": "prod", "omb_target": "cloud"},
        {"omb_target": "cloud"},
    ]
    assert jobs[1]["static_configs"][0]["labels"] == {"omb_target": "cloud"}


def test_byoc_job_without_static_configs_is_labelled_by_relabelling():
    scrape_yaml = "job_name: discovered\nkubernetes_sd_configs:\n  - role: pod\n"

    (job,) = build(target(9, "cloud", byoc(scrape_yaml)))

    assert job["relabel_configs"] == [{"target_label": "omb_target", "replacement": "cloud"}]


def test_target_name_is_a_plain_label_value_whatever_it_contains():
    jobs = build(target(1, 'us-east "prod": #1', self_hosted("a:9644")))

    assert jobs[0]["static_configs"][0]["labels"]["omb_target"] == 'us-east "prod": #1'


def test_a_target_with_unreadable_yaml_does_not_break_the_others():
    jobs = build(
        target(1, "broken", byoc("job_name: [unclosed")),
        target(2, "beta", self_hosted("b:9644")),
    )

    assert [j["job_name"] for j in jobs] == ["redpanda-target-2"]


# ---------------------------------------------------------------------------
# Job names
# ---------------------------------------------------------------------------


def test_job_names_for_each_kind_of_target():
    assert scrape_job_names(4, self_hosted("a:9644")) == ["redpanda-target-4"]
    assert scrape_job_names(4, self_hosted()) == []
    assert scrape_job_names(4, None) == []
    assert scrape_job_names(4, byoc(BYOC_REDACTED, "x")) == ["redpandaCloud-prometheus"]


@pytest.mark.parametrize("bad_yaml,reason", [
    ("job_name: [unclosed", "not valid YAML"),
    ("just a string", "a scrape job"),
    ("static_configs:\n  - targets: ['a:1']\n", "job_name"),
    ("- job_name: same\n- job_name: same\n", "more than once"),
])
def test_byoc_yaml_that_cannot_be_used_is_rejected(bad_yaml, reason):
    with pytest.raises(ScrapeConfigError) as exc:
        scrape_job_names(1, byoc(bad_yaml))

    assert reason in str(exc.value)


def test_collision_with_another_targets_byoc_job():
    others = [target(1, "cloud-a", byoc("job_name: shared\nstatic_configs: []\n"))]

    hit = find_job_name_collision(2, byoc("job_name: shared\nstatic_configs: []\n"), others)

    assert hit == ("shared", "cloud-a")


def test_collision_with_another_targets_generated_job():
    others = [target(1, "alpha", self_hosted("a:9644"))]

    hit = find_job_name_collision(2, byoc("job_name: redpanda-target-1\nstatic_configs: []\n"), others)

    assert hit == ("redpanda-target-1", "alpha")


def test_no_collision_with_itself_or_with_distinct_names():
    same_yaml = byoc("job_name: shared\nstatic_configs: []\n")
    others = [target(2, "me", same_yaml), target(3, "other", byoc("job_name: different\nstatic_configs: []\n"))]

    assert find_job_name_collision(2, same_yaml, others) is None


# ---------------------------------------------------------------------------
# Probe targets
# ---------------------------------------------------------------------------


def test_probe_targets_from_stored_config():
    assert broker_scrape_targets(self_hosted("a:9644", "b:9644")) == ["a:9644", "b:9644"]
    assert broker_scrape_targets(byoc("job_name: c\nstatic_configs:\n  - targets: ['x:443', \"y:443\"]\n")) == ["x:443", "y:443"]
    assert broker_scrape_targets(None) == []
