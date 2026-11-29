# Private Ubuntu monitoring

This is a separate Prometheus, Node Exporter and Grafana stack on each host.
Prometheus keeps at most 30 days or 5 GB of samples; Grafana and Prometheus
data use Docker volumes. The services listen on loopback only: Grafana
`13000`, Prometheus `19090`, Node Exporter `19100`. No telemetry needs an
external service. Prometheus evaluates the supplied rules, but **does not
send notifications**: configure an Alertmanager and delivery destination
separately before relying on alerts for notification.

These are deployment instructions, not proof of deployment. Check port
availability, back up configuration, and test separately on localhost before
changing server7. The public server shares Apache with other sites.

## Prerequisites on each host

- Ubuntu, Docker Engine with Compose plugin, and permission to use Docker
  (Docker access grants root-equivalent privileges).
- The updated application and `requirements.txt` deployed at
  `/var/www/ihwapp`, its dependencies installed in that application's venv,
  and Apache/mod_wsgi already working. Do not run database migrations.
- Ports 13000, 19090 and 19100 free on loopback; check `ss -ltn`. Local port
  9090 was already occupied during planning and is deliberately not used.
- Apache must serve `/ihwapp` on local HTTP with `ServerName localhost`, or
  HTTPS for `ihw.archiewarnock.net` on server7 with its valid certificate.
  The remote Compose file resolves that name to loopback only inside
  Prometheus's container; HTTPS certificate validation stays enabled.

Deploy the new application code and `deploy/monitoring/` using your normal
reviewed deployment procedure, without deleting unrelated files. Install
dependencies with
`sudo /var/www/ihwapp/venv/bin/pip install -r /var/www/ihwapp/requirements.txt`.
The existing deployment installer uses `rsync --delete` and replaces Apache
configuration; do **not** run it blindly on the shared server.

## Secure the application endpoint

Create separate secrets on **each** host. The following assumes a rootful
Docker Engine and image UIDs 65534 (Prometheus) and 472 (Grafana). It will
fail rather than overwrite existing secrets:

```bash
sudo install -d -o root -g root -m 0700 /etc/ihwapp/monitoring
sudo sh -c 'set -eu; umask 077; set -C; openssl rand -hex 32 > /etc/ihwapp/monitoring/token; openssl rand -hex 32 > /etc/ihwapp/monitoring/grafana-password'
sudo chown 65534:65534 /etc/ihwapp/monitoring/token
sudo chown 472:472 /etc/ihwapp/monitoring/grafana-password
sudo chmod 0400 /etc/ihwapp/monitoring/token /etc/ihwapp/monitoring/grafana-password
sudo install -d -o www-data -g www-data -m 0700 /var/lib/ihwapp/metrics
```

Before adding secrets, protect the existing environment file (the inspected
local file was world-readable):

```bash
sudo chown root:www-data /etc/ihwapp/ihwapp.env
sudo chmod 0640 /etc/ihwapp/ihwapp.env
```

In `/etc/ihwapp/ihwapp.env`, set `API_METRICS_ENABLED=True` and
`PROMETHEUS_MULTIPROC_DIR=/var/lib/ihwapp/metrics`. Set `API_METRICS_TOKEN`
to the contents of `/etc/ihwapp/monitoring/token` without exposing it in
shell history or logs. For a first installation with no existing
`API_METRICS_TOKEN` entry, this appends it without printing it:

```bash
sudo sh -c 'printf "\nAPI_METRICS_TOKEN=%s\n" "$(cat /etc/ihwapp/monitoring/token)" >> /etc/ihwapp/ihwapp.env'
```

Remove any old duplicate settings before adding them: the application uses
the first value it loads, and already-set process environment variables take
precedence. Ensure the env file's owner and mode remain `root:www-data 0640`.
The token is required even for loopback and must not be checked into git.

In the **existing** IHW Apache virtual host, add the following alongside the
existing `WSGIScriptAlias`; apply it to any HTTP/HTTPS vhost that serves the
app. Do not replace server7's shared TLS virtual-host file:

```apache
<Location "/ihwapp/_monitoring/metrics">
    Require local
    WSGIPassAuthorization On
</Location>
```

Back up the edited vhost, run `sudo apache2ctl configtest`, and only on
success use `sudo systemctl reload apache2` to load it and recycle mod_wsgi
workers. A reload is host-wide, although normally graceful; choose a
maintenance window appropriate for the other sites. If the application's
reload mechanism does not recycle its daemon workers, explicitly coordinate
their restart. Never expose the metrics endpoint through a reverse proxy:
the app rejects common forwarding headers, but the Apache restriction and
token are both required.

The multiprocess directory must exist and be configured **before** Django
imports the Prometheus client. Counter and histogram files from workers are
intentionally retained across graceful reloads so still-active workers do
not lose data. Monitor its disk use. Do not delete files while any IHW
mod_wsgi worker is running: even a graceful reload can leave old workers
serving requests. To reset it, schedule downtime, stop all IHW workers,
verify none remain, remove only its metric files, and restart the app;
this resets counters. Do not automate cleanup on reload or remove the
directory for unrelated services.

## Start the independent stacks

On localhost, in `/var/www/ihwapp/deploy/monitoring`:

```bash
docker compose config --quiet
docker compose up -d
docker compose ps
```

On server7, from the same directory:

```bash
PROMETHEUS_CONFIG=./prometheus-server7.yml docker compose config --quiet
PROMETHEUS_CONFIG=./prometheus-server7.yml docker compose up -d
PROMETHEUS_CONFIG=./prometheus-server7.yml docker compose ps
```

Subsequent server7 Compose commands should retain the same
`PROMETHEUS_CONFIG` setting. Check `http://127.0.0.1:19090/targets` on each
host: `ihw-api`, `node` and `prometheus` must all be UP. Make API requests,
then verify the IHW dashboard at `http://127.0.0.1:13000/`. The initial
Grafana login is `admin`; the password is in the host's protected
`grafana-password` file. Change it after first login. The password file is
only used when Grafana initializes a fresh data volume.

For production viewing from the workstation, forward a *different* local port
so the independent local Grafana remains available:

```bash
ssh -N -L 127.0.0.1:13001:127.0.0.1:13000 server7.archiewarnock.net
```

Open `http://127.0.0.1:13001/`. Verify that a request to the production metrics
path from a non-loopback client is denied and that a loopback request without
the token is denied. Check `ss -ltn` to confirm all three monitoring ports
are bound only to loopback. `docker compose logs` and the existing Apache
error log provide troubleshooting; do not paste secret files into logs.

## Operations

Inspect alerts under Prometheus `/alerts`; no email or other notifications
are delivered until an Alertmanager and its receiver are configured and
tested. Review slow requests and errors in the existing Apache/application
logs; this stack does not collect those logs.

Back up the Grafana data volume, Prometheus data volume (use a Prometheus TSDB
snapshot or stop Prometheus for a consistent copy), configuration, and
protected secrets separately. Protect backup permissions and verify restores.
To upgrade, back up first, review release notes, update pinned image tags,
run `docker compose pull` and `docker compose up -d`, and check targets and
dashboard. Roll back by restoring the prior image tags and, if necessary,
the backups. `docker compose down` stops the stack without deleting volumes;
do not use `down -v` unless you intend to delete its monitoring data.
To disable application instrumentation, set `API_METRICS_ENABLED=False`
and gracefully recycle the app; do not remove its multiprocess files while
workers remain active.
