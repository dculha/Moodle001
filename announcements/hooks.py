"""Where notifications plug in, so that announcements never depend on them."""

# Each is called with a new announcement, in the transaction that saves it.
announcement_posted = []
