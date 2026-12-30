import logging
import time

from django.core.management.base import BaseCommand
from django.db import OperationalError, close_old_connections, connection

from identity import invitations, password_reset
from identity.hooks import email_queues

logger = logging.getLogger(__name__)
PAUSE = 5  # seconds


def send_queued():
    """Empty the queues. After each email it starts at the first again, so that a
    password reset never waits for many notifications."""
    queues = [password_reset.handle_next, invitations.handle_next, *email_queues]
    while any(handle_next() for handle_next in queues):
        pass


class Command(BaseCommand):
    help = "Sends queued emails. Keep it running next to the site."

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
