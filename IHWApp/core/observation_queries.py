from django.db import connections
from django.db.models import Exists, OuterRef, Q, Subquery

from .models import IdxMetaAstrom, IdxMetaCommon, IhwEphemeris, IhwFiles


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
