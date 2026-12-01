from decimal import Decimal

from django.db import connections
from django.db.models import Exists, F, OuterRef, Q, Subquery

from .models import (
    IdxMetaAmdr, IdxMetaAmpg, IdxMetaAmsp, IdxMetaAmvis,
    IdxMetaAstrom, IdxMetaCommon, IdxMetaIrim, IdxMetaIrph,
    IdxMetaIrsp, IdxMetaLspn, IdxMetaMsnrdr, IdxMetaMsnvis, IdxMetaNnsn,
    IdxMetaPflx, IdxMetaPmag, IdxMetaPpol, IdxMetaPsto,
    IdxMetaRscn, IdxMetaRsoc, IdxMetaRsoh, IdxMetaRsrdr, IdxMetaRssl, IdxMetaRsuv,
    IdxMetaSpectra, IhwEphemeris, IhwFiles,
)


def utf8mb3_compatible(value):
    return all(ord(char) <= 0xFFFF for char in value)


def filter_position(queryset, min_ra, max_ra, min_decl, max_decl):
    if min_ra is not None and max_ra is not None and min_ra > max_ra:
        queryset = queryset.filter(Q(ra__gte=min_ra) | Q(ra__lte=max_ra))
    else:
        if min_ra is not None:
            queryset = queryset.filter(ra__gte=min_ra)
        if max_ra is not None:
            queryset = queryset.filter(ra__lte=max_ra)
    if min_decl is not None:
        queryset = queryset.filter(decl__gte=min_decl)
    if max_decl is not None:
        queryset = queryset.filter(decl__lte=max_decl)
    return queryset


