# Reviewer API host deployment runbook

This is an operator checklist for the reference systemd/Nginx templates. It does
not configure Entra, AWS, DNS, certificates, firewall rules, or GitHub
environment secrets. Keep the API disabled until every release gate in
[production acceptance](../docs/production-acceptance.md) is evidenced.

## Host prerequisites

- A supported Linux host with systemd, Nginx, Python 3.11+, and outbound HTTPS
  access to the configured Entra issuer/JWKS endpoints.
- A dedicated bd-master system user and group with no interactive shell.
- Application code and virtual environment installed read-only under
  /opt/bd-master; the service user must not be able to modify code.
- A restored, intact SQLite database under /var/lib/bd-master, owned by
  bd-master:bd-master, mode 0600. The directory must be owned by the
  service account and not group/world writable; systemd creates it with mode
  0700.
- No analyst account may read the database, backup, environment file, or
  service process memory.

## Configure without enabling

1. Review systemd/bd-master-reviewer-api.service.example and install it as
   /etc/systemd/system/bd-master-reviewer-api.service.
2. Copy systemd/reviewer-api.env.example to
   /etc/bd-master/reviewer-api.env; replace every placeholder with verified
   tenant/app-registration values. Keep BD_REVIEW_API_ENABLED=false.
3. Set the environment file owner/mode to root:bd-master / 0640. It must
   contain no access tokens, client secrets, database passphrases, or AWS
   credentials.
4. Restore the production database from the protected encrypted state process.
   Provision any required decryption key to the host only through the approved
   secret manager and recovery procedure; the GitHub Actions environment
   secret is not automatically available on the host. Do not transfer keys
   through shell history, tickets, chat, or command-line arguments. Do not
   start the API against a missing or newly created empty database.
5. Create the Entra API app registration, single-tenant audience, approved
   client application allowlist, reviewer app role, dedicated bootstrap role,
   and required Conditional Access authentication context. Verify MFA and
   token issuance against the actual tenant.
6. Configure Nginx using nginx/reviewer-api.conf.example; replace hostname
   and certificate paths. Configure certificate issuance/renewal and trusted
   ingress/firewall policy. The API port must not be externally reachable;
   Nginx is the only supported network ingress, while local access remains
   protected by bearer authentication and host account isolation.
7. Validate the configuration files with systemd-analyze verify and
   nginx -t. Do not enable or start the service yet.

## First-administrator bootstrap

1. Confirm the database is the restored production database and that the
   reviewer registry is empty.
2. Run python -m bd_master.bootstrap_reviewers from a protected administrator
   terminal under the service account. It prompts for two separately
   authenticated Entra access tokens without echo; do not pass tokens as
   arguments, environment variables, shell history, or workflow inputs.
3. Use the dedicated bootstrap app role and required authentication context.
   The two tokens must resolve to distinct human principals in the same tenant.
4. Verify exactly two initial administrators and their minimum capabilities
   exist. Confirm two bootstrap audit-outbox events are pending delivery.
5. Remove the dedicated bootstrap role assignment after bootstrap and record
   the change under the organization's access-control process.

## Activation gate

Only after independent approval of the full production acceptance checklist:

1. Change BD_REVIEW_API_ENABLED=true in the protected environment file.
2. Reload systemd and start the service.
3. Confirm the API listens only on 127.0.0.1:8765; confirm the host firewall
   does not expose that port.
4. Confirm HTTPS ingress, certificate chain, rate limits, request-size limits,
   and authentication failures behave as expected.
5. Verify /health returns only {"status":"ok"} and does not expose
   database or identity details.
6. Perform a maker/checker canary with two distinct authorized reviewers.
   Verify the state change, immutable review request, idempotency response,
   audit-outbox event, remote Object Lock receipt, and alerting end-to-end.
7. Confirm rollback by disabling the API flag and stopping the service. Do not
   enable discovery schedules or automated outreach as part of reviewer API
   activation.

## Operations

- Monitor journalctl -u bd-master-reviewer-api and Nginx error/access logs.
  Ensure log formats never include Authorization headers or request bodies.
- Alert on service restarts, authentication/authorization denials, 4xx/5xx
  spikes, database integrity failures, outbox backlog, delivery retries,
  dead-letter events, and missing remote audit acknowledgements.
- Rotate Entra assignments and AWS workload identity through the approved
  change process. Never rotate the state encryption key without a tested
  backup/restore procedure.
- Perform isolated database and audit-trail restore drills on a documented
  cadence. Keep the off-site audit account and backup account independently
  administered.
