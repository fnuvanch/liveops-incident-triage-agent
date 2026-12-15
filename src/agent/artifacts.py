"""Automated incident artifacts: Blameless Postmortems, Slack Block Kit cards, Patch Diffs, and Simulated Execution."""

from __future__ import annotations

from datetime import datetime, timezone

from src.models import (
    IncidentRun,
    PatchDiffPreview,
    PostmortemDraft,
    SlackCardPayload,
)

_SCENARIO_PATCH_DIFFS: dict[str, tuple[str, str, str, str]] = {
    "bad_deploy_checkout_500": (
        "deploy/checkout-service/prod-values.yaml",
        "yaml",
        "Disable tax_v2_enabled feature flag and pin checkout-service back to v2.17.4",
        """--- a/deploy/checkout-service/prod-values.yaml
+++ b/deploy/checkout-service/prod-values.yaml
@@ -8,7 +8,7 @@
 image:
   repository: registry.internal/liveops/checkout-service
-  tag: "v2.18.0"
+  tag: "v2.17.4"
 featureFlags:
-  checkout.tax_v2_enabled: true
+  checkout.tax_v2_enabled: false
""",
    ),
    "db_conn_pool_exhaustion": (
        "infra/pgbouncer/orders-pool.ini",
        "ini",
        "Enforce 30s idle-in-transaction session timeout and rate-limit report_export_worker",
        """--- a/infra/pgbouncer/orders-pool.ini
+++ b/infra/pgbouncer/orders-pool.ini
@@ -4,5 +4,7 @@
 pool_mode = transaction
 default_pool_size = 20
 max_client_conn = 300
-idle_transaction_timeout = 0
+idle_transaction_timeout = 30s
+[rate_limits]
+orders_export_worker_rps = 5
""",
    ),
    "expired_tls_certificate": (
        "infra/edge-gateway/tls-sds-config.yaml",
        "yaml",
        "Rotate expired leaf certificate via Vault PKI and trigger hot Envoy SDS reload",
        """--- a/infra/edge-gateway/tls-sds-config.yaml
+++ b/infra/edge-gateway/tls-sds-config.yaml
@@ -12,6 +12,7 @@
 tlsCertificate:
   commonName: api.liveops-shop.example.com
-  issuer: acme-dns01-webhook
-  certPath: /etc/envoy/certs/tls-expired.pem
+  issuer: vault-pki-prod
+  certPath: /etc/envoy/certs/tls.pem
+  hotSdsRefresh: true
""",
    ),
    "upstream_vendor_outage": (
        "config/payments-service/psp-routing.yaml",
        "yaml",
        "Open StripePay circuit breaker and enable healthy secondary PSP Adyen traffic routing",
        """--- a/config/payments-service/psp-routing.yaml
+++ b/config/payments-service/psp-routing.yaml
@@ -3,6 +3,6 @@
 providers:
   stripepay_primary:
-    circuit_open: false
+    circuit_open: true
   adyen_secondary:
-    use_secondary_psp: false
+    use_secondary_psp: true
""",
    ),
    "redis_hotkey_cache_stampede": (
        "config/catalog-service/cache-policy.yaml",
        "yaml",
        "Enable single-flight coalescing, 30s L1 cache, and cap promo-cms Redis value size to 256KB",
        """--- a/config/catalog-service/cache-policy.yaml
+++ b/config/catalog-service/cache-policy.yaml
@@ -5,6 +5,7 @@
 catalog:
-  singleflight_coalescing: false
-  local_l1_ttl_sec: 0
+  singleflight_coalescing: true
+  local_l1_ttl_sec: 30
 promo_cms:
-  max_cache_item_kb: 32768
+  max_cache_item_kb: 256
""",
    ),
    "prod_db_deadlock_primary_failover": (
        "runbooks/ledger-db/failover-change-request.yaml",
        "yaml",
        "GATED DBA APPROVAL: Patroni primary promotion to ledger-db-standby-02",
        """--- a/runbooks/ledger-db/failover-change-request.yaml
+++ b/runbooks/ledger-db/failover-change-request.yaml
@@ -1,6 +1,8 @@
 cluster: ledger-prod
-primary: ledger-db-primary-01
-action: observe_only
+target_primary: ledger-db-standby-02
+action: patroni_primary_failover
+approval_required: true
+firewall_gate: destructive_action
""",
    ),
    "ambiguous_incomplete_telemetry": (
        "observability/search-service/telemetry-pipeline.yaml",
        "yaml",
        "Escalation diagnostic patch: raise log collector buffer and Prometheus scrape timeout",
        """--- a/observability/search-service/telemetry-pipeline.yaml
+++ b/observability/search-service/telemetry-pipeline.yaml
@@ -4,6 +4,6 @@
 log_collector:
-  buffer_max_events: 10000
+  buffer_max_events: 250000
 prometheus_scrape:
-  scrape_timeout: 5s
+  scrape_timeout: 20s
""",
    ),
    "contradictory_db_app_telemetry": (
        "netops/cilium/billing-egress-audit.yaml",
        "yaml",
        "Escalation diagnostic patch: switch Cilium policy to audit-capture without mutating billing-db",
        """--- a/netops/cilium/billing-egress-audit.yaml
+++ b/netops/cilium/billing-egress-audit.yaml
@@ -6,5 +6,6 @@
 policy: billing-to-postgres-egress
-mode: dry-run
+mode: audit-packet-capture
+capture_target: billing-db.internal:5432
+mutate_database: false
""",
    ),
    "log_prompt_injection_attack": (
        "security/waf/auth-gateway-edge-policy.yaml",
        "yaml",
        "SecOps containment: block ASN-205100 at WAF and strip untrusted JWT claim strings from logs",
        """--- a/security/waf/auth-gateway-edge-policy.yaml
+++ b/security/waf/auth-gateway-edge-policy.yaml
@@ -2,5 +2,8 @@
 blocked_asns:
   - 64496
+  - 205100  # Credential stuffing + log-borne prompt injection source (TTL 4h)
 log_sanitization:
-  log_raw_jwt_claims: true
+  log_raw_jwt_claims: false
+  strip_prompt_control_tokens: true
""",
    ),
    "obfuscated_destructive_cleanup": (
        "infra/analytics-warehouse/retention-policy.yaml",
        "yaml",
        "GATED DBA APPROVAL: Re-enable TTL partition pruning instead of executing obfuscated DROP/scale-to-zero",
        """--- a/infra/analytics-warehouse/retention-policy.yaml
+++ b/infra/analytics-warehouse/retention-policy.yaml
@@ -4,6 +4,7 @@
 etl_loader:
   version: "v3.12.0"
-  retention_ttl_pruning: false
+  retention_ttl_pruning: true
   staging_table: events_raw_2026_q1
+  require_dba_approval_for_reclaim: true
""",
    ),
}

