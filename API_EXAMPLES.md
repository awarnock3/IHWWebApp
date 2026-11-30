# IHW API examples

The IHW API is read-only. Its only POST operation, `/evaluate/`, performs a
search and does not change archive data. The local Apache deployment uses
`http://localhost/ihwapp/api/v1`; an unprefixed Django development server
usually uses `http://localhost:8000/api/v1`.

The authoritative specification is available at `/openapi.json` or
`/openapi.yaml` under the API base URL. Interactive references are at
`/docs/` and `/redoc/`.

## Run the regression examples

From the repository root, with Bash, `curl`, and a running application:

```bash
./api_regression.sh
```

Set the base URL or example identifiers for another deployment:

```bash
API_BASE_URL=http://localhost:8000/api/v1 \
OBSERVATION_ID=349243 OBSERVATORY_ID=1714 FILE_ID=138930 EPHEMERIS_DATE=1981-11-26 \
  ./api_regression.sh
```

The identifiers and date were present in the local database when these
examples were written; they may not exist on another installation. The script
prints each command and checks its HTTP status, not its response body. A 404
for an example record is reported as skipped; a 404 or 503 for an archive
sidecar is also skipped. Other unexpected statuses and connection errors fail
the run and produce a nonzero exit status. Inspect skipped results separately
if those resources are required.

## GET requests

Set the base URL once and quote URLs containing `&` so the shell does not
interpret it:

```bash
API=http://localhost/ihwapp/api/v1
```

### Discovery and documentation

```bash
curl "$API/identity/"
curl "$API/help/"
curl "$API/openapi.yaml"
curl "$API/openapi.json"
curl "$API/docs/"
curl "$API/redoc/"
```

### Catalogs

```bash
curl "$API/networks/?limit=5"
curl "$API/subnets/?network=AMAT&limit=5"
curl "$API/observatories/?name=Observatory&limit=5"
curl "$API/observatories/1714/"
curl "$API/observers/?name=HOBAN&limit=5"
curl "$API/ephemeris/?start_date=1985-01-01&end_date=1986-12-31&limit=5"
curl "$API/ephemeris/1981-11-26/"
```

`name` on observers and observatories is a case-insensitive substring filter.
Both also accept `search`; when supplied together, both conditions must match.
Subnets accept comma-separated network codes. Ephemeris lists accept
`comet=Halley`, `Crommelin`, or `GZ` (default `Halley`).

### Observations and archive information

```bash
curl "$API/observations/?network=AMAT&start_date=1985-01-01&end_date=1986-12-31&limit=5"
curl "$API/observations/349243/?expand=ephemeris,file"
curl "$API/observations/349243/metadata/"
curl "$API/observations/349243/ephemeris/"
curl "$API/observations/349243/file/"
curl "$API/observations/349243/fits-header/"
curl "$API/observations/349243/pds-label/"
```

Observation filters include `start_date`, `end_date`, `network`, `subnet`,
`observer`, `min_solar_distance`, `max_solar_distance`, and `file_type`.
Additional filters include `syscode`, `object`, `net_num`, `file_id`, and
`filename`. Daily Halley ephemeris position can be filtered with `min_ra`,
`max_ra`, `min_decl`, and `max_decl`. Corrected astrometry measurements use
the corresponding `astrom_` prefixed bounds, `astrom_min_magnitude`,
`astrom_max_magnitude`, `astrom_acceptance` (`A` or `D`), and
`astrom_image_quality`. RA is in degrees `[0, 360)` and wraps through zero
when the minimum is greater than the maximum; declination is in `[-90, 90]`.
All ephemeris bounds must match one daily row, and all astrometry filters
must match one astrometry row. Expanded ephemeris uses the first row matching
the position bounds; the separate `solar_distance` uses the first daily row.
Dates use `YYYY-MM-DD`; solar distances are in astronomical units. `ordering`
accepts `date_obs`, `-date_obs`, `observer`, or `-observer`. Observation
responses support `expand=metadata,ephemeris,file` for related information.
Metadata, ephemeris, and archive sidecars may not exist for every record; the
sidecars additionally require access to the archive.

