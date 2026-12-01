"""All SQL lives in this package. Every query is parameterised (%s / %(name)s), never built
from strings, and every query on user-owned data filters by the logged-in user's id."""
