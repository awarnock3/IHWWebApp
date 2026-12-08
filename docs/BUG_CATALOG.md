# Bug Catalog

Findings from the test-coverage and review pass (2026-12-08). Each fixed item
has a regression test.

## Fixed

| # | Severity | Where | Problem | Test |
|---|----------|-------|---------|------|
| B1 | Medium | `search/views.py` `SearchResultsView.get_json_response` | DataTables sends `length=-1` for its "All" option; the negative slice raised `ValueError` (HTTP 500). | `test_length_minus_one_returns_all_rows` |
| B2 | Medium | same | Non-numeric `draw`, `start`, `length` or `order[0][column]`, and negative `start`, raised `ValueError` (HTTP 500). Now falls back to defaults. | `test_malformed_datatables_numbers_do_not_crash` |
| B3 | Medium | `search/views.py` `FitsHeaderView`, `PdsLabelView` | `observation.has_file` is a plain method, so `not observation.has_file` tested a bound method (always truthy). The "no file" guard never ran, and a fileless observation raised `AttributeError` (HTTP 500) instead of 404. Now calls `has_file()`. | `test_observation_without_a_file_is_not_found` |
| B4 | Low | `search/views.py` results JSON | Network, subnet and file-type badges were built with f-strings, so names containing `"` or `<` were emitted unescaped, despite the "safe escaping" comment. Now uses `format_html`. | `test_html_in_archive_names_is_escaped` |
| B5 | Low | `core/templatetags/halley_tracker_embed.py` | When the `halley_tracker` package is not importable, the fallback notice was returned as a plain string from a `simple_tag`, so Django autoescaped it and every page showed literal `&lt;section ...&gt;` text. Now returned with `mark_safe`. | `test_unavailable_notice_is_rendered_as_markup_not_escaped_text` |
| B6 | Low | `core/models.py` `IdxMetaCommon.get_absolute_url` | Reversed `observation-detail`, which does not exist (the route is `search:observation-detail`), so the method always raised `NoReverseMatch`. | `test_absolute_url_points_at_the_html_detail_page` |

## Open: decision for Archie

| # | Where | Question |
|---|-------|----------|
| D1 | `search/views.py` `read_text_file` | The binary-file branch (hex preview) can never run: files are decoded with `errors='replace'` and the final fallback is latin-1, which accepts every byte. Binary files are therefore shown as garbled text. Detecting binary content (for example a NUL byte) would change how old latin-1 documents display, so the behaviour is left unchanged until Archie decides. |

## Open: noted, not changed

| # | Where | Note |
|---|-------|------|
| N1 | `templates/search/results.html:178` | `request.GET.observer` is placed inside a JavaScript string with `default` only. `\|escapejs` is the safe filter. Low risk, since quotes are already HTML-escaped. |
| N2 | `docs/METADATA_MODEL_AUDIT.md` | Out of date. All 24 discipline models and the Lspn and Msnrdr models match `ihwdb2-schema-latest.sql` column for column. |
| N3 | `core/models.py` vs schema | `idx_meta_common` lacks the `discipline` and `filename` columns and has an extra `network_id`. `ihw_files` lacks `network_id`, `network` and `subnet`. Seven tables have no model: `apx_am_obs_site`, `apx_ihw_country`, `apx_msn_counts`, `apx_msn_obscodes`, `apx_msnvis_observers`, `apx_msnvis_sites`, `apx_pflx_notes`. May be deliberate. |
| N4 | `core/models.py` `SUBNET_TO_MODEL` | Maps 24 subnet codes; the schema notes say there are 28 subnets. A subnet with no entry returns no discipline metadata. Needs `SELECT id, subnet, subnet_name FROM ihw_subnet` from the live database. |
| N5 | `search/views.py` results JSON | The branches for observations without a file are unreachable, because the base queryset requires `idxfileid`. Harmless dead code. |
| N6 | `search/views.py` | Bare `except:` around the date and solar-distance column filters also swallows `KeyboardInterrupt`. Style only. |
| N7 | `core/archive_utils.py` | `find_fits_header_file`, `find_pds_label_file` and `get_archive_status` are not used anywhere. The two finders check unconfined paths; `core/archive_files.py` replaced them. Now tested, but candidates for removal. |
| N8 | `core/models.py` `format_metadata_value` | Float precision is chosen by substring match on the field name, so `'ra'` also matches `duration` and `integration_time`, and `'mag'` matches `image_*`. Those show 4 or 3 decimals instead of 2. Cosmetic. Also, `DecimalField` values are not floats and are shown unformatted. |
| N9 | `IHWApp/settings.py` | `SECRET_KEY` falls back to the public development key even when `DJANGO_DEBUG` is off. A production deployment that forgets `DJANGO_SECRET_KEY` runs silently on a known key. Consider refusing to start in that case. |
| N10 | `api/serializers.py` 160, 188; `api/views.py` 313; `core/fits_utils.py` 63 | Defensive branches that cannot be reached: DRF already rejects non-finite floats (`nan`, `inf`) before the extra checks; the `subnet` check at `views.py` 313 is preceded by validation; and the FITS `UnicodeDecodeError` handler never fires because decoding uses `errors='replace'`. Harmless. |
| N11 | `core/views.py` | Empty stub file. |
