from django.core.management.base import BaseCommand

from recruit.seed import DEMO_PASSWORD, seed


class Command(BaseCommand):
    help = "Create demo users, jobs, documents and candidates (only if the database is empty)."

    def handle(self, *args, **opts):
        if seed():
            self.stdout.write(self.style.SUCCESS(f"Seeded. Users: manager / recruiter / viewer, password '{DEMO_PASSWORD}'."))
        else:
            self.stdout.write("Database already has data; nothing seeded.")
