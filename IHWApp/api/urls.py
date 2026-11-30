from django.urls import path, re_path

from . import views


app_name = 'api'

_canonical = [
    path('identity/', views.IdentityView.as_view(), name='identity'),
    path('help/', views.HelpView.as_view(), name='help'),
    path('evaluate/', views.EvaluateView.as_view(), name='evaluate'),
    path('files/', views.FileListView.as_view(), name='file-list'),
    path('files/<int:pk>/', views.FileDetailView.as_view(), name='file-detail'),
    path('files/<int:pk>/download/', views.FileDownloadView.as_view(), name='file-download'),
    path('networks/', views.NetworkListView.as_view(), name='network-list'),
    path('subnets/', views.SubnetListView.as_view(), name='subnet-list'),
    path('observatories/', views.ObservatoryListView.as_view(), name='observatory-list'),
    path('observatories/<int:pk>/', views.ObservatoryDetailView.as_view(), name='observatory-detail'),
    path('observers/', views.ObserverListView.as_view(), name='observer-list'),
    path('ephemeris/', views.EphemerisListView.as_view(), name='ephemeris-list'),
    path('ephemeris/<str:date_string>/', views.EphemerisDateView.as_view(), name='ephemeris-date'),
    path('stats/summary/', views.StatisticsSummaryView.as_view(), name='stats-summary'),
    path('stats/by-network/', views.StatisticsNetworkView.as_view(), name='stats-by-network'),
    path('stats/by-date/', views.StatisticsDateView.as_view(), name='stats-by-date'),
    path('observations/', views.ObservationListView.as_view(), name='observation-list'),
    path(
        'observations/<int:pk>/',
        views.ObservationDetailView.as_view(),
        name='observation-detail',
    ),
    path(
        'observations/<int:pk>/metadata/',
        views.ObservationMetadataView.as_view(),
        name='observation-metadata',
    ),
    path(
        'observations/<int:pk>/ephemeris/',
        views.ObservationEphemerisView.as_view(),
        name='observation-ephemeris',
    ),
    path(
        'observations/<int:pk>/file/',
        views.ObservationFileView.as_view(),
        name='observation-file',
    ),
    path(
        'observations/<int:pk>/fits-header/',
        views.ObservationFitsHeaderView.as_view(),
        name='observation-fits-header',
    ),
    path(
        'observations/<int:pk>/pds-label/',
        views.ObservationPdsLabelView.as_view(),
        name='observation-pds-label',
    ),
    path('openapi.yaml', views.openapi_yaml, name='openapi-yaml'),
    path('openapi.json', views.openapi_json, name='openapi-json'),
    path('docs/', views.swagger_docs, name='swagger-docs'),
    path('redoc/', views.redoc_docs, name='redoc-docs'),
]


def _with_alternate_slash(patterns):
    """Add the opposite trailing-slash form of each route so GETs never redirect."""
    extra = []
    for p in patterns:
        route = str(p.pattern)
        alt = route[:-1] if route.endswith('/') else route + '/'
        extra.append(path(alt, p.callback, name=None))
    return patterns + extra


urlpatterns = _with_alternate_slash(_canonical) + [
    re_path(
        r'^observations/[^/]+(?:/(?:metadata|ephemeris|file|fits-header|pds-label))?/?$',
        views.InvalidResourceIdView.as_view(),
    ),
    re_path(r'^observatories/[^/]+/?$', views.InvalidResourceIdView.as_view()),
    re_path(r'^files/[^/]+(?:/download)?/?$', views.InvalidResourceIdView.as_view()),
]
