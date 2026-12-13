"""Tests for the experiment loop: open after apply, close when due, pattern promotion."""

from datetime import UTC, date, datetime, timedelta

import pytest

from src.application.services.learned_patterns import LearnedPatterns
from src.application.services.learning.experiment_loop import (
    AnalyticsMetricsSource,
    after_window_days,
    close_due,
    open_after_apply,
)
from src.application.services.learning.experiments import experiments_for

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
BASE_START = date(2026, 11, 24)  # 7 dias antes de 2026-12-01
AFTER_START = date(2026, 12, 1)  # 7 dias depois de 2026-12-01
CHANNEL_BEFORE = {
    "views": 1000.0,
    "minutes_watched": 5000.0,
    "avg_view_percentage": None,
    "subscribers_gained": 100.0,
}


class FakeSource:
    """Fonte com valores fixos por data inicial da janela. Vídeos listados em `failing` falham."""

    def __init__(self, video=None, channel=None, failing=()):
        self.video = video or {}
        self.channel = channel or {}
        self.failing = set(failing)
        self.calls = []

    async def video_window(self, video_id, start, end):
        self.calls.append(("video", video_id, start, end))
        if video_id in self.failing:
            raise RuntimeError("quota")
        return dict(self.video[(video_id, start)])

    async def channel_window(self, start, end):
        self.calls.append(("channel", start, end))
        return dict(self.channel[start])


def _video(views, minutes=500.0, avg=40.0, subs=10.0):
    return {
        "views": views,
        "minutes_watched": minutes,
        "avg_view_percentage": avg,
        "subscribers_gained": subs,
    }


def _channel(views, minutes=5000.0, subs=100.0):
    return {
        "views": views,
        "minutes_watched": minutes,
        "avg_view_percentage": None,
        "subscribers_gained": subs,
    }


def _source_for(video_id, after_video, after_channel, before_video=None, before_channel=None):
    return FakeSource(
        video={
            (video_id, BASE_START): before_video or _video(100.0),
            (video_id, AFTER_START): after_video,
        },
        channel={
            BASE_START: before_channel or CHANNEL_BEFORE,
            AFTER_START: after_channel,
        },
    )


async def _open(base_dir, source, video_id="vid1", kind="title", pattern_id="p1", applied_at=T0):
    return await open_after_apply(
        base_dir,
        source=source,
        video_id=video_id,
        kind=kind,
        before_sha256="a" * 64,
        after_sha256="b" * 64,
        applied_at=applied_at,
        pattern_id=pattern_id,
    )


class TestOpenAfterApply:
    async def test_opens_with_baseline_and_control(self, tmp_path):
        source = _source_for("vid1", _video(130.0), _channel(1000.0))

        result = await _open(tmp_path, source)

        assert result["status"] == "ABERTO"
        record = experiments_for(tmp_path, "vid1")[0]
        assert record["key"] == result["key"]
        assert record["dimensions"]["baseline"]["views"] == 100.0
        assert record["dimensions"]["control_before"]["views"] == 1000.0
        assert record["dimensions"]["control_before"]["avg_view_percentage"] is None
        assert record["window_days"] == 7
        assert source.calls[0] == ("video", "vid1", BASE_START, date(2026, 11, 30))

    async def test_source_error_returns_sem_dados_and_records_nothing(self, tmp_path):
        source = FakeSource(failing={"vid1"})

        result = await _open(tmp_path, source)

        assert result["status"] == "SEM_DADOS"
        assert "quota" in result["motivo"]
        assert experiments_for(tmp_path, "vid1") == []

    async def test_zero_baseline_views_is_sem_dados(self, tmp_path):
        source = _source_for("vid1", _video(130.0), _channel(1000.0), before_video=_video(0.0))

        result = await _open(tmp_path, source)

        assert result["status"] == "SEM_DADOS"
        assert experiments_for(tmp_path, "vid1") == []

    async def test_second_title_experiment_is_recusado(self, tmp_path):
        source = _source_for("vid1", _video(130.0), _channel(1000.0))
        assert (await _open(tmp_path, source))["status"] == "ABERTO"

        result = await _open(tmp_path, source)

        assert result["status"] == "RECUSADO"
        assert "title" in result["motivo"]
        assert len(experiments_for(tmp_path, "vid1")) == 1


