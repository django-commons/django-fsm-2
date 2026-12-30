from __future__ import annotations

import pytest
from django.db import models
from django.test import TestCase

import django_fsm as fsm

from ..choices import ApplicationState


class RefreshableProtectedAccessModel(models.Model):
    status = fsm.FSMField(
        choices=ApplicationState.choices, default=ApplicationState.NEW, protected=True
    )

    objects: models.Manager[RefreshableProtectedAccessModel] = models.Manager()

    @fsm.transition(field=status, source=ApplicationState.NEW, target=ApplicationState.PUBLISHED)
    def publish(self) -> None:
        pass


class RefreshableModel(fsm.FSMModelMixin, RefreshableProtectedAccessModel):
    pass


class TestDirectAccessModels(TestCase):
    def test_no_direct_access(self):
        instance = RefreshableProtectedAccessModel()
        assert instance.status == ApplicationState.NEW

        with pytest.raises(AttributeError):
            instance.status = "change"

        instance.publish()
        instance.save()

        assert instance.status == ApplicationState.PUBLISHED

    def test_refresh_from_db(self):
        instance = RefreshableModel()
        assert instance.status == ApplicationState.NEW

        instance.save()
        instance.refresh_from_db()

        assert instance.status == ApplicationState.NEW

    def test_failed_refresh_from_db_keeps_field_protected(self):
        instance = RefreshableModel.objects.create()
        RefreshableModel.objects.filter(pk=instance.pk).delete()

        with pytest.raises(RefreshableModel.DoesNotExist):
            instance.refresh_from_db()

        with pytest.raises(AttributeError):
            RefreshableModel().status = "change"

    def test_refresh_from_db_keeps_other_instances_protected(self):
        instance = RefreshableModel.objects.create()
        other = RefreshableModel.objects.create()

        # NOTE: This simulates another thread that runs while the row is loaded
        class OtherThreadQuerySet(models.QuerySet[RefreshableModel]):
            def get(self, *args, **kwargs):
                other.status = ApplicationState.PUBLISHED
                return super().get(*args, **kwargs)

        with pytest.raises(AttributeError):
            instance.refresh_from_db(from_queryset=OtherThreadQuerySet(RefreshableModel))

        assert other.status == ApplicationState.NEW

    def test_nested_refresh_from_db(self):
        instance = RefreshableModel.objects.create()

        class RefreshingQuerySet(models.QuerySet[RefreshableModel]):
            def get(self, *args, **kwargs):
                instance.refresh_from_db()
                return super().get(*args, **kwargs)

        instance.refresh_from_db(from_queryset=RefreshingQuerySet(RefreshableModel))

        with pytest.raises(AttributeError):
            instance.status = ApplicationState.PUBLISHED

    def test_concurrent_refresh_from_db(self):
        instance = RefreshableModel()
        assert instance.status == ApplicationState.NEW

        instance.save()

        # NOTE: This simulates a concurrent update scenario
        concurrent_instance = RefreshableModel.objects.get(pk=instance.pk)
        assert concurrent_instance.status == instance.status == ApplicationState.NEW

        concurrent_instance.publish()
        assert concurrent_instance.status == ApplicationState.PUBLISHED

        concurrent_instance.save()

        assert instance.status == ApplicationState.NEW

        instance.refresh_from_db()
        assert instance.status == ApplicationState.PUBLISHED
