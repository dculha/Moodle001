import logging
import time

from django.core.management.base import BaseCommand
from django.db import OperationalError, close_old_connections, connection

from identity.password_reset import send_queued

logger = logging.getLogger(__name__)
PAUSE = 5  # seconds


class Command(BaseCommand):
    help = "Sends queued password reset emails. Keep it running next to the site."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Stop when the queue is empty.")

    def handle(self, *, once, **options):
        if once:
            send_queued()
            return
        self.stdout.write("Sending emails. Stop with Control+C.")
        try:
            while True:
                close_old_connections()
                try:
                    send_queued()
                except OperationalError:  # the database may be restarting
                    logger.exception("The database is not available, trying again")
                    connection.close()
                time.sleep(PAUSE)
        except KeyboardInterrupt:
            pass
