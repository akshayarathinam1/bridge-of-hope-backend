"""Lightweight health check; the real DB query keeps a free Supabase project active."""

from django.http import JsonResponse

from apps.campaigns.models import Campaign


def health(request):
    try:
        Campaign.objects.exists()
    except Exception:
        return JsonResponse({"status": "error"}, status=503)
    return JsonResponse({"status": "ok"})
