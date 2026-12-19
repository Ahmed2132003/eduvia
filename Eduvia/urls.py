from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.http import HttpResponse
from pages.views import robots_txt, sitemap_xml
from core import pwa

def health_check(request):
    return HttpResponse("OK")

urlpatterns = [
    path('panel/', include('core.urls')),
    path('i18n/', include('django.conf.urls.i18n')),
    path('admin/', admin.site.urls, name='admin_dashboard'),
    path('accounts/', include('accounts.urls', namespace='accounts')),
    path('healthcheck/', health_check),
    # E40: من الجذر، مش من /static/، عشان الـ service worker يمسك كل الموقع
    path('sw.js', pwa.service_worker, name='service_worker'),
    path('manifest.webmanifest', pwa.manifest, name='web_manifest'),
    path('sitemap.xml', sitemap_xml, name='sitemap'),
    path('robots.txt', robots_txt, name='robots_txt'),
    path('', include('pages.urls')),
    path('courses/', include('courses.urls')),
    path('assistant/', include('assistant.urls')),
    path("competitions/", include("competitions.urls")),
    path('performance/', include('performance_analysis.urls')),
    path('projects/', include('projects.urls')),
    path('payments/', include('payments.urls')),
    path('skills_market/', include('skills_market.urls')),
    path("mentorship/", include("mentorship.urls")),
    path('workshops/', include('workshops.urls')),
    path('groups/', include('groups.urls', namespace='groups')),
    path('chatbot/', include('chatbot.urls', namespace='chatbot')),
    path('notifications/', include('notifications.urls')),
    path('parents/', include('parents.urls')),

    # ── API namespace (existing — untouched) ──────────────────────────────────
    path('api/marketplace/', include('marketplace.urls')),

    # ── Friendly HTML URLs  /marketplace/...  ────────────────────────────────
    # Uses a separate urls file to avoid name conflicts.
    # Gives you:
    #   /marketplace/access-restricted/
    #   /marketplace/wallet/
    #   /marketplace/my-courses/
    path('marketplace/', include('marketplace.html_urls')),
]

# Media files
urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)