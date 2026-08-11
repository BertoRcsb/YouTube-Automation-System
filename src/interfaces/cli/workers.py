import dramatiq

# Ensure task actors are registered when the worker starts.
from src.interfaces.cli import tasks  # noqa: F401


@dramatiq.actor
def health_check():
    """Simple health check task."""
    return {"status": "ok"}
