import dramatiq

# Import tasks here when they're created
# from src.interfaces.cli.tasks import ...


@dramatiq.actor
def health_check():
    """Simple health check task."""
    return {"status": "ok"}
