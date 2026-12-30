"""Where notifications plug in, so that grading never depends on them."""

# Each is called with the assignment and its grades that were just released, in the
# transaction that releases them.
grades_released = []
