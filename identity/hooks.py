"""Where other modules plug in, so that identity never depends on them."""

# Parts of the profile page: a template, and a function that takes the user and
# returns what the template gets as `entries`.
profile_panels = []

# Links on the list of users: a label and the name of a URL without arguments.
user_list_links = []

# For the `send_emails` command. Each sends one waiting email and says whether there
# was one. Password resets and invitations go before these.
email_queues = []
