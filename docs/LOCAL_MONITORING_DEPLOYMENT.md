# Local monitoring deployment

These instructions are for localhost only. They do not change server7 or run
database migrations. The inventory reflects the local inspection on
2026-11-29; recheck it before deploying.

## Localhost inventory

The Apache application returned HTTP 500 because its virtual environment
contained Python 3.12 packages, while Apache/mod_wsgi used Python 3.14.

Missing or needing repair:

- A working Python 3.14 application environment, including Django and
  `prometheus-client`.
- The committed monitoring application code and deployment files under
  `/var/www/ihwapp`.
- Prometheus, Node Exporter, and Grafana container images.
- Monitoring secrets, multiprocess metrics directory, and Apache endpoint
  configuration.

Already present: Docker and Compose, Apache/mod_wsgi, MariaDB, OpenSSL, curl,
Git, rsync, Python venv tools, and required build libraries. Docker was
accessible to the current user. Ports 13000, 19090, and 19100 were free;
port 9090 was already occupied.

**Security:** Both `/etc/ihwapp/ihwapp.env` and the existing Apache vhost
contained credentials and were world-readable. Restrict them and consider
rotating those credentials.

## Deployment

Run these commands on localhost from the repository root.

### 1. Back up and deploy the committed files

This overwrites matching application files but does not delete unrelated
files. Choose a maintenance window: the app may be briefly unavailable during
deployment.

```bash
cd /home/warnock/dev/IHWProj/IHWWebApp

sudo tar -czf /var/backups/ihwapp-before-monitoring.tar.gz \
  -C /var/www/ihwapp IHWApp requirements.txt deploy

sudo cp -a /etc/apache2/sites-available/ihwapp.conf \
  /etc/apache2/sites-available/ihwapp.conf.before-monitoring

git archive HEAD IHWApp deploy/monitoring requirements.txt \
  | sudo tar -xf - -C /var/www/ihwapp
```

### 2. Create a fresh Python 3.14 environment

The old environment is preserved for rollback.

```bash
sudo /usr/bin/python3 -m venv /var/www/ihwapp/venv-py314
sudo /var/www/ihwapp/venv-py314/bin/python -m pip install \
  -r /var/www/ihwapp/requirements.txt
sudo /var/www/ihwapp/venv-py314/bin/python -m pip check
```

This downloads Python dependencies and the Git-pinned Halley Tracker. Stop if
installation or `pip check` fails.

### 3. Create secrets and secure configuration

These commands intentionally fail rather than overwrite existing secrets:

```bash
sudo install -d -o root -g root -m 0700 /etc/ihwapp/monitoring
sudo sh -c 'set -eu; umask 077; set -C; openssl rand -hex 32 > /etc/ihwapp/monitoring/token; openssl rand -hex 32 > /etc/ihwapp/monitoring/grafana-password'
sudo chown 65534:65534 /etc/ihwapp/monitoring/token
sudo chown 472:472 /etc/ihwapp/monitoring/grafana-password
sudo chmod 0400 /etc/ihwapp/monitoring/token /etc/ihwapp/monitoring/grafana-password
sudo install -d -o www-data -g www-data -m 0700 /var/lib/ihwapp/metrics

sudo chown root:www-data /etc/ihwapp/ihwapp.env
sudo chmod 0640 /etc/ihwapp/ihwapp.env
sudo chmod 0600 /etc/apache2/sites-available/ihwapp.conf
```

### 4. Enable metrics

The following assumes the three settings are still absent, as observed during
the local inspection:

```bash
sudo sh -c 'printf "\nAPI_METRICS_ENABLED=True\nPROMETHEUS_MULTIPROC_DIR=/var/lib/ihwapp/metrics\nAPI_METRICS_TOKEN=%s\n" "$(cat /etc/ihwapp/monitoring/token)" >> /etc/ihwapp/ihwapp.env'
```

Do not print or commit the token. If retrying, remove duplicate settings first.

### 5. Edit the existing Apache vhost

Do not replace it with the supplied example:

```bash
sudo editor /etc/apache2/sites-available/ihwapp.conf
```

Change its `python-home` to `/var/www/ihwapp/venv-py314`, and add inside the
existing `<VirtualHost>`:

```apache
<Location "/ihwapp/_monitoring/metrics">
    Require local
    WSGIPassAuthorization On
</Location>
```

Then check and reload:

```bash
sudo apache2ctl configtest
sudo systemctl reload apache2
curl -i http://localhost/ihwapp/api/v1/identity/
```

The API request should return a successful response. If it does not, inspect
`sudo tail -n 50 /var/log/apache2/ihwapp-error.log` before continuing.

### 6. Start monitoring

```bash
cd /var/www/ihwapp/deploy/monitoring
docker compose config --quiet
docker compose pull
docker compose up -d
docker compose ps
```

### 7. Verify locally

```bash
# Unauthenticated scrape must be denied.
curl -i http://localhost/ihwapp/_monitoring/metrics

# Generate API traffic, then inspect scrape target health.
curl -sS -o /dev/null http://localhost/ihwapp/api/v1/identity/
curl -sS http://127.0.0.1:19090/api/v1/targets
ss -ltn '( sport = :13000 or sport = :19090 or sport = :19100 )'
```

All three Prometheus targets should become **UP**, and all three monitoring
ports should bind only to `127.0.0.1`. Open
[Grafana](http://127.0.0.1:13000/) and sign in as `admin`; retrieve its
initial password locally with:

```bash
sudo cat /etc/ihwapp/monitoring/grafana-password
```

Check the IHW dashboard and change the password. Also test from another
machine that the metrics URL is denied. Alert rules appear in Prometheus, but
**notifications are not configured**.
