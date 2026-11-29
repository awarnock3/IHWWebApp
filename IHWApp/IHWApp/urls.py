"""
URL configuration for IHWApp project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/4.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from django.views.generic import RedirectView
from api.metrics import metrics
from search.views import (
    AboutView,
    AppDocumentViewerView,
    DocumentationView,
    FileViewerView,
    TextFilesView,
)

urlpatterns = [
    path('_monitoring/metrics', metrics, name='monitoring-metrics'),
    path('admin/', admin.site.urls),
    path('api/v1/', include('api.urls')),
    path('search/', include('search.urls')),
    path('about/', AboutView.as_view(), name='about'),
    path('text-files/', TextFilesView.as_view(), name='text-files'),
    path('documentation/', DocumentationView.as_view(), name='documentation'),
    path(
        'documentation/<path:relative_path>/',
        AppDocumentViewerView.as_view(),
        name='documentation-file',
    ),
    path('file/<int:file_id>/', FileViewerView.as_view(), name='file-viewer'),
    path('', RedirectView.as_view(pattern_name='search:search', permanent=False)),
]
