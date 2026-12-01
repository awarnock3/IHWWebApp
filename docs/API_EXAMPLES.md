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
curl "$API/observations/?amvis_min_magnitude=6&amvis_max_magnitude=8&amvis_min_tail_length=1&limit=5"
curl "$API/observations/?ampg_emulsion=Kodak&limit=5"
curl "$API/observations/?irsp_min_wavelength=3.1&irsp_max_wavelength=3.7&irsp_max_resolution=0.1&limit=5"
curl "$API/observations/?spectra_min_wavelength=4000&spectra_max_wavelength=5000&spectra_quality=good&limit=5"
curl "$API/observations/?pflx_filter=CN&pflx_min_log_flux=-14&pflx_max_log_flux=-12&limit=5"
curl "$API/observations/?pmag_filter=V&pmag_min_magnitude=6&pmag_max_magnitude=8&limit=5"
curl "$API/observations/?ppol_filter=V&ppol_min_polarization=-2&ppol_max_polarization=5&limit=5"
curl "$API/observations/?psto_filter=V&limit=5"
curl "$API/observations/?lspn_filter=Red&lspn_detector=CCD&lspn_min_exposure=30&lspn_max_exposure=120&lspn_data_quality=Good&limit=5"
curl "$API/observations/?nnsn_filter=Red&nnsn_min_exposure=30&nnsn_max_exposure=120&nnsn_data_quality=Good&limit=5"
curl "$API/observations/?msnrdr_shower=ORIONID&msnrdr_min_total_count=10&msnrdr_max_total_count=20&limit=5"
curl "$API/observations/?msnvis_shower=ORIONID&limit=5"
curl "$API/observations/?rsoh_min_frequency=1600&rsoh_max_frequency=1700&rsoh_min_bandwidth=0&rsoh_max_bandwidth=10&limit=5"
curl "$API/observations/?rsuv_data_type=LINE&limit=5"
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
Amateur visual filters are `amvis_min_magnitude`, `amvis_max_magnitude`,
`amvis_min_tail_length`, and `amvis_max_tail_length`; tail length is the
primary tail in degrees. Magnitude searches exclude nonblank magnitude-limit
flags. `amdr_instrument`, `ampg_emulsion`, and `amsp_instrument` are
case-insensitive exact matches. Filters for a subnet must match one row;
different subnet filters combine with AND. Expanded metadata can be a different
row if multiple rows exist. These examples are illustrative, not verified
against live archive records.
Infrared imaging and photometry use `irim_filter` and `irph_type`; IR spectra
use `irsp_min_wavelength`, `irsp_max_wavelength`, `irsp_min_resolution`,
and `irsp_max_resolution`, all in microns. Spectroscopy uses the corresponding
`spectra_` bounds in angstroms plus `spectra_quality`. Wavelength searches
match inclusive overlap against a complete, ordered stored interval; resolution
bounds are inclusive. Confirm stored spectroscopy resolution normalization on
the target database before interpreting it scientifically.
Photometry filter names (`pflx_filter`, `pmag_filter`, `ppol_filter`, and
`psto_filter`) match case-insensitively and exactly. Flux bounds are log10 of
flux in erg/s/cm²/angstrom; magnitude bounds are in magnitudes, and
polarization bounds are in percent. Bounds are inclusive and match one
metadata row together with its filter. Flux and magnitude bounds exclude any
nonblank limit flag; filter-only searches include flagged rows. Different
subnet filters combine with AND. The example values and the live schema,
flag values, and query performance have not been verified against MariaDB.
`lspn_filter`, `lspn_detector`, `lspn_data_quality`, `nnsn_filter`, and
`nnsn_data_quality` are case-insensitive exact matches. The `lspn_` and
`nnsn_` exposure bounds are inclusive nonnegative seconds; each subnet's
filters must match one metadata row, and filters from different subnets combine
with AND. Quality values are discipline-specific. These examples are
illustrative, and the live schema and query performance remain unverified.
`msnrdr_shower` and `msnvis_shower` match the radar and visual shower names
case-insensitively and exactly. Radar total-count bounds are inclusive
nonnegative integers and must match the shower on one row; missing counts do
not match a bound. Visual total-count filters are deferred because the stored
field may represent observing duration rather than a meteor count. Meteor
examples and live database semantics have not been verified.
Radio subnets use the prefixes `rscn`, `rsoc`, `rsoh`, `rsrdr`, `rssl`, and
`rsuv`, each with `_min_frequency`, `_max_frequency`, `_min_bandwidth`,
`_max_bandwidth`, and `_data_type` filters. Bounds apply inclusively to the
stored center frequency and bandwidth, not spectral interval overlap. Data type
is a case-insensitive exact match. Filters per subnet match one row; different
subnets combine with AND. The schema labels stored numeric values in MHz, but
the FITS source uses Hz and the import conversion has not been verified.
Confirm the live units before using these illustrative examples scientifically.
Dates use `YYYY-MM-DD`; solar distances are in astronomical units. `ordering`
accepts `date_obs`, `-date_obs`, `observer`, or `-observer`. Observation
responses support `expand=metadata,ephemeris,file` for related information.
Metadata, ephemeris, and archive sidecars may not exist for every record; the
sidecars additionally require access to the archive. Sidecar requests return
503 when a catalog path cannot be safely accessed. File response flags
`has_fits_header` and `has_pds_label` are `null` when the sidecar cannot be
safely checked.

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
printf '%s\n' '{"rule":"GetObservations","parameters":{"amvis_min_magnitude":"6","amvis_max_magnitude":"8","limit":"5"}}' |
  curl -sS -X POST -H 'Content-Type: application/json' --data-binary @- "$API/evaluate/"
