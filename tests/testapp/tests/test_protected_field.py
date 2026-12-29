from __future__ import annotations

import pytest
from django.core.exceptions import ValidationError
from django.db import models
from django.test import TestCase

import django_fsm as fsm

from ..choices import ApplicationState
from ..choices import BlogPostState


class ProtectedAccessModel(models.Model):
    status = fsm.FSMField(
        choices=ApplicationState.choices, default=ApplicationState.NEW, protected=True
    )

    objects: models.Manager[ProtectedAccessModel] = models.Manager()

    @fsm.transition(field=status, source=ApplicationState.NEW, target=ApplicationState.PUBLISHED)
    def publish(self) -> None:
        pass


class MultiProtectedAccessModel(models.Model):
    status1 = fsm.FSMField(default=ApplicationState.NEW, protected=True)
    status2 = fsm.FSMField(default=ApplicationState.NEW, protected=True)

    objects: models.Manager[MultiProtectedAccessModel] = models.Manager()


class ProtectedIntegerAccessModel(models.Model):
    state = fsm.FSMIntegerField(
        choices=BlogPostState.choices, default=BlogPostState.NEW, protected=True
    )

    objects: models.Manager[ProtectedIntegerAccessModel] = models.Manager()


class TestDirectAccessModels(TestCase):
    def test_multi_protected_field_create(self):
        instance = MultiProtectedAccessModel.objects.create()

        assert instance.status1 == ApplicationState.NEW
        assert instance.status2 == ApplicationState.NEW

    def test_no_direct_access(self):
        instance = ProtectedAccessModel()
        assert instance.status == ApplicationState.NEW

        def try_change() -> None:
            instance.status = "change"

        with pytest.raises(AttributeError):
            try_change()

        instance.publish()
        instance.save()

        assert instance.status == ApplicationState.PUBLISHED

    def test_full_clean_allows_unchanged_protected_field(self):
        instance = ProtectedAccessModel()
        instance.full_clean()

        assert instance.status == ApplicationState.NEW

        invalid = ProtectedAccessModel(status="invalid")
        with pytest.raises(ValidationError):
            invalid.full_clean()

    def test_full_clean_with_protected_integer_field(self):
        instance = ProtectedIntegerAccessModel()
        instance.full_clean()

        assert instance.state == BlogPostState.NEW
        assert isinstance(instance.state, BlogPostState)

    def test_full_clean_with_deferred_protected_field(self):
        saved = ProtectedAccessModel.objects.create()
        deferred = ProtectedAccessModel.objects.only("id").get(pk=saved.pk)

        deferred.full_clean()

        assert deferred.status == ApplicationState.NEW

    def test_protected_integer_field_rejects_bool_assignment(self):
        instance = ProtectedIntegerAccessModel()

        with pytest.raises(AttributeError):
            instance.state = False

        published = ProtectedIntegerAccessModel(state=BlogPostState.PUBLISHED)
        with pytest.raises(AttributeError):
            published.state = True
