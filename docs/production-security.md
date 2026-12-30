# Production security

The production Compose override is opt-in. Set WATCH_GRAFANA_ADMIN_PASSWORD before invoking Compose with the override. Keep host ports bound to loopback. The override does not provide TLS, multi-user authorization or tenant isolation. To receive events from other machines over TLS, use the [remote collector guide](remote-collector.md).

For direct collector execution, WATCH_COLLECTOR_TOKENS_FILE can point to a restricted UTF-8 JSON file containing the application-to-token mapping. Unset WATCH_COLLECTOR_TOKENS when using this option. The default Compose configuration still requires the environment variable; do not assume it uses file-based secrets.

Validate the override with docker compose config and run the integration tests before deployment. Review resource limits against expected workloads. Back up the SQLite database using its online backup mechanism and test restoration. Do not expose the demonstration dashboard to an untrusted network.
