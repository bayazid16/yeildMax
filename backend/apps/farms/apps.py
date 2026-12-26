from django.apps import AppConfig
from django.core.signals import request_started


class FarmsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.farms'

    def ready(self):
        # Covers every server entrypoint (Vercel WSGI/ASGI, gunicorn, runserver).
        # The bootstrap helper is idempotent and only acts on the ephemeral
        # SQLite fallback, once per process/cold start.
        from config.bootstrap import bootstrap_ephemeral_database

        request_started.connect(
            lambda sender, **kwargs: bootstrap_ephemeral_database(),
            dispatch_uid="yieldmax_cold_start_bootstrap",
            weak=False,
        )
