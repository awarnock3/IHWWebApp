from django.db.models import Exists, OuterRef, Subquery

from .models import IdxMetaCommon, IhwEphemeris


def get_observation_queryset(
    *,
    start_date=None,
    end_date=None,
    network_ids=None,
    observer=None,
    min_solar_distance=None,
    max_solar_distance=None,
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
    if observer:
        queryset = queryset.filter(observer__icontains=observer)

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