def get_observation_queryset(
    *,
    start_date=None,
    end_date=None,
    network_ids=None,
    network_codes=None,
    subnet_code=None,
    observer=None,
    min_solar_distance=None,
    max_solar_distance=None,
    file_type=None,
    syscode=None,
    object_name=None,
    net_num=None,
    file_id=None,
    filename=None,
    min_ra=None,
    max_ra=None,
    min_decl=None,
    max_decl=None,
    astrom_filters=None,
    amateur_filters=None,
    spectral_filters=None,
    photometry_filters=None,
    imaging_filters=None,
    meteor_filters=None,
    radio_filters=None,
):
    queryset = (
        IdxMetaCommon.objects
        .filter(idxfileid__isnull=False)
        .select_related('network', 'idxfileid', 'idxfileid__subnet')
    )

    if start_date is not None:
        queryset = queryset.filter(date_obs__date__gte=start_date)
    if end_date is not None:
        queryset = queryset.filter(date_obs__date__lte=end_date)
    if network_ids is not None:
        queryset = queryset.filter(network_id__in=network_ids)
    if network_codes is not None:
        # Network and subnet codes use utf8mb3 in the legacy MariaDB schema.
        compatible_codes = [code for code in network_codes if utf8mb3_compatible(code)]
        queryset = queryset.filter(network__discipline__in=compatible_codes)
    if subnet_code:
        if not utf8mb3_compatible(subnet_code):
            return queryset.none()
        queryset = queryset.filter(idxfileid__subnet__subnet=subnet_code)
    if observer:
        queryset = queryset.filter(observer__icontains=observer)
    if file_type:
        queryset = queryset.filter(idxfileid__type__iexact=file_type)
    if syscode:
        queryset = queryset.filter(syscode__iexact=syscode)
    if object_name:
        queryset = queryset.filter(object__icontains=object_name)
    if net_num is not None:
        queryset = queryset.filter(net_num=net_num)
    if file_id is not None:
        minimum, maximum = connections[queryset.db].ops.integer_field_range(
            IhwFiles._meta.pk.get_internal_type(),
        )
        if (minimum is not None and file_id < minimum) or (maximum is not None and file_id > maximum):
            return queryset.none()
        queryset = queryset.filter(idxfileid_id=file_id)
    if filename:
        queryset = queryset.filter(idxfileid__filename__icontains=filename)

    if any(value is not None for value in (min_ra, max_ra, min_decl, max_decl)):
        positions = IhwEphemeris.objects.filter(date=OuterRef('date_obs__date'), comet='Halley')
        positions = filter_position(positions, min_ra, max_ra, min_decl, max_decl)
        queryset = queryset.filter(Exists(positions))

    if astrom_filters:
        astrometry = IdxMetaAstrom.objects.filter(meta_common_id=OuterRef('pk'))
        astrometry = filter_position(
            astrometry, astrom_filters.get('min_ra'), astrom_filters.get('max_ra'),
            astrom_filters.get('min_decl'), astrom_filters.get('max_decl'),
        )
        for parameter, field in (
            ('min_magnitude', 'mag_total__gte'), ('max_magnitude', 'mag_total__lte'),
            ('acceptance', 'acceptance_flag'), ('image_quality', 'image_quality'),
        ):
            if parameter in astrom_filters:
                astrometry = astrometry.filter(**{field: astrom_filters[parameter]})
        queryset = queryset.filter(
            idxfileid__subnet__subnet__in=('ASTR', 'ASTROM'),
        ).filter(Exists(astrometry))

    if amateur_filters:
        visual_fields = (
            ('amvis_min_magnitude', 'magnitude__gte'),
            ('amvis_max_magnitude', 'magnitude__lte'),
            ('amvis_min_tail_length', 'tail_len__gte'),
            ('amvis_max_tail_length', 'tail_len__lte'),
        )
        visual = {
            field: Decimal(str(amateur_filters[name])) for name, field in visual_fields
            if name in amateur_filters
        }
        if visual:
            rows = IdxMetaAmvis.objects.filter(meta_common_id=OuterRef('pk'), **visual)
            if 'amvis_min_magnitude' in amateur_filters or 'amvis_max_magnitude' in amateur_filters:
                rows = rows.filter(Q(mag_gt__isnull=True) | Q(mag_gt__in=('', ' ')))
            queryset = queryset.filter(idxfileid__subnet__subnet__in=('AMV', 'AMVIS')).filter(Exists(rows))
        for parameter, model, subnet, field in (
            ('amdr_instrument', IdxMetaAmdr, 'AMDR', 'instrument__iexact'),
            ('ampg_emulsion', IdxMetaAmpg, 'AMPG', 'emulsion__iexact'),
            ('amsp_instrument', IdxMetaAmsp, 'AMSP', 'instrument__iexact'),
        ):
            if parameter in amateur_filters:
                rows = model.objects.filter(
                    meta_common_id=OuterRef('pk'), **{field: amateur_filters[parameter]},
                )
                queryset = queryset.filter(idxfileid__subnet__subnet=subnet).filter(Exists(rows))

    if spectral_filters:
        for parameter, model, subnet, field in (
            ('irim_filter', IdxMetaIrim, 'IRIM', 'filter__iexact'),
            ('irph_type', IdxMetaIrph, 'IRPH', 'irphot_type__iexact'),
        ):
            if parameter in spectral_filters:
                rows = model.objects.filter(
                    meta_common_id=OuterRef('pk'), **{field: spectral_filters[parameter]},
                )
                queryset = queryset.filter(idxfileid__subnet__subnet=subnet).filter(Exists(rows))

        for prefix, model, subnets, low_field, high_field in (
            ('irsp', IdxMetaIrsp, ('IRSP',), 'spectral_range_lo', 'spectral_range_hi'),
            ('spectra', IdxMetaSpectra, ('SSSN', 'SPECTRA'), 'range_lo', 'range_hi'),
        ):
            values = {
                name.removeprefix(prefix + '_'): value
                for name, value in spectral_filters.items() if name.startswith(prefix + '_')
            }
            if not values:
                continue
            rows = model.objects.filter(meta_common_id=OuterRef('pk'))
            if 'min_wavelength' in values or 'max_wavelength' in values:
                rows = rows.filter(**{
                    f'{low_field}__isnull': False, f'{high_field}__isnull': False,
                    f'{low_field}__lte': F(high_field),
                })
                if 'min_wavelength' in values:
                    rows = rows.filter(**{f'{high_field}__gte': values['min_wavelength']})
                if 'max_wavelength' in values:
                    rows = rows.filter(**{f'{low_field}__lte': values['max_wavelength']})
            for bound, lookup in (('min_resolution', 'resolution__gte'), ('max_resolution', 'resolution__lte')):
                if bound in values:
                    value = values[bound]
                    rows = rows.filter(**{lookup: Decimal(str(value)) if prefix == 'spectra' else value})
            if 'quality' in values:
                rows = rows.filter(quality__iexact=values['quality'])
            queryset = queryset.filter(idxfileid__subnet__subnet__in=subnets).filter(Exists(rows))

    if photometry_filters:
        for prefix, model, field, flag in (
            ('pflx', IdxMetaPflx, 'log_flux', 'limit_flag'),
            ('pmag', IdxMetaPmag, 'magnitude', 'mag_lt'),
            ('ppol', IdxMetaPpol, 'polarization', None),
            ('psto', IdxMetaPsto, None, None),
        ):
            values = {
                name.removeprefix(prefix + '_'): value
                for name, value in photometry_filters.items() if name.startswith(prefix + '_')
            }
            if not values:
                continue
            rows = model.objects.filter(meta_common_id=OuterRef('pk'))
            if 'filter' in values:
                rows = rows.filter(filter_name__iexact=values['filter'])
            if field:
                for bound, lookup in (('min', 'gte'), ('max', 'lte')):
                    if f'{bound}_{field}' in values:
                        rows = rows.filter(**{f'{field}__{lookup}': values[f'{bound}_{field}']})
                if flag and (f'min_{field}' in values or f'max_{field}' in values):
                    rows = rows.filter(Q(**{f'{flag}__isnull': True}) | Q(**{f'{flag}__in': ('', ' ')}))
            queryset = queryset.filter(idxfileid__subnet__subnet=prefix.upper()).filter(Exists(rows))

    if meteor_filters:
        for prefix, model in (('msnrdr', IdxMetaMsnrdr), ('msnvis', IdxMetaMsnvis)):
            values = {
                name.removeprefix(prefix + '_'): value
                for name, value in meteor_filters.items() if name.startswith(prefix + '_')
            }
            if not values:
                continue
            rows = model.objects.filter(meta_common_id=OuterRef('pk'))
            # Django can optimize an oversized upper bound away; NULL must still be excluded.
            if 'min_total_count' in values or 'max_total_count' in values:
                rows = rows.filter(total_count__isnull=False)
            for name, field in (
                ('shower', 'shower__iexact'),
                ('min_total_count', 'total_count__gte'),
                ('max_total_count', 'total_count__lte'),
            ):
                if name in values:
                    rows = rows.filter(**{field: values[name]})
            queryset = queryset.filter(idxfileid__subnet__subnet=prefix.upper()).filter(Exists(rows))

    if imaging_filters:
        for prefix, model in (('lspn', IdxMetaLspn), ('nnsn', IdxMetaNnsn)):
            values = {
                name.removeprefix(prefix + '_'): value
                for name, value in imaging_filters.items() if name.startswith(prefix + '_')
            }
            if not values:
                continue
            rows = model.objects.filter(meta_common_id=OuterRef('pk'))
            for name, field in (
                ('filter', 'filter_name__iexact'),
                ('detector', 'detector__iexact'),
                ('data_quality', 'data_quality__iexact'),
                ('min_exposure', 'exposure__gte'),
                ('max_exposure', 'exposure__lte'),
            ):
                if name in values:
                    rows = rows.filter(**{field: values[name]})
            queryset = queryset.filter(idxfileid__subnet__subnet=prefix.upper()).filter(Exists(rows))

    if radio_filters:
        for prefix, model in (
            ('rscn', IdxMetaRscn), ('rsoc', IdxMetaRsoc), ('rsoh', IdxMetaRsoh),
            ('rsrdr', IdxMetaRsrdr), ('rssl', IdxMetaRssl), ('rsuv', IdxMetaRsuv),
        ):
            values = {
                name.removeprefix(prefix + '_'): value
                for name, value in radio_filters.items() if name.startswith(prefix + '_')
            }
            if not values:
                continue
            rows = model.objects.filter(meta_common_id=OuterRef('pk'))
            for name, field in (
                ('min_frequency', 'cent_freq__gte'), ('max_frequency', 'cent_freq__lte'),
                ('min_bandwidth', 'bandwidth__gte'), ('max_bandwidth', 'bandwidth__lte'),
                ('data_type', 'dat_type__iexact'),
            ):
                if name in values:
                    rows = rows.filter(**{field: values[name]})
            queryset = queryset.filter(idxfileid__subnet__subnet=prefix.upper()).filter(Exists(rows))

    if min_solar_distance not in (None, '') or max_solar_distance not in (None, ''):
        ephemeris_filter = IhwEphemeris.objects.filter(
            date=OuterRef('date_obs__date'),
            comet='Halley',
        )
        try:
            if min_solar_distance not in (None, ''):
                ephemeris_filter = ephemeris_filter.filter(
                    r__gte=float(min_solar_distance),
                )
        except (ValueError, TypeError):
            pass
        try:
            if max_solar_distance not in (None, ''):
                ephemeris_filter = ephemeris_filter.filter(
                    r__lte=float(max_solar_distance),
                )
        except (ValueError, TypeError):
            pass
        queryset = queryset.filter(Exists(ephemeris_filter))

    ephemeris = IhwEphemeris.objects.filter(
        date=OuterRef('date_obs__date'),
        comet='Halley',
    )
    return queryset.annotate(
        ephemeris_ra=Subquery(ephemeris.values('ra')[:1]),
        ephemeris_decl=Subquery(ephemeris.values('decl')[:1]),
        ephemeris_r=Subquery(ephemeris.values('r')[:1]),
        solar_distance=Subquery(ephemeris.values('r')[:1]),
    )
