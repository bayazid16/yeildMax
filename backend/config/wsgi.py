"""
WSGI config for config project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/5.2/howto/deployment/wsgi/
"""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

from config.bootstrap import bootstrap_ephemeral_database  # noqa: E402

application = get_wsgi_application()
# Vercel's Django runtime may look for ``app`` rather than ``application``.
app = application

# Ensure /tmp/yieldmax.sqlite3 is migrated and seeded on a Vercel cold start.
bootstrap_ephemeral_database()