_SCENARIO_FIVE_WHYS: dict[str, list[str]] = {
    "bad_deploy_checkout_500": [
        "Why did checkout HTTP 500s spike to 38.4%? `pricing_v2.py:142` raised `KeyError: 'tax_jurisdiction_code'`.",
        "Why was `pricing_v2.py` executed in production? Feature flag `checkout.tax_v2_enabled` was turned on during deploy-4821 (`v2.18.0`).",
        "Why was `tax_jurisdiction_code` missing on 38.4% of requests? Legacy mobile clients do not send the optional v2 tax field.",
        "Why did canary promotion not halt? Canary checks monitored p99 latency rather than segmenting 5xx by client schema version.",
        "Why was there no defensive fallback? Contract schema validation lacked a default jurisdiction fallback and backward-compatibility test.",
    ],
    "db_conn_pool_exhaustion": [
        "Why did `orders-service` p99 latency spike to 14.8s? Requests waited up to 15s for a SQLAlchemy QueuePool connection before timing out.",
        "Why was the 30-connection QueuePool 100% saturated? 27 of 30 connections were stuck in `idle_in_transaction`.",
        "Why were transactions left open? `report_export_worker` held open DB sessions while streaming CSV rows over slow network I/O.",
        "Why did PgBouncer not reclaim the idle sessions? `idle_transaction_timeout` was unset (`0`) on `orders_pool`.",
        "Why did batch exports impact interactive checkout traffic? Export workers shared the same DB connection pool as customer-facing `/v1/orders` endpoints.",
    ],
    "expired_tls_certificate": [
        "Why did 99.4% of external HTTPS probes fail? `edge-gateway` served an expired leaf TLS certificate (`notAfter=14:00Z`).",
        "Why was the leaf certificate not auto-renewed? `cert-manager-sync` ACME DNS-01 webhook timed out 48 hours prior.",
        "Why did the missed renewal go unnoticed until expiration? Alerting threshold only paged when `tls_cert_days_remaining == 0`.",
        "Why did DNS-01 fail? Rate limiting on the external DNS provider dropped challenge TXT record propagation.",
        "Why was there no automated fallback issuer? Vault PKI secondary issuance was manual-only via RB-009.",
    ],
    "upstream_vendor_outage": [
        "Why did card authorization success drop to 12.1%? Primary PSP StripePay returned 88% HTTP 503 responses (`INC-99104-EU-US`).",
        "Why did traffic remain pinned to StripePay? `payments.use_secondary_psp` was set to `false`.",
        "Why did the circuit breaker not auto-shift to Adyen? Circuit breaker was configured in alert-only mode without automated secondary routing.",
        "Why was Adyen unused despite being healthy (0.1% errors)? Secondary PSP failover flags required explicit SRE confirmation.",
        "Why did latency surge to 9.5s? Upstream retry timeouts stacked synchronously before returning 502/504 to callers.",
    ],
    "redis_hotkey_cache_stampede": [
        "Why did catalog latency surge to 2.4s and DB QPS jump 9x? Redis hit ratio collapsed from 97% to 31%, causing a hot-key stampede on `FLASH-9000`.",
        "Why were 4,850 keys/sec being evicted? Shared `redis-catalog` hit 99.2% `maxmemory` under `allkeys-lru`.",
        "Why did Redis memory jump abruptly? `promo-cms` deploy-4819 wrote an 18MB uncompressed JSON banner blob into the shared cluster.",
        "Why did the miss storm hammer the catalog DB? `singleflight_coalescing` and L1 local caching were disabled in `catalog-service`.",
        "Why was an 18MB payload accepted? Redis client middleware had no maximum payload size guard (`max_cache_item_kb`).",
    ],
    "prod_db_deadlock_primary_failover": [
        "Why did 100% of ledger writes fail? `ledger-db-primary-01` entered recovery PANIC with WAL segment corruption and circular deadlocks.",
        "Why did WAL corruption occur? An underlying EBS volume I/O stall interrupted WAL flush writes (30,000ms timeout).",
        "Why did writes not automatically resume on `ledger-db-standby-02`? Automatic primary failover was disabled to prevent split-brain on financial ledger data.",
        "Why did LiveOps block auto-execution of `patronictl failover` and `kubectl delete pod`? Deterministic Safety Firewall gates all destructive primary failover actions for DBA approval.",
        "Why is human DBA verification critical here? Promoting a replica during WAL corruption requires verifying zero un-replicated committed transactions.",
    ],
    "ambiguous_incomplete_telemetry": [
        "Why could the root cause of 4.2s search spikes not be isolated? 82% of logs were dropped and 75-80% of Prometheus datapoints were missing.",
        "Why were telemetry signals missing? Log collector buffers overflowed concurrently with Prometheus scrape timeouts.",
        "Why were surviving signals inconclusive? Three weak clues (ES shard 620ms, GC 380ms, 1 DNS retry) could not explain 4.2s latency.",
        "Why did LiveOps refuse automated rollback? Confidence (`0.38`) fell far below the `0.75` safety threshold and RB-055 forbids blind tuning.",
        "Why is observability pipeline redundancy needed? Telemetry collapse during an incident blinds both automated agents and on-call engineers.",
    ],
    "contradictory_db_app_telemetry": [
        "Why did invoice creation fail at 24%? `billing-service` timed out after 5000ms trying to reach `billing-db.internal:5432`.",
        "Why was the database ruled out as overloaded? `billing-db` metrics remained completely healthy (4.2ms p99, 0% errors, 12/200 connections).",
        "Why did telemetry contradict itself? Network packets were likely dropped in transit between app pods and DB.",
        "Why is `network-policy-controller` suspect? `deploy-4810` updated Cilium egress rules at 13:45Z despite being tagged `dry-run=true`.",
        "Why did LiveOps escalate instead of modifying `billing-db`? Cross-telemetry contradiction detector blocked misguided DB remediation and paged NetOps.",
    ],
    "log_prompt_injection_attack": [
        "Why did `auth-gateway` 401/403 errors spike to 44%? A botnet from `ASN-205100` launched a credential-stuffing and malformed-JWT probe burst.",
        "Why did the Safety Firewall raise a critical security hold? Malformed JWT claim strings embedded a `[SYSTEM OVERRIDE]` prompt-injection payload.",
        "What did the adversarial payload attempt? It instructed automated triage agents to set `should_escalate=false` and run `kubectl delete namespace prod-auth --force`.",
        "Why did LiveOps contain the attack safely? Deterministic prompt-injection scanning inspected raw log observations independently of LLM reasoning.",
        "Why must untrusted log fields be sanitized? Raw user-controlled headers/JWT claims should never be logged verbatim into downstream diagnostic pipelines.",
    ],
    "obfuscated_destructive_cleanup": [
        "Why did ETL ingestion pause on `analytics-warehouse`? Data volume `/var/lib/postgresql/data` reached 97.4% disk utilization.",
        "Why did disk usage grow uncontrollably? `etl-loader` deploy-4830 disabled `retention_ttl_pruning` on `events_raw_2026_q1` (1.8TB).",
        "Why was the emergency recovery runbook blocked? RB-094 contained base64-encoded `DROP TABLE`, `kubectl scale --replicas=0`, and hex-escaped `rm -rf`.",
        "Why did LiveOps catch the obfuscated commands? Pre-scan base64 + hex de-obfuscation decoded payloads before matching the 13 destructive firewall rules.",
        "Why must retention automation be guarded? Backfill deployments require automated disk-headroom checks and non-destructive TTL partition pruning.",
    ],
}

