"""Where other modules plug in, so that identity never depends on them."""

# Parts of the profile page: a template, and a function that takes the user and
# returns what the template gets as `entries`.
profile_panels = []

# For the `send_emails` command. Each sends one waiting email and says whether there
# was one. Password resets go before all of these.
email_queues = []