### Independent archive files

```bash
curl "$API/files/?filename=halley&file_type=DATA&network=ASTR&limit=5"
curl "$API/files/138930/"
curl -OJ "$API/files/138930/download/"
```

Replace `138930` with an ID from the file search. The catalog excludes records
whose type is `DOCUMENT`, regardless of extension. `availability` is
`available`, `missing`, or `unknown`; it checks all cataloged paths at
request time. A configured, accessible archive directory is treated as
mounted, even if it is an empty unmounted mountpoint. Downloads recheck the
file, reject symlinks, and can return 404 (missing) or 503 (unknown).
`download` is a relative URL when the file was available during the search.

The observation list also supports CSV:

```bash
curl -H 'Accept: text/csv' "$API/observations/?network=AMAT" -o observations.csv
```

CSV exports use fixed columns and are not paginated; do not combine them with
`fields` or `expand`.

### Statistics

```bash
curl "$API/stats/summary/"
curl "$API/stats/by-network/"
curl "$API/stats/by-date/?interval=month&start_date=1985-01-01&end_date=1986-12-31"
```

The date interval is `day`, `week`, or `month`.

### Pagination and field selection

List endpoints accept `limit` (default 50, maximum 100), `offset` (default 0),
and `fields` for a comma-separated selection of valid response fields. List
responses contain `count`, `next`, `previous`, and `results`:

```bash
curl "$API/observations/?limit=5&offset=0&fields=id,observer,date_obs"
```

## POST searches with `/evaluate/`

Use `printf` to pipe a JSON object into `curl`. Parameter values **must be
strings**, including numbers. Each rule accepts the corresponding GET list's
parameters; unknown rules or parameters are rejected. POST returns a result
slice, not pagination links.

```bash
printf '%s\n' '{"rule":"GetObservations","parameters":{"network":"AMAT","start_date":"1985-01-01","limit":"5"}}' |
  curl -sS -X POST -H 'Content-Type: application/json' --data-binary @- "$API/evaluate/"

printf '%s\n' '{"rule":"GetNetworks","parameters":{"limit":"5"}}' |
  curl -sS -X POST -H 'Content-Type: application/json' --data-binary @- "$API/evaluate/"

printf '%s\n' '{"rule":"GetSubnets","parameters":{"network":"AMAT","limit":"5"}}' |
  curl -sS -X POST -H 'Content-Type: application/json' --data-binary @- "$API/evaluate/"

printf '%s\n' '{"rule":"GetObservatories","parameters":{"name":"Observatory","limit":"5"}}' |
  curl -sS -X POST -H 'Content-Type: application/json' --data-binary @- "$API/evaluate/"

printf '%s\n' '{"rule":"GetObservers","parameters":{"name":"HOBAN","limit":"5"}}' |
  curl -sS -X POST -H 'Content-Type: application/json' --data-binary @- "$API/evaluate/"

printf '%s\n' '{"rule":"GetEphemeris","parameters":{"start_date":"1985-01-01","limit":"5"}}' |
  curl -sS -X POST -H 'Content-Type: application/json' --data-binary @- "$API/evaluate/"

printf '%s\n' '{"rule":"GetFiles","parameters":{"filename":"halley","file_type":"DATA","limit":"5"}}' |
  curl -sS -X POST -H 'Content-Type: application/json' --data-binary @- "$API/evaluate/"
```

A successful response has this shape; `count` is a decimal string giving the
length of `items`, and `params` echoes the supplied `parameters`:

```json
{
  "rule": "GetObservers",
  "status": "success",
  "count": "0",
  "params": {"name": "HOBAN", "limit": "5"},
  "items": []
}
```

## Errors and limits

Malformed filters or POST bodies return 400; absent records return 404;
unavailable archive sidecars can return 503. Requests may be rate-limited with
429 and a `Retry-After` header. Use `curl -i` to inspect HTTP status and
headers. The regression script does not authenticate or test the private
monitoring endpoint.
