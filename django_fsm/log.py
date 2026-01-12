from __future__ import annotations

import contextlib
import typing
from dataclasses import dataclass

from django.db import models

from .signals import post_transition

if typing.TYPE_CHECKING:  # pragma: no cover
    from . import _Field
    from . import _StateValue
    from .models import TransitionLogBase


__all__ = [
    "FSMLogDescriptor",
    "track",
]


_ModelT = typing.TypeVar("_ModelT", bound=models.Model)


@dataclass(frozen=True)
class TrackConfig:
    log_model: type[TransitionLogBase]
    relation_field: str


_registry: dict[type[models.Model], TrackConfig] = {}

NOTSET = object()


class FSMLogDescriptor:
    ATTR_PREFIX = "__django_fsm_log_attr_"

    def __init__(self, instance: models.Model, attrs: dict[str, typing.Any]) -> None:
        self.instance = instance
        self.attrs = attrs

    def __enter__(self) -> typing.Self:
        for name, value in self.attrs.items():
            setattr(self.instance, self.ATTR_PREFIX + name, value)
        return self

    def __exit__(self, *args: object) -> None:
        for name in self.attrs:
            with contextlib.suppress(AttributeError):
                delattr(self.instance, self.ATTR_PREFIX + name)


def track(
    *,
    log_model: type[TransitionLogBase],
    relation_field: str,
) -> typing.Callable[[type[_ModelT]], type[_ModelT]]:
    def decorator(model_cls: type[_ModelT]) -> type[_ModelT]:
        if model_cls._meta.abstract:  # pragma: no cover
            raise TypeError("django_fsm.track cannot be used with abstract models")

        _registry[model_cls] = TrackConfig(
            log_model=log_model,
            relation_field=relation_field,
        )

        post_transition.connect(
            _log_transition,
            sender=model_cls,
            dispatch_uid=f"django_fsm.track.{model_cls._meta.label_lower}",
            weak=False,
        )
        return model_cls

    return decorator


def _log_transition(
    sender: type[models.Model],
    instance: models.Model,
    name: str,
    source: _StateValue,
    target: _StateValue,
    field: _Field,
    **kwargs: typing.Any,
) -> None:
    config = _registry.get(sender)
    if not config or instance.pk is None:  # pragma: no cover
        return

    log_model = config.log_model

    log_model._default_manager.using(instance._state.db).create(
        **{
            "transition": name,
            "state_field": field.name,
            "source_state": _coerce_state(source),
            "state": _coerce_state(target),
            "by": _extract_log_value(instance, "by"),
            "description": _extract_log_value(instance, "description"),
            config.relation_field: instance,
        }
    )


def _coerce_state(value: _StateValue | None) -> _StateValue | None:
    if isinstance(value, models.Model):
        return str(value.pk)
    return value


def _extract_log_value(instance: models.Model, attribute: str) -> typing.Any:
    return getattr(instance, f"{FSMLogDescriptor.ATTR_PREFIX}{attribute}", None)
