from typing import Protocol
from uuid import UUID

from src.domain.enums.job_status import JobStatus


class Job:
    def __init__(
        self,
        entity_id: UUID,
        video_id: UUID,
        job_type: str,
        status: JobStatus,
        progress: str | None = None,
    ):
        self.id = entity_id
        self.video_id = video_id
        self.job_type = job_type
        self.status = status
        self.progress = progress


class JobRepository(Protocol):
    async def save(self, job: Job) -> None:
        """Persist a job."""
        ...

    async def find_by_id(self, job_id: UUID) -> Job | None:
        """Retrieve a job by ID."""
        ...

    async def find_by_video(self, video_id: UUID) -> list[Job]:
        """Retrieve all jobs for a video."""
        ...

    async def update_status(self, job_id: UUID, status: JobStatus) -> None:
        """Update job status."""
        ...

    async def update_progress(self, job_id: UUID, progress: str) -> None:
        """Update job progress message."""
        ...
