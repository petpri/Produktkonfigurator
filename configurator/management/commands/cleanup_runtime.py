from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = "Hard Cleanup (FK disabled - SQLite safe)"

    def handle(self, *args, **kwargs):
        self.stdout.write("⚠️ HARD CLEANUP START")

        confirm = input("Wirklich ALLES an Laufzeitdaten löschen? (yes/no): ")
        if confirm != "yes":
            print("Abgebrochen")
            return

        with connection.cursor() as cursor:

            # 🔥 FK Checks AUS
            cursor.execute("PRAGMA foreign_keys = OFF;")

            # 🔥 ALLE Laufzeit-Tabellen leeren
            cursor.execute("DELETE FROM configurator_workflowvalue;")
            cursor.execute("DELETE FROM configurator_requestfile;")
            cursor.execute("DELETE FROM configurator_productiondata;")
            cursor.execute("DELETE FROM configurator_requestconfiguration;")

            cursor.execute("DELETE FROM configurator_requestconfigselection;")
            cursor.execute("DELETE FROM configurator_requestparameter;")

            cursor.execute("DELETE FROM configurator_customerrequest;")

            # 🔥 FK Checks wieder AN
            cursor.execute("PRAGMA foreign_keys = ON;")

        self.stdout.write("✅ HARD CLEANUP DONE")