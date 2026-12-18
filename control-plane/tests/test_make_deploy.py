"""`make deploy` passes this install's network to the chart, and still works on
an install whose Terraform state predates the network outputs.

The real Makefile runs against fake terraform, kubectl, helm and curl on PATH.
"""
import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    shutil.which("make") is None or shutil.which("bash") is None,
    reason="needs make and bash",
)

_TERRAFORM = r'''#!/bin/bash
# Fake terraform: answers `output -raw NAME` and `output -json NAME` from $FAKE_TF_OUTPUTS.
args=("$@"); mode=""; name=""
for a in "${args[@]}"; do
  case "$a" in -chdir=*|output) ;; -raw|-json) mode="$a" ;; *) name="$a" ;; esac
done
exec python3 - "$mode" "$name" <<'PY'
import json, os, sys
mode, name = sys.argv[1], sys.argv[2]
outputs = json.load(open(os.environ["FAKE_TF_OUTPUTS"]))
if name not in outputs:
    sys.stderr.write(f'Error: Output "{name}" not found\n')
    sys.exit(1)
value = outputs[name]
sys.stdout.write(json.dumps(value) if mode == "-json" else str(value))
PY
'''

_KUBECTL = r'''#!/bin/bash
# Fake kubectl: the cluster is reachable and the service has no allowed ranges yet.
exit 0
'''

_HELM = r'''#!/bin/bash
# Fake helm: record the arguments of `helm upgrade`, one per line.
case "$1" in
  repo) echo "prometheus-community https://example.invalid" ;;
  upgrade) printf '%s\n' "$@" > "$FAKE_HELM_ARGS" ;;
esac
exit 0
'''

_CURL = r'''#!/bin/bash
echo 203.0.113.7
'''

# Outputs every install has had since before this change.
_OLD_OUTPUTS = {
    "aws": {
        "terraform_operator_ip": "198.51.100.4", "cluster_name": "omb-old", "region": "us-east-1",
        "cluster_autoscaler_iam_role_arn": "arn:aws:iam::1:role/x", "vpc_id": "vpc-0aaa",
    },
    "gcp": {
        "terraform_operator_ip": "198.51.100.4", "cluster_name": "omb-old",
        "vpc_id": "https://www.googleapis.com/compute/v1/projects/p/global/networks/omb-old",
    },
    "azure": {
        "terraform_operator_ip": "198.51.100.4", "cluster_name": "omb-old",
        "vpc_id": "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/omb-old",
    },
}


def run_deploy(tmp_path, cloud, outputs):
    """Run `make deploy` and return (completed process, {helm --set key: value})."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("terraform", _TERRAFORM), ("kubectl", _KUBECTL), ("helm", _HELM), ("curl", _CURL)):
        path = bin_dir / name
        path.write_text(body)
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
    outputs_file = tmp_path / "outputs.json"
    outputs_file.write_text(json.dumps(outputs))
    helm_args = tmp_path / "helm-args.txt"

    env = dict(os.environ)
    env.update({
        "PATH": f"{bin_dir}:{env['PATH']}",
        "FAKE_TF_OUTPUTS": str(outputs_file),
        "FAKE_HELM_ARGS": str(helm_args),
    })
    proc = subprocess.run(
        ["make", "-C", str(ROOT), "deploy", f"CLOUD={cloud}"],
        env=env, capture_output=True, text=True, timeout=120,
    )
    sets = {}
    if helm_args.exists():
        args = helm_args.read_text().splitlines()
        for flag, value in zip(args, args[1:]):
            if flag in ("--set", "--set-string"):
                key, _, val = value.partition("=")
                sets[key] = val
    return proc, sets


@pytest.mark.parametrize("cloud", ["aws", "gcp", "azure"])
def test_deploy_works_on_a_state_with_none_of_the_new_outputs(tmp_path, cloud):
    proc, sets = run_deploy(tmp_path, cloud, _OLD_OUTPUTS[cloud])

    assert proc.returncode == 0, proc.stderr
    assert sets, "helm upgrade was not run"
    assert sets["controlPlane.network.cloud"] == cloud
    assert sets["controlPlane.network.vpcId"] == _OLD_OUTPUTS[cloud]["vpc_id"]
    assert not any(key.startswith("controlPlane.network.callerCidrs") for key in sets)
    # What deploy passed before is still passed.
    assert "198.51.100.4/32" in sets.values() and "203.0.113.7/32" in sets.values()


def test_deploy_passes_the_network_values_on_aws(tmp_path):
    outputs = dict(_OLD_OUTPUTS["aws"], caller_cidrs=["10.0.2.0/24", "10.0.3.0/24"])

    proc, sets = run_deploy(tmp_path, "aws", outputs)

    assert proc.returncode == 0, proc.stderr
    assert sets["controlPlane.network.cloud"] == "aws"
    assert sets["controlPlane.network.region"] == "us-east-1"
    assert sets["controlPlane.network.vpcId"] == "vpc-0aaa"
    assert sets["controlPlane.network.callerCidrs[0]"] == "10.0.2.0/24"
    assert sets["controlPlane.network.callerCidrs[1]"] == "10.0.3.0/24"
    assert sets["clusterAutoscaler.clusterName"] == "omb-old"


def test_deploy_passes_the_network_values_on_gcp(tmp_path):
    outputs = dict(_OLD_OUTPUTS["gcp"], region="us-central1", caller_cidrs=["10.1.0.0/24", "10.8.0.0/14"])

    proc, sets = run_deploy(tmp_path, "gcp", outputs)

    assert proc.returncode == 0, proc.stderr
    assert sets["controlPlane.network.region"] == "us-central1"
    assert sets["controlPlane.network.callerCidrs[0]"] == "10.1.0.0/24"
    assert sets["controlPlane.network.callerCidrs[1]"] == "10.8.0.0/14"


def test_the_chart_turns_the_values_into_environment_variables():
    if shutil.which("helm") is None:
        pytest.skip("needs helm")
    chart = ROOT / "charts" / "omb"
    if not list((chart / "charts").glob("*.tgz")):
        pytest.skip("chart dependencies not built")

    def render(*sets):
        out = subprocess.run(
            ["helm", "template", "omb", str(chart), "-n", "omb",
             "--show-only", "templates/control-plane/deployment.yaml", *sets],
            capture_output=True, text=True, timeout=120,
        )
        assert out.returncode == 0, out.stderr
        import yaml
        env = yaml.safe_load(out.stdout)["spec"]["template"]["spec"]["containers"][0]["env"]
        return {e["name"]: e.get("value") for e in env}

    env = render(
        "--set", "controlPlane.network.cloud=aws", "--set", "controlPlane.network.region=us-east-1",
        "--set", "controlPlane.network.vpcId=vpc-0aaa",
        "--set", "controlPlane.network.callerCidrs[0]=10.0.2.0/24",
        "--set", "controlPlane.network.callerCidrs[1]=10.0.3.0/24",
    )
    assert env["OMB_CLOUD"] == "aws"
    assert env["OMB_REGION"] == "us-east-1"
    assert env["OMB_VPC_ID"] == "vpc-0aaa"
    assert env["OMB_CALLER_CIDRS"] == "10.0.2.0/24,10.0.3.0/24"

    # Nothing passed, and a release upgraded with --reuse-values from before these values existed.
    for sets in ((), ("--set", "controlPlane.network=null")):
        env = render(*sets)
        assert (env["OMB_CLOUD"], env["OMB_REGION"], env["OMB_VPC_ID"], env["OMB_CALLER_CIDRS"]) == ("", "", "", "")