class TestCloseDue:
    async def _opened(self, tmp_path, video_id="vid1", pattern_id="p1"):
        source = _source_for(video_id, _video(130.0), _channel(1000.0))
        result = await open_after_apply(
            tmp_path,
            source=source,
            video_id=video_id,
            kind="title",
            before_sha256="a" * 64,
            after_sha256="b" * 64,
            applied_at=T0,
            pattern_id=pattern_id,
        )
        assert result["status"] == "ABERTO"
        return result["key"]

    async def test_promotes_when_video_up_30_percent_and_channel_flat(self, tmp_path):
        await self._opened(tmp_path)
        source = _source_for("vid1", _video(130.0, minutes=650.0), _channel(1000.0))

        report = await close_due(tmp_path, source=source, now=T0 + timedelta(days=7))

        assert report["erros"] == []
        assert report["fechados"][0]["verdict"] == "promote"
        assert report["rollback"] == []
        assert experiments_for(tmp_path, "vid1")[0]["status"] == "CLOSED"

    async def test_does_not_promote_when_whole_channel_rose_the_same(self, tmp_path):
        await self._opened(tmp_path)
        source = _source_for(
            "vid1",
            _video(130.0, minutes=650.0, subs=13.0),
            _channel(1300.0, minutes=6500.0, subs=130.0),
        )

        report = await close_due(tmp_path, source=source, now=T0 + timedelta(days=7))

        assert report["fechados"][0]["verdict"] == "keep_observing"
        assert report["promovidos"] == []

    async def test_rollback_when_video_drops_10_percent(self, tmp_path):
        await self._opened(tmp_path)
        source = _source_for("vid1", _video(90.0, minutes=450.0, subs=9.0), _channel(1000.0))

        report = await close_due(tmp_path, source=source, now=T0 + timedelta(days=7))

        assert report["fechados"][0]["verdict"] == "rollback"
        assert report["rollback"] == ["vid1"]

    async def test_experiment_not_yet_due_stays_open(self, tmp_path):
        await self._opened(tmp_path)
        source = _source_for("vid1", _video(130.0), _channel(1000.0))

        report = await close_due(tmp_path, source=source, now=T0 + timedelta(days=6))

        assert report == {"fechados": [], "promovidos": [], "rollback": [], "erros": []}
        assert source.calls == []
        assert experiments_for(tmp_path, "vid1")[0]["status"] == "OPEN"

    async def test_metric_error_goes_to_erros_and_stays_open(self, tmp_path):
        await self._opened(tmp_path)
        source = FakeSource(failing={"vid1"})

        report = await close_due(tmp_path, source=source, now=T0 + timedelta(days=7))

        assert report["fechados"] == []
        assert len(report["erros"]) == 1
        assert experiments_for(tmp_path, "vid1")[0]["status"] == "OPEN"

    async def test_missing_after_views_stays_open(self, tmp_path):
        await self._opened(tmp_path)
        source = _source_for("vid1", _video(None), _channel(1000.0))

        report = await close_due(tmp_path, source=source, now=T0 + timedelta(days=7))

        assert report["fechados"] == []
        assert "continua aberto" in report["erros"][0]["motivo"]
        assert experiments_for(tmp_path, "vid1")[0]["status"] == "OPEN"

    async def test_third_promotion_of_same_pattern_promotes_it(self, tmp_path):
        patterns = LearnedPatterns(path=tmp_path / "lp.yaml")
        video_ids = ["vid1", "vid2", "vid3"]
        for video_id in video_ids:
            await self._opened(tmp_path, video_id=video_id, pattern_id="pat-x")
        source = FakeSource(
            video={
                **{(v, BASE_START): _video(100.0) for v in video_ids},
                **{(v, AFTER_START): _video(130.0, minutes=650.0) for v in video_ids},
            },
            channel={BASE_START: CHANNEL_BEFORE, AFTER_START: _channel(1000.0)},
        )

        report = await close_due(
            tmp_path, source=source, now=T0 + timedelta(days=7), patterns=patterns
        )

        assert [item["verdict"] for item in report["fechados"]] == ["promote"] * 3
        assert report["promovidos"] == ["pat-x"]
        assert report["erros"] == []
        pattern = next(p for p in patterns.all() if p.id == "pat-x")
        assert pattern.status == "baseline"
        assert pattern.evidence["experiment_key"] == "vid3:experiment:1"


class TestAnalyticsMetricsSource:
    async def test_maps_columns_and_keeps_absent_as_none(self):
        class FakeClient:
            async def get_video_metrics(self, video_ids, start, end):
                assert video_ids == ["vid9"]
                return [
                    {"video": "other", "views": 1.0},
                    {
                        "video": "vid9",
                        "views": 12,
                        "estimatedMinutesWatched": 3.5,
                        "averageViewPercentage": 41.2,
                        "subscribersGained": 1,
                    },
                ]

            async def get_channel_totals(self, start, end):
                return {"views": 900, "estimatedMinutesWatched": 4000, "subscribersLost": 2}

        source = AnalyticsMetricsSource(FakeClient())

        video = await source.video_window("vid9", BASE_START, date(2026, 11, 30))
        channel = await source.channel_window(BASE_START, date(2026, 11, 30))

        assert video == {
            "views": 12.0,
            "minutes_watched": 3.5,
            "avg_view_percentage": 41.2,
            "subscribers_gained": 1.0,
        }
        assert channel == {
            "views": 900.0,
            "minutes_watched": 4000.0,
            "avg_view_percentage": None,
            "subscribers_gained": None,
        }

    async def test_video_without_row_is_all_none(self):
        class EmptyClient:
            async def get_video_metrics(self, video_ids, start, end):
                return []

            async def get_channel_totals(self, start, end):
                return {}

        source = AnalyticsMetricsSource(EmptyClient())

        video = await source.video_window("vid9", BASE_START, date(2026, 11, 30))

        assert all(value is None for value in video.values())
        assert set(video) == {
            "views",
            "minutes_watched",
            "avg_view_percentage",
            "subscribers_gained",
        }


