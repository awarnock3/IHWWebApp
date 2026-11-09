from django.urls import path

from . import views


app_name = 'api'

urlpatterns = [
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
    path('openapi.yaml', views.openapi_yaml, name='openapi-yaml'),
    path('openapi.json', views.openapi_json, name='openapi-json'),
    path('docs/', views.swagger_docs, name='swagger-docs'),
    path('redoc/', views.redoc_docs, name='redoc-docs'),
]