printf '%s\n' '{"rule":"GetObservations","parameters":{"irsp_min_wavelength":"3.1","irsp_max_wavelength":"3.7","limit":"5"}}' |
  curl -sS -X POST -H 'Content-Type: application/json' --data-binary @- "$API/evaluate/"
printf '%s\n' '{"rule":"GetObservations","parameters":{"pflx_filter":"CN","pflx_min_log_flux":"-14","pflx_max_log_flux":"-12","limit":"5"}}' |
  curl -sS -X POST -H 'Content-Type: application/json' --data-binary @- "$API/evaluate/"
printf '%s\n' '{"rule":"GetObservations","parameters":{"ppol_filter":"V","ppol_min_polarization":"-2","limit":"5"}}' |
  curl -sS -X POST -H 'Content-Type: application/json' --data-binary @- "$API/evaluate/"
printf '%s\n' '{"rule":"GetObservations","parameters":{"lspn_filter":"Red","lspn_min_exposure":"30","lspn_max_exposure":"120","limit":"5"}}' |
  curl -sS -X POST -H 'Content-Type: application/json' --data-binary @- "$API/evaluate/"
printf '%s\n' '{"rule":"GetObservations","parameters":{"nnsn_filter":"Red","nnsn_data_quality":"Good","limit":"5"}}' |
  curl -sS -X POST -H 'Content-Type: application/json' --data-binary @- "$API/evaluate/"
printf '%s\n' '{"rule":"GetObservations","parameters":{"msnrdr_shower":"ORIONID","msnrdr_min_total_count":"10","limit":"5"}}' |
  curl -sS -X POST -H 'Content-Type: application/json' --data-binary @- "$API/evaluate/"
printf '%s\n' '{"rule":"GetObservations","parameters":{"msnvis_shower":"ORIONID","limit":"5"}}' |
  curl -sS -X POST -H 'Content-Type: application/json' --data-binary @- "$API/evaluate/"
printf '%s\n' '{"rule":"GetObservations","parameters":{"rsoh_min_frequency":"1600","rsoh_max_frequency":"1700","limit":"5"}}' |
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