ESTUDO = "cover:estudo_018"


class TestEstudoWindow14:
    async def _opened_estudo(self, tmp_path, video_id="vid1", before_video=None):
        source = _source_for(
            video_id,
            _video(130.0),
            _channel(1000.0),
            before_video=before_video,
        )
        result = await open_after_apply(
            tmp_path,
            source=source,
            video_id=video_id,
            kind="cover",
            before_sha256="a" * 64,
            after_sha256="b" * 64,
            applied_at=T0,
            pattern_id=ESTUDO,
        )
        assert result["status"] == "ABERTO"
        return result["key"]

    def test_after_window_days_uses_pattern_minimum(self):
        assert after_window_days(7, ESTUDO) == 14
        assert after_window_days(7, "p1") == 7
        assert after_window_days(28, ESTUDO) == 28
        assert after_window_days(7, None) == 7

    async def test_not_closed_at_7_days_even_if_recorded_with_7(self, tmp_path):
        await self._opened_estudo(tmp_path)
        source = FakeSource()

        report = await close_due(tmp_path, source=source, now=T0 + timedelta(days=7))

        assert report == {"fechados": [], "promovidos": [], "rollback": [], "erros": []}
        assert source.calls == []
        assert experiments_for(tmp_path, "vid1")[0]["status"] == "OPEN"

    async def test_closes_at_14_days_and_normalizes_after_to_7_day_base(self, tmp_path):
        await self._opened_estudo(tmp_path)
        # Depois de 14 dias: o dobro das views e dos minutos do canal e do vídeo.
        source = _source_for(
            "vid1",
            _video(260.0, minutes=1300.0, avg=40.0, subs=20.0),
            _channel(2000.0, minutes=10000.0, subs=200.0),
        )

        report = await close_due(tmp_path, source=source, now=T0 + timedelta(days=14))

        assert report["erros"] == []
        assert report["fechados"][0]["verdict"] == "promote"
        assert source.calls[0] == ("video", "vid1", AFTER_START, date(2026, 12, 14))
        result = experiments_for(tmp_path, "vid1")[0]["result"]
        assert result["after"]["views"] == 130.0
        assert result["ratios"]["views"] == pytest.approx(1.3)
        # O canal não tem taxa de visualização: a métrica fica em "missing", nunca vira zero.
        assert "avg_view_percentage" in result["missing"]

    async def test_small_sample_waits_then_closes_as_sem_amostra(self, tmp_path):
        await self._opened_estudo(tmp_path, before_video=_video(1.0))
        small = _source_for("vid1", _video(0.0), _channel(1000.0), before_video=_video(1.0))

        # Dia 14: base 1 + depois 0 < 50 views, ainda dentro dos 28 dias: aguarda.
        report = await close_due(tmp_path, source=small, now=T0 + timedelta(days=14))

        assert report["fechados"] == []
        assert report["rollback"] == []
        assert len(report["aguardando"]) == 1
        assert report["aguardando"][0]["key"] == "vid1:experiment:1"
        assert experiments_for(tmp_path, "vid1")[0]["status"] == "OPEN"

        # Dia 28: fecha como sem_amostra, sem rollback mesmo com queda.
        report = await close_due(tmp_path, source=small, now=T0 + timedelta(days=28))

        assert report["fechados"][0]["verdict"] == "sem_amostra"
        assert report["rollback"] == []
        assert report["promovidos"] == []
        assert experiments_for(tmp_path, "vid1")[0]["status"] == "CLOSED"

    async def test_p1_pattern_keeps_7_day_window_and_no_aguardando_key(self, tmp_path):
        source = _source_for("vid1", _video(130.0, minutes=650.0), _channel(1000.0))
        opened = await open_after_apply(
            tmp_path,
            source=source,
            video_id="vid1",
            kind="title",
            before_sha256="a" * 64,
            after_sha256="b" * 64,
            applied_at=T0,
            pattern_id="p1",
        )
        assert opened["status"] == "ABERTO"

        report = await close_due(tmp_path, source=source, now=T0 + timedelta(days=7))

        assert "aguardando" not in report
        assert report["fechados"][0]["verdict"] == "promote"
