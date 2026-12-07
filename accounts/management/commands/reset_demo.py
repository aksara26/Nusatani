"""Reset seluruh data demo dalam satu perintah."""

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = (
        "Bersihkan data demo, lalu buat ulang akun dan data demo. "
        "Gunakan sebelum presentasi agar skenario selalu konsisten."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--yes",
            action="store_true",
            help="Konfirmasi reset data demo.",
        )

    def handle(self, *args, **options):
        if not options["yes"]:
            raise CommandError(
                "Perintah ini menghapus data demo. Jalankan lagi dengan --yes jika yakin."
            )

        verbosity = options.get("verbosity", 1)
        call_command("purge_demo_data", "--yes", verbosity=verbosity)
        call_command("seed_demo_users", "--force", verbosity=verbosity)
        call_command("seed_demo_data", "--force", verbosity=verbosity)

        self.stdout.write(self.style.SUCCESS("Data demo berhasil direset."))
