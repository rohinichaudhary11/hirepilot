import os

from django.core.management import call_command
from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_wsgi_application()
app = application  # Vercel looks for `app`

if os.environ.get("VERCEL"):
    # Serverless cold start: the filesystem is fresh, so migrate (and seed demo data if enabled).
    call_command("migrate", interactive=False, verbosity=0)
    from django.conf import settings

    if settings.AUTO_SEED:
        from recruit.seed import seed

        seed()