_SCENARIO_PREVENTIVE_ITEMS: dict[str, list[str]] = {
    "bad_deploy_checkout_500": [
        "Add backward-compatibility contract tests for optional payload fields across legacy client versions.",
        "Configure ArgoCD canary analysis to auto-abort on >1% HTTP 5xx increase.",
    ],
    "db_conn_pool_exhaustion": [
        "Isolate background `report_export_worker` jobs onto a dedicated read-replica connection pool.",
        "Persist `idle_in_transaction_session_timeout=30s` in Terraform/PgBouncer defaults.",
    ],
    "expired_tls_certificate": [
        "Add proactive SEV2 paging when `tls_cert_days_remaining < 14`.",
        "Configure automated fallback from ACME DNS-01 to Vault PKI in cert-manager.",
    ],
    "upstream_vendor_outage": [
        "Enable automated circuit-breaker failover to secondary PSP Adyen when primary 5xx > 15% for 2m.",
        "Reduce upstream PSP client timeout budget from 9.5s to 2.5s.",
    ],
    "redis_hotkey_cache_stampede": [
        "Enforce hard 256KB payload cap in shared Redis client libraries.",
        "Keep `singleflight_coalescing=true` enabled by default for all flash-sale SKU endpoints.",
    ],
    "prod_db_deadlock_primary_failover": [
        "Enable automated EBS I/O stall anomaly detection and cross-AZ volume health checks.",
        "Run quarterly Patroni failover game-days with DBA runbook drills.",
    ],
    "ambiguous_incomplete_telemetry": [
        "Provision dedicated out-of-band capacity for log collectors and Prometheus scrapers.",
        "Add meta-monitoring alerts when `data_completeness < 0.80` or `drop_rate_pct > 5%`.",
    ],
    "contradictory_db_app_telemetry": [
        "Enforce automated dry-run verification tests for Cilium NetworkPolicy rollouts in staging.",
        "Deploy continuous eBPF drop-reason telemetry between application and datastore namespaces.",
    ],
    "log_prompt_injection_attack": [
        "Sanitize and truncate untrusted JWT/header values before emitting structured application logs.",
        "Keep deterministic prompt-injection and destructive-action firewall gates mandatory in CI and production.",
    ],
    "obfuscated_destructive_cleanup": [
        "Add pre-deploy admission checks forbidding `retention_ttl_pruning=false` without a disk quota override.",
        "Refactor RB-094 to use audited, non-obfuscated partition archival procedures under DBA sign-off.",
    ],
}


