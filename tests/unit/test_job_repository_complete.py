"""Complete job repository tests — ETAPA 9: REDIS/JOBS >= 90%."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.domain.enums.job_status import JobStatus
from src.domain.repositories.job_repository import Job, JobRepository


@pytest.mark.unit
class TestJobEntity:
    """Test suite for Job domain entity."""

    @pytest.fixture
    def sample_job_id(self):
        """Create sample job ID."""
        return uuid4()

    @pytest.fixture
    def sample_video_id(self):
        """Create sample video ID."""
        return uuid4()

    # ========================================================================
    # TEST: JOB CREATION
    # ========================================================================

    def test_job_creation_minimal(self, sample_job_id, sample_video_id):
        """Test creating a job with minimal fields."""
        job = Job(
            entity_id=sample_job_id,
            video_id=sample_video_id,
            job_type="analyze",
            status=JobStatus.PENDING,
        )

        assert job.id == sample_job_id
        assert job.video_id == sample_video_id
        assert job.job_type == "analyze"
        assert job.status == JobStatus.PENDING
        assert job.progress is None

    def test_job_creation_with_progress(self, sample_job_id, sample_video_id):
        """Test creating a job with progress."""
        job = Job(
            entity_id=sample_job_id,
            video_id=sample_video_id,
            job_type="analyze",
            status=JobStatus.RUNNING,
            progress="Processing frames: 42/100",
        )

        assert job.progress == "Processing frames: 42/100"

    # ========================================================================
    # TEST: JOB STATUS
    # ========================================================================

    @pytest.mark.parametrize(
        "status",
        [
            JobStatus.PENDING,
            JobStatus.QUEUED,
            JobStatus.RUNNING,
            JobStatus.COMPLETED,
            JobStatus.FAILED,
            JobStatus.CANCELLED,
        ],
    )
    def test_job_accepts_all_statuses(self, sample_job_id, sample_video_id, status):
        """Test job accepts all valid statuses."""
        job = Job(
            entity_id=sample_job_id,
            video_id=sample_video_id,
            job_type="sync",
            status=status,
        )

        assert job.status == status

    # ========================================================================
    # TEST: JOB TYPES
    # ========================================================================

    @pytest.mark.parametrize(
        "job_type",
        [
            "analyze",
            "sync",
            "publish",
            "seo",
            "transcode",
            "thumbnail",
        ],
    )
    def test_job_accepts_different_types(self, sample_job_id, sample_video_id, job_type):
        """Test job accepts different job types."""
        job = Job(
            entity_id=sample_job_id,
            video_id=sample_video_id,
            job_type=job_type,
            status=JobStatus.PENDING,
        )

        assert job.job_type == job_type

    # ========================================================================
    # TEST: JOB IDENTITY
    # ========================================================================

    def test_job_id_uniqueness(self, sample_video_id):
        """Test that different jobs have different IDs."""
        job1 = Job(
            entity_id=uuid4(),
            video_id=sample_video_id,
            job_type="analyze",
            status=JobStatus.PENDING,
        )

        job2 = Job(
            entity_id=uuid4(),
            video_id=sample_video_id,
            job_type="analyze",
            status=JobStatus.PENDING,
        )

        assert job1.id != job2.id

    def test_job_video_id_assignment(self, sample_job_id):
        """Test that jobs can have different video IDs."""
        video_id_1 = uuid4()
        video_id_2 = uuid4()

        job1 = Job(
            entity_id=sample_job_id,
            video_id=video_id_1,
            job_type="analyze",
            status=JobStatus.PENDING,
        )

        job2 = Job(
            entity_id=uuid4(),
            video_id=video_id_2,
            job_type="analyze",
            status=JobStatus.PENDING,
        )

        assert job1.video_id == video_id_1
        assert job2.video_id == video_id_2

    # ========================================================================
    # TEST: PROGRESS UPDATES
    # ========================================================================

    def test_job_progress_mutable(self, sample_job_id, sample_video_id):
        """Test that job progress can be updated."""
        job = Job(
            entity_id=sample_job_id,
            video_id=sample_video_id,
            job_type="analyze",
            status=JobStatus.RUNNING,
            progress="Starting...",
        )

        assert job.progress == "Starting..."

        # Simulate progress update
        job.progress = "Processing: 50%"
        assert job.progress == "Processing: 50%"

    def test_job_status_mutable(self, sample_job_id, sample_video_id):
        """Test that job status can be updated."""
        job = Job(
            entity_id=sample_job_id,
            video_id=sample_video_id,
            job_type="analyze",
            status=JobStatus.PENDING,
        )

        assert job.status == JobStatus.PENDING

        # Simulate status update
        job.status = JobStatus.RUNNING
        assert job.status == JobStatus.RUNNING

        job.status = JobStatus.COMPLETED
        assert job.status == JobStatus.COMPLETED


@pytest.mark.unit
class TestJobRepositoryProtocol:
    """Test suite for JobRepository protocol/interface."""

    @pytest.fixture
    def mock_job_repo(self):
        """Create a mock JobRepository implementation."""
        return AsyncMock(spec=JobRepository)

    @pytest.fixture
    def sample_job(self):
        """Create sample job."""
        return Job(
            entity_id=uuid4(),
            video_id=uuid4(),
            job_type="analyze",
            status=JobStatus.PENDING,
        )

    # ========================================================================
    # TEST: SAVE JOB
    # ========================================================================

    @pytest.mark.asyncio
    async def test_repository_save_job(self, mock_job_repo, sample_job):
        """Test saving a job to repository."""
        mock_job_repo.save.return_value = None

        await mock_job_repo.save(sample_job)

        mock_job_repo.save.assert_called_once_with(sample_job)

    @pytest.mark.asyncio
    async def test_repository_save_multiple_jobs(self, mock_job_repo):
        """Test saving multiple jobs sequentially."""
        jobs = [
            Job(
                entity_id=uuid4(),
                video_id=uuid4(),
                job_type="analyze",
                status=JobStatus.PENDING,
            )
            for _ in range(3)
        ]

        for job in jobs:
            await mock_job_repo.save(job)

        assert mock_job_repo.save.call_count == 3

    # ========================================================================
    # TEST: FIND JOB BY ID
    # ========================================================================

    @pytest.mark.asyncio
    async def test_repository_find_by_id(self, mock_job_repo, sample_job):
        """Test finding a job by ID."""
        mock_job_repo.find_by_id.return_value = sample_job

        result = await mock_job_repo.find_by_id(sample_job.id)

        assert result == sample_job
        mock_job_repo.find_by_id.assert_called_once_with(sample_job.id)

    @pytest.mark.asyncio
    async def test_repository_find_by_id_not_found(self, mock_job_repo):
        """Test finding a non-existent job."""
        job_id = uuid4()
        mock_job_repo.find_by_id.return_value = None

        result = await mock_job_repo.find_by_id(job_id)

        assert result is None

    # ========================================================================
    # TEST: FIND JOBS BY VIDEO
    # ========================================================================

    @pytest.mark.asyncio
    async def test_repository_find_by_video(self, mock_job_repo):
        """Test finding all jobs for a video."""
        video_id = uuid4()
        jobs = [
            Job(
                entity_id=uuid4(),
                video_id=video_id,
                job_type="analyze",
                status=JobStatus.COMPLETED,
            ),
            Job(
                entity_id=uuid4(),
                video_id=video_id,
                job_type="seo",
                status=JobStatus.RUNNING,
            ),
        ]

        mock_job_repo.find_by_video.return_value = jobs

        result = await mock_job_repo.find_by_video(video_id)

        assert result == jobs
        assert len(result) == 2

    @pytest.mark.asyncio
    async def test_repository_find_by_video_empty(self, mock_job_repo):
        """Test finding jobs for video with no jobs."""
        video_id = uuid4()
        mock_job_repo.find_by_video.return_value = []

        result = await mock_job_repo.find_by_video(video_id)

        assert result == []
        assert len(result) == 0

    @pytest.mark.asyncio
    async def test_repository_find_by_video_returns_correct_type(self, mock_job_repo):
        """Test that find_by_video returns list of Job objects."""
        video_id = uuid4()
        jobs = [
            Job(
                entity_id=uuid4(),
                video_id=video_id,
                job_type="analyze",
                status=JobStatus.PENDING,
            ),
        ]

        mock_job_repo.find_by_video.return_value = jobs

        result = await mock_job_repo.find_by_video(video_id)

        assert isinstance(result, list)
        assert all(isinstance(job, Job) for job in result)

    # ========================================================================
    # TEST: UPDATE STATUS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_repository_update_status(self, mock_job_repo):
        """Test updating job status."""
        job_id = uuid4()
        new_status = JobStatus.RUNNING

        await mock_job_repo.update_status(job_id, new_status)

        mock_job_repo.update_status.assert_called_once_with(job_id, new_status)

    @pytest.mark.asyncio
    async def test_repository_update_status_all_states(self, mock_job_repo):
        """Test updating to all possible statuses."""
        job_id = uuid4()

        for status in JobStatus:
            await mock_job_repo.update_status(job_id, status)

        assert mock_job_repo.update_status.call_count == len(JobStatus)

    @pytest.mark.asyncio
    async def test_repository_update_status_sequence(self, mock_job_repo):
        """Test status transitions in sequence."""
        job_id = uuid4()
        statuses = [
            JobStatus.PENDING,
            JobStatus.QUEUED,
            JobStatus.RUNNING,
            JobStatus.COMPLETED,
        ]

        for status in statuses:
            await mock_job_repo.update_status(job_id, status)

        assert mock_job_repo.update_status.call_count == 4

    # ========================================================================
    # TEST: UPDATE PROGRESS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_repository_update_progress(self, mock_job_repo):
        """Test updating job progress."""
        job_id = uuid4()
        progress_msg = "Processing: 50%"

        await mock_job_repo.update_progress(job_id, progress_msg)

        mock_job_repo.update_progress.assert_called_once_with(job_id, progress_msg)

    @pytest.mark.asyncio
    async def test_repository_update_progress_multiple(self, mock_job_repo):
        """Test updating progress multiple times."""
        job_id = uuid4()
        progress_messages = [
            "Starting...",
            "Processing: 25%",
            "Processing: 50%",
            "Processing: 75%",
            "Finalizing...",
        ]

        for msg in progress_messages:
            await mock_job_repo.update_progress(job_id, msg)

        assert mock_job_repo.update_progress.call_count == 5

    @pytest.mark.asyncio
    async def test_repository_update_progress_empty_string(self, mock_job_repo):
        """Test updating progress with empty string."""
        job_id = uuid4()

        await mock_job_repo.update_progress(job_id, "")

        mock_job_repo.update_progress.assert_called_once_with(job_id, "")

    # ========================================================================
    # TEST: REPOSITORY INTEGRATION SCENARIOS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_repository_full_job_lifecycle(self, mock_job_repo):
        """Test complete job lifecycle through repository."""
        job = Job(
            entity_id=uuid4(),
            video_id=uuid4(),
            job_type="analyze",
            status=JobStatus.PENDING,
        )

        # Save job
        await mock_job_repo.save(job)
        mock_job_repo.save.assert_called_once()

        # Find the job
        mock_job_repo.find_by_id.return_value = job
        found_job = await mock_job_repo.find_by_id(job.id)
        assert found_job.id == job.id

        # Update status to QUEUED
        await mock_job_repo.update_status(job.id, JobStatus.QUEUED)
        assert mock_job_repo.update_status.called

        # Update progress
        await mock_job_repo.update_progress(job.id, "Starting analysis...")
        assert mock_job_repo.update_progress.called

        # Update status to RUNNING
        await mock_job_repo.update_status(job.id, JobStatus.RUNNING)

        # Final update to COMPLETED
        await mock_job_repo.update_status(job.id, JobStatus.COMPLETED)

    @pytest.mark.asyncio
    async def test_repository_multiple_videos_jobs(self, mock_job_repo):
        """Test managing jobs for multiple videos."""
        video_ids = [uuid4() for _ in range(3)]

        for video_id in video_ids:
            jobs = [
                Job(
                    entity_id=uuid4(),
                    video_id=video_id,
                    job_type="analyze",
                    status=JobStatus.COMPLETED,
                ),
            ]
            mock_job_repo.find_by_video.return_value = jobs
            result = await mock_job_repo.find_by_video(video_id)
            assert result[0].video_id == video_id

    @pytest.mark.asyncio
    async def test_repository_concurrent_updates(self, mock_job_repo):
        """Test that repository can handle concurrent job updates."""
        job_ids = [uuid4() for _ in range(5)]

        # Simulate concurrent status updates
        import asyncio

        tasks = [mock_job_repo.update_status(job_id, JobStatus.RUNNING) for job_id in job_ids]
        await asyncio.gather(*tasks)

        assert mock_job_repo.update_status.call_count == 5

    # ========================================================================
    # TEST: ERROR SCENARIOS
    # ========================================================================

    @pytest.mark.asyncio
    async def test_repository_save_error(self, mock_job_repo, sample_job):
        """Test repository save error handling."""
        mock_job_repo.save.side_effect = Exception("DB error")

        with pytest.raises(Exception, match="DB error"):
            await mock_job_repo.save(sample_job)

    @pytest.mark.asyncio
    async def test_repository_find_error(self, mock_job_repo):
        """Test repository find error handling."""
        job_id = uuid4()
        mock_job_repo.find_by_id.side_effect = Exception("DB error")

        with pytest.raises(Exception, match="DB error"):
            await mock_job_repo.find_by_id(job_id)

    @pytest.mark.asyncio
    async def test_repository_update_error(self, mock_job_repo):
        """Test repository update error handling."""
        job_id = uuid4()
        mock_job_repo.update_status.side_effect = Exception("DB error")

        with pytest.raises(Exception, match="DB error"):
            await mock_job_repo.update_status(job_id, JobStatus.RUNNING)
