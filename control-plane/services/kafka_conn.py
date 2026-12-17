"""Connection settings for aiokafka clients, built from a target's cluster config."""
from typing import Optional


def kafka_client_kwargs(cluster: dict) -> Optional[dict]:
    """Keyword arguments for an aiokafka producer or admin client.

    `cluster` is a stored ClusterConfig dict. Returns None when it has no
    bootstrap servers, so callers can skip the connection.
    """
    bootstrap = (cluster.get("bootstrap_servers") or "").strip()
    if not bootstrap:
        return None

    kwargs: dict = {"bootstrap_servers": bootstrap}

    tls_enabled: bool = cluster.get("tls_enabled", False)
    sasl_enabled: bool = cluster.get("sasl_enabled", False)

    if tls_enabled:
        import ssl  # noqa: PLC0415

        ssl_ctx = ssl.create_default_context()
        if cluster.get("tls_ca_cert"):
            ssl_ctx.load_verify_locations(cadata=cluster["tls_ca_cert"])
        if cluster.get("tls_skip_verify", False):
            ssl_ctx.check_hostname = False
            ssl_ctx.verify_mode = ssl.CERT_NONE
        kwargs["ssl_context"] = ssl_ctx
        kwargs["security_protocol"] = "SASL_SSL" if sasl_enabled else "SSL"
    elif sasl_enabled:
        kwargs["security_protocol"] = "SASL_PLAINTEXT"

    mechanism = cluster.get("sasl_mechanism")
    username = cluster.get("sasl_username")
    password = cluster.get("sasl_password")
    if sasl_enabled and mechanism and username and password:
        # aiokafka accepts "SCRAM-SHA-256", "SCRAM-SHA-512", "PLAIN" directly.
        kwargs["sasl_mechanism"] = mechanism
        kwargs["sasl_plain_username"] = username
        kwargs["sasl_plain_password"] = password

    return kwargs