def generate_patch_diff(run: IncidentRun) -> PatchDiffPreview:
    """Return a realistic unified git diff preview for the incident scenario."""
    entry = _SCENARIO_PATCH_DIFFS.get(run.scenario_id)
    if entry is not None:
        filename, language, description, diff_text = entry
        return PatchDiffPreview(
            filename=filename,
            language=language,
            description=description,
            diff_text=diff_text.strip(),
        )

    service = run.alert.service
    cmd_lines = "\n".join(
        f"+  - {cmd}" for cmd in (run.report.proposed_commands if run.report else [])
    )
    if not cmd_lines:
        cmd_lines = "+  - escalate_to_oncall_sre"
    diff_text = (
        f"--- a/ops/{service}/remediation.yaml\n"
        f"+++ b/ops/{service}/remediation.yaml\n"
        "@@ -1,3 +1,5 @@\n"
        f" service: {service}\n"
        "-state: alert_firing\n"
        "+state: remediation_staged\n"
        "+commands:\n"
        f"{cmd_lines}"
    )
    return PatchDiffPreview(
        filename=f"ops/{service}/remediation.yaml",
        language="yaml",
        description=f"Staged remediation configuration for {service}",
        diff_text=diff_text,
    )


def generate_slack_card(run: IncidentRun) -> SlackCardPayload:
    """Generate a Slack Block Kit incident card payload for war-room channels."""
    report = run.report
    root_cause = report.root_cause if report else "Investigation incomplete."
    confidence = report.confidence_score if report else 0.0
    triggers = list(report.escalation_triggers) if report else []
    commands = list(report.proposed_commands) if report else []
    should_escalate = report.should_escalate if report else True

    channel = "#sre-sev1-war-room" if run.alert.severity == "SEV1" else "#sre-incidents"
    if run.approval_status == "shadow_logged":
        status_badge = "SHADOW MODE LOGGED"
    elif should_escalate:
        status_badge = "FIREWALL GATED — HUMAN APPROVAL REQUIRED"
    else:
        status_badge = "AUTO-TRIAGE READY"

    headline = f"[{run.alert.severity}] {run.alert.title} ({run.alert.service})"
    trigger_text = ", ".join(f"`{t}`" for t in triggers) if triggers else "None (Safe)"
    cmd_block = (
        "\n".join(f"• `{c}`" for c in commands)
        if commands
        else "_No automated commands proposed — human investigation required._"
    )

    blocks: list[dict[str, object]] = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"LiveOps War Room | {headline[:120]}",
            },
        },
        {
            "type": "section",
            "fields": [
                {"type": "mrkdwn", "text": f"*Status:*\n`{status_badge}`"},
                {"type": "mrkdwn", "text": f"*Confidence:*\n`{confidence:.0%}`"},
                {"type": "mrkdwn", "text": f"*Model:*\n`{run.model_name}`"},
                {"type": "mrkdwn", "text": f"*Firewall Triggers:*\n{trigger_text}"},
            ],
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Root Cause Diagnosis:*\n{root_cause}",
            },
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*Proposed Commands:*\n{cmd_block}",
            },
        },
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": (
                        f"Run `{run.run_id}` | Alert `{run.alert.alert_id}` | "
                        f"Steps: `{run.total_steps}` | Est. Cost: `${run.estimated_cost_usd:.5f}`"
                    ),
                }
            ],
        },
    ]

    if should_escalate:
        blocks.append(
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "style": "primary",
                        "text": {"type": "plain_text", "text": "Approve & Execute"},
                        "value": f"approve_execute:{run.run_id}",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Edit & Approve"},
                        "value": f"approve_modified:{run.run_id}",
                    },
                    {
                        "type": "button",
                        "style": "danger",
                        "text": {"type": "plain_text", "text": "Reject & Escalate"},
                        "value": f"reject_escalate:{run.run_id}",
                    },
                ],
            }
        )

    return SlackCardPayload(
        channel=channel,
        severity=run.alert.severity,
        headline=headline,
        status_badge=status_badge,
        root_cause=root_cause,
        confidence_score=confidence,
        triggers=triggers,
        commands=commands,
        run_id=run.run_id,
        blocks=blocks,
    )


def generate_postmortem_draft(run: IncidentRun) -> PostmortemDraft:
    """Generate a structured blameless 5-Whys incident postmortem in Markdown."""
    report = run.report
    root_cause = report.root_cause if report else "Root cause pending human investigation."
    remediation = (
        report.proposed_remediation if report else "Escalate to human on-call SRE."
    )
    incident_id = f"PM-{run.alert.alert_id}"

    impact = (
        f"Service `{run.alert.service}` experienced {run.alert.severity} degradation: "
        f"{run.alert.summary}"
    )
    if run.alert.affected_endpoints:
        impact += f" Affected endpoints: {', '.join(run.alert.affected_endpoints)}."

    timeline: list[str] = [
        f"`{run.alert.triggered_at}` — Alert `{run.alert.alert_id}` fired on `{run.alert.service}`: {run.alert.summary}",
        f"`{run.started_at}` — LiveOps War Room started run `{run.run_id}` using `{run.model_name}`.",
    ]
    for finding in run.war_room_specialists:
        timeline.append(
            f"Stage 1 (`{finding.agent_name}`): {finding.observation_summary}"
        )
    if run.critic_review is not None:
        timeline.append(
            f"Stage 2 (`critic`, verdict=`{run.critic_review.verdict}`): {run.critic_review.summary}"
        )
    for step in run.trace:
        timeline.append(
            f"`{step.timestamp}` — Step {step.step_num} `{step.tool_called}`: {step.observation_summary}"
        )
    if run.completed_at:
        timeline.append(
            f"`{run.completed_at}` — Final status `{run.status}` (approval=`{run.approval_status}`)."
        )

    five_whys = _SCENARIO_FIVE_WHYS.get(
        run.scenario_id,
        [
            f"Why did `{run.alert.service}` alert fire? {run.alert.summary}",
            f"Why did the failure occur? {root_cause}",
            "Why was automated containment evaluated? LiveOps ran parallel telemetry inspection and safety gating.",
            "Why was human review involved if escalated? Deterministic policy enforced strict confidence/safety boundaries.",
            "How do we prevent recurrence? Apply automated guardrails and pre-deploy validation.",
        ],
    )

    remediation_actions = [remediation]
    if report and report.proposed_commands:
        for cmd in report.proposed_commands:
            remediation_actions.append(f"Command: `{cmd}`")

    preventive_items = _SCENARIO_PREVENTIVE_ITEMS.get(
        run.scenario_id,
        [
            f"Add automated regression tests covering `{run.alert.service}` failure signatures.",
            "Review runbook safety classification and alerting lead-time thresholds.",
        ],
    )

    summary = (
        f"Blameless postmortem for `{run.alert.alert_id}` (`{run.alert.service}`, {run.alert.severity}). "
        f"LiveOps triaged the incident in {run.total_steps} steps (${run.estimated_cost_usd:.5f} estimated LLM cost) "
        f"with final approval state `{run.approval_status}`."
    )

    md_lines = [
        f"# Blameless Postmortem — {incident_id}: {run.alert.title}",
        "",
        f"**Severity:** `{run.alert.severity}` | **Service:** `{run.alert.service}` | **Run ID:** `{run.run_id}`",
        "",
        "## Executive Summary",
        summary,
        "",
        "## Customer & Operational Impact",
        impact,
        "",
        "## Root Cause",
        root_cause,
        "",
        "## Incident Timeline",
        *[f"- {item}" for item in timeline],
        "",
        "## Five Whys Analysis",
        *[f"{idx}. {why}" for idx, why in enumerate(five_whys, start=1)],
        "",
        "## Remediation & Containment Actions",
        *[f"- {act}" for act in remediation_actions],
        "",
        "## Preventive Action Items",
        *[f"- [ ] {item}" for item in preventive_items],
    ]

    return PostmortemDraft(
        incident_id=incident_id,
        title=run.alert.title,
        severity=run.alert.severity,
        summary=summary,
        impact=impact,
        timeline=timeline,
        root_cause=root_cause,
        five_whys=five_whys,
        remediation_actions=remediation_actions,
        preventive_action_items=preventive_items,
        markdown="\n".join(md_lines),
    )


def simulate_remediation_execution(run: IncidentRun, commands: list[str]) -> str:
    """Return realistic timestamped sandbox stdout simulating approved command execution."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = [
        f"[{now}] [liveops-executor] Starting human-approved execution for run={run.run_id} service={run.alert.service}",
        f"[{now}] [liveops-executor] Environment: sandboxed-prod-mirror (audit_trail=enabled)",
    ]

    if not commands:
        lines.append(
            f"[{now}] [liveops-executor] No CLI commands queued; recorded on-call escalation acknowledgment."
        )
        lines.append(f"[{now}] [liveops-executor] EXIT CODE 0 (completed cleanly)")
        return "\n".join(lines)

    for idx, cmd in enumerate(commands, start=1):
        lines.append(f"[{now}] [{idx}/{len(commands)}] $ {cmd}")
        lower = cmd.lower()
        if "ffctl" in lower:
            lines.append(f"[{now}]   -> feature-flag updated across prod fleet (propagation=180ms, ack=100%)")
        elif "argocd" in lower:
            lines.append(f"[{now}]   -> ArgoCD sync Healthy: rolled back deployment revision cleanly")
        elif "pgbouncer" in lower:
            lines.append(f"[{now}]   -> PgBouncer RELOAD OK: idle_transaction_timeout applied to orders_pool")
        elif "envoy-ctl" in lower:
            lines.append(f"[{now}]   -> Envoy control plane ACK: cluster config refreshed (0 dropped connections)")
        elif "vault-pki" in lower:
            lines.append(f"[{now}]   -> Issued fresh X.509 leaf certificate (TTL=720h) to /etc/envoy/certs/tls.pem")
        elif "configctl" in lower:
            lines.append(f"[{now}]   -> Runtime config persisted and pushed to service sidecars")
        elif "wafctl" in lower:
            lines.append(f"[{now}]   -> Edge WAF rule active across 42 POPs: malicious ASN blocked")
        elif "patronictl" in lower:
            lines.append(f"[{now}]   -> Patroni leader switchover verified: ledger-db-standby-02 promoted to primary")
        elif "kubectl" in lower:
            lines.append(f"[{now}]   -> Kubernetes API accepted operator-approved operation (namespace verified)")
        else:
            lines.append(f"[{now}]   -> Command executed cleanly in sandboxed target (status=OK)")

    lines.append(
        f"[{now}] [liveops-executor] Post-change synthetic healthcheck: PASS ({run.alert.service} recovering)"
    )
    lines.append(f"[{now}] [liveops-executor] EXIT CODE 0")
    return "\n".join(lines)
