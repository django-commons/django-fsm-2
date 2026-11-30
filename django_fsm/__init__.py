"""
State tracking functionality for django models
"""

from __future__ import annotations

import abc
import contextlib
import inspect
import typing
from functools import partialmethod
from functools import wraps

try:
    from typing import override
except ImportError:  # pragma: no cover
    # Py<3.12
    from typing_extensions import override

from django import VERSION as DJANGO_VERSION
from django.apps import apps as django_apps
from django.db import models
from django.db.models import Field
from django.db.models import QuerySet
from django.db.models.query_utils import DeferredAttribute
from django.db.models.signals import class_prepared
from django.dispatch import receiver

from .exceptions import ConcurrentTransition
from .exceptions import InvalidResultState
from .exceptions import InvalidTransition
from .exceptions import NoTransition
from .exceptions import TransitionConditionsUnmet
from .exceptions import TransitionNotAllowed
from .signals import post_transition
from .signals import pre_transition

if typing.TYPE_CHECKING:  # pragma: no cover
    from typing import Self

    from django.contrib.auth.models import AbstractUser
    from django.contrib.auth.models import AnonymousUser
    from django.contrib.auth.models import PermissionsMixin

    UserWithPermissions: typing.TypeAlias = AbstractUser | AnonymousUser | PermissionsMixin

    _Field: typing.TypeAlias = models.Field[typing.Any, typing.Any]
    CharField: typing.TypeAlias = models.CharField[str, str]
    IntegerField: typing.TypeAlias = models.IntegerField[int, int]
    ForeignKey: typing.TypeAlias = models.ForeignKey[typing.Any, typing.Any]

    _FSMModel: typing.TypeAlias = models.Model
    _StateValue: typing.TypeAlias = str | int | models.Choices
    _M = typing.TypeVar("_M", bound=models.Model)
    _Permission: typing.TypeAlias = str | typing.Callable[[_M, UserWithPermissions], bool]
    _Condition: typing.TypeAlias = typing.Callable[[_M], bool]

    _TransitionF = typing.TypeVar(
        "_TransitionF",
        bound=typing.Callable[..., _StateValue | typing.Any | None],
    )

    class _TransitionMethod(typing.Protocol):
        """A `@transition`-decorated method"""

        __name__: str

        _django_fsm: FSMMeta

        def __call__(self, *args: typing.Any, **kwargs: typing.Any) -> typing.Any: ...

else:
    _FSMModel = object
    _Field = object
    CharField = models.CharField
    IntegerField = models.IntegerField
    ForeignKey = models.ForeignKey
    Self = typing.Any

__all__ = [
    "GET_STATE",
    "RETURN_VALUE",
    "ConcurrentTransition",
    "ConcurrentTransitionMixin",
    "FSMField",
    "FSMFieldMixin",
    "FSMIntegerField",
    "FSMKeyField",
    "FSMModelMixin",
    "InvalidTransition",
    "NoTransition",
    "TransitionConditionsUnmet",
    "TransitionNotAllowed",
    "can_proceed",
    "has_transition_perm",
    "transition",
]


ANY_STATE = "*"
ANY_OTHER_STATE = "+"


class Transition:
    def __init__(
        self,
        method: _TransitionF,
        source: _StateValue,
        target: _StateValue,
        on_error: _StateValue | None,
        conditions: typing.Sequence[_Condition[_FSMModel]] | None,
        permission: _Permission[_FSMModel] | None,
        custom: dict[str, typing.Any] | None,
    ) -> None:
        self.method = method
        self.source = source
        self.target = target
        self.on_error = on_error
        self.conditions = conditions or []
        self.permission = permission
        self.custom = custom or {}

    @property
    def name(self) -> str:
        return self.method.__name__

    @property
    def qualname(self) -> str:
        return self.method.__qualname__

    def has_perm(self, instance: _FSMModel, user: UserWithPermissions) -> bool:
        if not self.permission:
            return True
        if callable(self.permission):
            return bool(self.permission(instance, user))
        if user.has_perm(self.permission, instance):
            return True
        if user.has_perm(self.permission):  # noqa: SIM103
            return True
        return False

    def __hash__(self) -> int:
        return hash(self.qualname)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Transition):
            return hash(other) == hash(self)
        if isinstance(other, str):
            return other == self.name
        return False


def get_available_FIELD_transitions(  # noqa: N802
    instance: _FSMModel,
    field: FSMFieldMixin,
) -> typing.Generator[Transition | None]:
    """
    List of transitions available in current model state
    with all conditions met
    """
    curr_state = field.get_state(instance)
    transitions = field.transitions[instance.__class__]

    for transition in transitions.values():
        meta: FSMMeta = transition._django_fsm
        if meta.has_transition(curr_state) and meta.conditions_met(instance, curr_state):
            yield meta.get_transition(curr_state)


def get_all_FIELD_transitions(  # noqa: N802
    instance: _FSMModel,
    field: FSMFieldMixin,
) -> typing.Generator[Transition]:
    """
    List of all transitions available in current model state
    """
    return field.get_all_transitions(instance.__class__)


def get_available_user_FIELD_transitions(  # noqa: N802
    instance: _FSMModel,
    user: UserWithPermissions,
    field: FSMFieldMixin,
) -> typing.Generator[Transition]:
    """
    List of transitions available in current model state
    with all conditions met and user have rights on it
    """
    for transition in get_available_FIELD_transitions(instance, field):
        if transition and transition.has_perm(instance, user):
            yield transition


class FSMMeta:
    """
    Models methods transitions meta information
    """

    field: FSMFieldMixin
    transitions: dict[_StateValue, Transition]  # source -> Transition

    def __init__(
        self,
        field: FSMFieldMixin | str,
        method: typing.Callable[[typing.Any], typing.Any],
    ) -> None:
        self.field = field
        self.transitions = {}

    def get_transition(self, source: _StateValue | None) -> Transition | None:
        return (
            self.transitions.get(source, None)  # type: ignore[arg-type]
            or self.transitions.get(ANY_STATE, None)
            or self.transitions.get(ANY_OTHER_STATE, None)
        )

    def add_transition(
        self,
        method: _TransitionMethod,
        source: _StateValue,
        target: _StateValue,
        on_error: _StateValue | None = None,
        conditions: typing.Sequence[_Condition[_FSMModel]] | None = None,
        permission: _Permission[_FSMModel] | None = None,
        custom: dict[str, typing.Any] | None = None,
    ) -> None:
        if source in self.transitions:
            raise AssertionError(f"Duplicate transition for {source} state")

        self.transitions[source] = Transition(
            method=method,
            source=source,
            target=target,
            on_error=on_error,
            conditions=conditions,
            permission=permission,
            custom=custom,
        )

    def has_transition(self, state: _StateValue | None) -> bool:
        """
        Lookup if any transition exists from current model state using current method
        """
        if state in self.transitions:
            return True

        if ANY_STATE in self.transitions:
            return True

        if (  # noqa: SIM103
            ANY_OTHER_STATE in self.transitions
            and self.transitions[ANY_OTHER_STATE].target != state
        ):
            return True

        return False

    def conditions_met(self, instance: _FSMModel, state: _StateValue | None) -> bool:
        """
        Check if all conditions have been met
        """
        transition = self.get_transition(state)

        if transition is None:
            return False

        if transition.conditions is None:
            return True

        return all(condition(instance) for condition in transition.conditions)

    def get_first_unmet_condition(
        self, instance: _FSMModel, state: _StateValue | None
    ) -> _Condition[_FSMModel] | None:
        """
        Return the first condition callable that is not met, or None.

        Evaluates conditions in declaration order, short-circuiting on first
        failure — identical evaluation semantics to conditions_met().
        """
        transition = self.get_transition(state)

        if transition is None or transition.conditions is None:
            return None

        for condition in transition.conditions:
            if not condition(instance):
                return condition

        return None

    def has_transition_perm(
        self, instance: _FSMModel, state: _StateValue | None, user: UserWithPermissions
    ) -> bool:
        transition = self.get_transition(state)

        if not transition:
            return False

        return transition.has_perm(instance, user)

    def next_state(self, current_state: _StateValue | None) -> _StateValue:
        transition = self.get_transition(current_state)

        if transition is None:  # pragma: no cover
            raise NoTransition(f"No transition from {current_state}")

        return transition.target

    def exception_state(self, current_state: _StateValue | None) -> _StateValue | None:
        transition = self.get_transition(current_state)

        if transition is None:  # pragma: no cover
            raise NoTransition(f"No transition from {current_state}")

        return transition.on_error


class FSMFieldDescriptor:
    def __init__(self, field: FSMFieldMixin) -> None:
        self.field = field

    def __get__(
        self,
        instance: _FSMModel | None,
        cls: type[_FSMModel] | None = None,
    ) -> _StateValue | FSMFieldDescriptor | None:
        if instance is None:
            return self
        return self.field.get_state(instance)

    def __set__(self, instance: _FSMModel, value: _StateValue) -> None:
        if self.field.protected and self.field.name in instance.__dict__:
            raise AttributeError(f"Direct {self.field.name} modification is not allowed")

        # Update state
        self.field.set_proxy(instance, value)
        self.field.set_state(instance, value)


class FSMFieldMixin(_Field):
    descriptor_class = FSMFieldDescriptor

    transitions: dict[  # cls -> (transitions name -> method)
        type[_FSMModel],
        dict[str, _TransitionMethod],
    ]
    state_proxy: dict[_StateValue, str]  # state -> ProxyClsRef

    @override
    def __init__(self, *args: typing.Any, **kwargs: typing.Any) -> None:
        self.protected = kwargs.pop("protected", False)
        self.transitions = {}
        self.state_proxy = {}

        state_choices = kwargs.pop("state_choices", None)
        choices = kwargs.get("choices")
        if state_choices is not None and choices is not None:
            raise ValueError("Use one of choices or state_choices value")

        if state_choices is not None:
            choices = []
            for state, title, proxy_cls_ref in state_choices:
                choices.append((state, title))
                self.state_proxy[state] = proxy_cls_ref
            kwargs["choices"] = choices

        super().__init__(*args, **kwargs)

    @override
    def deconstruct(self) -> tuple[str, str, typing.Sequence[typing.Any], dict[str, typing.Any]]:
        name, path, args, kwargs = super().deconstruct()
        if self.protected:
            kwargs["protected"] = self.protected
        return name, path, args, kwargs

    def get_state(self, instance: _FSMModel) -> _StateValue | None:
        # The state field may be deferred. We delegate the logic of figuring this out
        # and loading the deferred field on-demand to Django's built-in DeferredAttribute class.
        return DeferredAttribute(self).__get__(instance)  # type: ignore[no-any-return]

    def set_state(self, instance: _FSMModel, state: _StateValue) -> None:
        instance.__dict__[self.name] = state

    def set_proxy(self, instance: _FSMModel, state: _StateValue) -> None:
        """
        Change class
        """
        if state in self.state_proxy:
            state_proxy = self.state_proxy[state]

            try:
                app_label, model_name = state_proxy.split(".")
            except ValueError:
                # If we can't split, assume a model in current app
                app_label = instance._meta.app_label
                model_name = state_proxy

            model = django_apps.get_app_config(app_label).get_model(model_name)

            if model is None:
                raise ValueError(f"No model found {state_proxy}")

            instance.__class__ = model

    def change_state(
        self,
        instance: _FSMModel,
        method: _TransitionMethod,
        *args: typing.Any,
        **kwargs: typing.Any,
    ) -> typing.Any:
        meta: FSMMeta = method._django_fsm
        method_name: str = method.__name__
        current_state = self.get_state(instance)

        if not meta.has_transition(current_state):
            raise InvalidTransition(
                f"Can't switch from state '{current_state}' using method '{method_name}'",
                object=instance,
                method=method,
            )
        unmet = meta.get_first_unmet_condition(instance, current_state)
        if unmet is not None:
            raise TransitionConditionsUnmet(
                f"Transition conditions have not been met for method '{method_name}': "
                f"{getattr(unmet, '__name__', repr(unmet))}",
                object=instance,
                method=method,
                failed_condition=unmet,
            )

        next_state = meta.next_state(current_state)

        signal_kwargs = {
            "sender": instance.__class__,
            "instance": instance,
            "name": method_name,
            "field": meta.field,
            "source": current_state,
            "target": next_state,
            "method_args": args,
            "method_kwargs": kwargs,
        }

        pre_transition.send(**signal_kwargs)

        try:
            result = method(instance, *args, **kwargs)
            if next_state is not None:
                if isinstance(next_state, State):
                    next_state = next_state.get_state(instance, result, args=args, kwargs=kwargs)
                    signal_kwargs["target"] = next_state
                self.set_proxy(instance, next_state)
                self.set_state(instance, next_state)
        except Exception as exc:
            exception_state = meta.exception_state(current_state)
            if exception_state is not None:
                self.set_proxy(instance, exception_state)
                self.set_state(instance, exception_state)
                signal_kwargs["target"] = exception_state
                signal_kwargs["exception"] = exc
                post_transition.send(**signal_kwargs)
            raise
        else:
            post_transition.send(**signal_kwargs)

        return result

    def get_all_transitions(self, instance_cls: type[_FSMModel]) -> typing.Generator[Transition]:
        """
        Returns [(source, target, name, method)] for all field transitions
        """

        for transition in self.transitions[instance_cls].values():
            yield from transition._django_fsm.transitions.values()

    @override
    def contribute_to_class(
        self,
        cls: type[_FSMModel],
        name: str,
        private_only: bool = False,
        **kwargs: typing.Any,
    ) -> None:
        self.base_cls = cls

        super().contribute_to_class(cls, name, private_only=private_only, **kwargs)
        setattr(cls, self.name, self.descriptor_class(self))
        setattr(
            cls,
            f"get_all_{self.name}_transitions",
            partialmethod(get_all_FIELD_transitions, field=self),
        )
        setattr(
            cls,
            f"get_available_{self.name}_transitions",
            partialmethod(get_available_FIELD_transitions, field=self),
        )
        setattr(
            cls,
            f"get_available_user_{self.name}_transitions",
            partialmethod(get_available_user_FIELD_transitions, field=self),
        )

    def _collect_transitions(self, sender: type[_FSMModel]) -> None:

        if not issubclass(sender, self.base_cls):
            return

        def is_field_transition_method(attr: object) -> bool:
            return (
                (inspect.ismethod(attr) or inspect.isfunction(attr))
                and hasattr(attr, "_django_fsm")
                and (
                    attr._django_fsm.field in [self, self.name]
                    or (
                        isinstance(attr._django_fsm.field, Field)
                        and attr._django_fsm.field.name == self.name
                        and attr._django_fsm.field.creation_counter == self.creation_counter
                    )
                )
            )

        sender_transitions: dict[str, _TransitionMethod] = {}
        transitions = inspect.getmembers(sender, predicate=is_field_transition_method)
        for method_name, method in transitions:
            method._django_fsm.field = self
            sender_transitions[method_name] = method

        self.transitions[sender] = sender_transitions


@receiver(class_prepared)
def _collect_fsm_transitions(sender: type[_FSMModel], **kwargs: typing.Any) -> None:
    for field in sender._meta.fields:
        if isinstance(field, FSMFieldMixin):
            field._collect_transitions(sender=sender)


class FSMField(FSMFieldMixin, CharField):
    """
    State Machine support for Django model as CharField
    """

    @override
    def __init__(self, *args: typing.Any, **kwargs: typing.Any) -> None:
        kwargs.setdefault("max_length", 50)
        super().__init__(*args, **kwargs)


class FSMIntegerField(FSMFieldMixin, IntegerField):
    """
    Same as FSMField, but stores the state value in an IntegerField.
    """


# FSMFieldMixin.descriptor_class is a FSMFieldDescriptor, not the
# ForeignKeyDeferredAttribute that ForeignKey declares.
class FSMKeyField(FSMFieldMixin, ForeignKey):  # type: ignore[misc]
    """
    State Machine support for Django model
    """

    def get_state(self, instance: _FSMModel) -> _StateValue | None:
        return instance.__dict__[self.attname]  # type: ignore[no-any-return]

    def set_state(self, instance: _FSMModel, state: _StateValue) -> None:
        instance.__dict__[self.attname] = self.to_python(state)


class FSMModelMixin(_FSMModel):
    """
    Mixin that allows refresh_from_db for models with fsm protected fields
    """

    def _get_protected_fsm_fields(self) -> set[str]:
        def is_fsm_and_protected(f: object) -> bool:
            return isinstance(f, FSMFieldMixin) and f.protected

        protected_fields = filter(is_fsm_and_protected, self._meta.concrete_fields)
        return {f.attname for f in protected_fields}

    @override
    def refresh_from_db(self, *args: typing.Any, **kwargs: typing.Any) -> None:
        protected_fields = self._get_protected_fsm_fields()

        for f in protected_fields:
            setattr(self._meta.get_field(f), "protected", False)

        try:
            super().refresh_from_db(*args, **kwargs)
        finally:
            for f in protected_fields:
                setattr(self._meta.get_field(f), "protected", True)


class ConcurrentTransitionMixin(FSMModelMixin):
    """
    Protects a Model from undesirable effects caused by concurrently executed transitions,
    e.g. running the same transition multiple times at the same time, or running different
    transitions with the same SOURCE state at the same time.

    This behavior is achieved using an idea based on optimistic locking. No additional
    version field is required though; only the state field(s) is/are used for the tracking.
    This scheme is not that strict as true *optimistic locking* mechanism, it is however
    more lightweight - leveraging the specifics of FSM models.

    Instance of a model based on this Mixin will be prevented from saving into DB if any
    of its state fields (instances of FSMFieldMixin) has been changed since the object
    was fetched from the database. *ConcurrentTransition* exception will be raised in such
    cases.

    For guaranteed protection against such race conditions, make sure:
    * Your transitions do not have any side effects except for changes in the database,
    * You always run the save() method on the object within django.db.transaction.atomic()
    block.

    Following these recommendations, you can rely on ConcurrentTransitionMixin to cause
    a rollback of all the changes that have been executed in an inconsistent (out of sync)
    state, thus practically negating their effect.
    """

    @override
    def __init__(self, *args: typing.Any, **kwargs: typing.Any) -> None:
        super().__init__(*args, **kwargs)
        self._update_initial_state()

    @property
    def state_fields(self) -> typing.Iterable[FSMFieldMixin]:
        return filter(lambda field: isinstance(field, FSMFieldMixin), self._meta.fields)  # type: ignore[arg-type]

    @override
    def _do_update(
        self,
        base_qs: QuerySet[Self],
        using: str | None,
        pk_val: typing.Any,
        values: typing.Collection[tuple[_Field, type[models.Model] | None, typing.Any]],
        update_fields: typing.Iterable[str] | None,
        forced_update: bool,
        returning_fields: typing.Sequence[_Field] = (),
    ) -> typing.Any:  # bool on Django < 6.0, list of updated rows on Django >= 6.0
        # _do_update is called once for each model class in the inheritance hierarchy. We can only
        # filter the base_qs on state fields (can be more than one!) present in this specific model.

        # Select state fields to filter on
        filter_on = filter(lambda field: field.model == base_qs.model, self.state_fields)

        # state filter will be used to narrow down the standard filter checking only PK
        state_filter = {field.attname: self.__initial_states[field.attname] for field in filter_on}

        # Django 6.0+ added returning_fields parameter to _do_update
        if DJANGO_VERSION >= (6, 0):
            updated = super()._do_update(
                base_qs=base_qs.filter(**state_filter),
                using=using,
                pk_val=pk_val,
                values=values,
                update_fields=update_fields,
                forced_update=forced_update,
                returning_fields=returning_fields,
            )
        else:
            # django-stubs tracks Django 6.x, where returning_fields is required.
            updated = super()._do_update(  # type: ignore[call-arg]
                base_qs=base_qs.filter(**state_filter),
                using=using,
                pk_val=pk_val,
                values=values,
                update_fields=update_fields,
                forced_update=forced_update,
            )

        # It may happen that nothing was updated in the original _do_update method not because of
        # unmatching state, but because of missing PK. This codepath is possible when saving a new
        # model instance with *preset PK*.
        # In this case Django does not know it has to do INSERT operation,
        # so it tries UPDATE first and falls back to INSERT if UPDATE fails.
        # Thus, we need to make sure we only catch the case when the object *is* in the DB,
        # but with changed state; and mimic standard _do_update behavior otherwise.
        # Django will pick it up and execute _do_insert.
        if not updated and base_qs.filter(pk=pk_val).using(using).exists():
            raise ConcurrentTransition(
                "Cannot save object! The state has been changed since fetched from the database!"
            )

        return updated

    def _update_initial_state(self) -> None:
        self.__initial_states = {
            field.attname: field.value_from_object(self) for field in self.state_fields
        }

    @override
    def refresh_from_db(self, *args: typing.Any, **kwargs: typing.Any) -> None:
        super().refresh_from_db(*args, **kwargs)
        self._update_initial_state()

    @override
    def save(self, *args: typing.Any, **kwargs: typing.Any) -> None:
        super().save(*args, **kwargs)
        self._update_initial_state()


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


def transition(
    field: FSMFieldMixin | str,
    source: _StateValue | typing.Sequence[_StateValue] = ANY_STATE,
    target: _StateValue | State | None = None,
    on_error: _StateValue | None = None,
    conditions: typing.Sequence[_Condition[_M]] | None = None,
    permission: _Permission[_M] | None = None,
    custom: dict[str, typing.Any] | None = None,
) -> typing.Callable[[_TransitionF], _TransitionF]:
    """
    Method decorator to mark allowed transitions.

    Set target to None if current state needs to be validated and
    has not changed after the function call.
    """

    def inner_transition(func: _TransitionF) -> _TransitionF:
        fsm_meta = getattr(func, "_django_fsm", None)
        if fsm_meta:
            wrapper_installed = True
        else:
            wrapper_installed = False
            fsm_meta = FSMMeta(field=field, method=func)
            setattr(func, "_django_fsm", fsm_meta)

        method = typing.cast("_TransitionMethod", func)
        target_state = typing.cast("_StateValue", target)
        typed_conditions = typing.cast("typing.Sequence[_Condition[_FSMModel]] | None", conditions)
        typed_permission = typing.cast("_Permission[_FSMModel] | None", permission)
        if isinstance(source, list | tuple | set):
            for state in source:
                fsm_meta.add_transition(
                    method,
                    state,
                    target_state,
                    on_error,
                    typed_conditions,
                    typed_permission,
                    custom,
                )
        else:
            fsm_meta.add_transition(
                method,
                typing.cast("_StateValue", source),
                target_state,
                on_error,
                typed_conditions,
                typed_permission,
                custom,
            )

        @wraps(func)
        def _change_state(
            instance: _FSMModel, *args: typing.Any, **kwargs: typing.Any
        ) -> typing.Any:
            assert isinstance(fsm_meta.field, FSMFieldMixin)
            log_attrs: dict[str, typing.Any] = {}
            if "by" in kwargs:
                log_attrs["by"] = kwargs.pop("by")
            if "description" in kwargs:
                log_attrs["description"] = kwargs.pop("description")
            if log_attrs:
                with FSMLogDescriptor(instance, log_attrs):
                    return fsm_meta.field.change_state(instance, method, *args, **kwargs)
            return fsm_meta.field.change_state(instance, method, *args, **kwargs)

        if not wrapper_installed:
            return typing.cast("_TransitionF", _change_state)

        return func

    return inner_transition


def can_proceed(bound_method: typing.Any, check_conditions: bool = True) -> bool:  # noqa: FBT001, FBT002
    """
    Returns True if model in state allows to call bound_method

    Set ``check_conditions`` argument to ``False`` to skip checking
    conditions.
    """
    if not hasattr(bound_method, "_django_fsm"):
        raise TypeError(f"{bound_method.__func__.__name__} method is not transition")

    meta = bound_method._django_fsm
    self = bound_method.__self__
    current_state = meta.field.get_state(self)

    return meta.has_transition(current_state) and (
        not check_conditions or meta.conditions_met(self, current_state)
    )


def has_transition_perm(bound_method: typing.Any, user: UserWithPermissions) -> bool:
    """
    Returns True if model in state allows to call bound_method and user have rights on it
    """
    if not hasattr(bound_method, "_django_fsm"):
        raise TypeError(f"{bound_method.__func__.__name__} method is not transition")

    meta: FSMMeta = bound_method._django_fsm
    self = bound_method.__self__
    current_state = meta.field.get_state(self)

    return bool(
        meta.has_transition(current_state)
        and meta.conditions_met(self, current_state)
        and meta.has_transition_perm(self, current_state, user)
    )


class State:
    allowed_states: typing.Sequence[_StateValue]

    @abc.abstractmethod
    def get_state(
        self,
        model: _FSMModel,
        result: _StateValue,
        args: typing.Sequence[typing.Any] | None = None,
        kwargs: dict[str, typing.Any] | None = None,
    ) -> typing.Any:
        raise NotImplementedError


class RETURN_VALUE(State):  # noqa: N801
    def __init__(self, *allowed_states: _StateValue) -> None:
        self.allowed_states = allowed_states or []

    @override
    def get_state(
        self,
        model: _FSMModel,
        result: _StateValue,
        args: typing.Sequence[typing.Any] | None = None,
        kwargs: dict[str, typing.Any] | None = None,
    ) -> _StateValue:
        if self.allowed_states and result not in self.allowed_states:
            raise InvalidResultState(
                f"{result} is not in list of allowed states\n{self.allowed_states}"
            )
        return result


class GET_STATE(State):  # noqa: N801
    def __init__(
        self,
        func: typing.Callable[..., _StateValue],
        states: typing.Sequence[_StateValue] | None = None,
    ) -> None:
        self.func = func
        self.allowed_states = states or []

    @override
    def get_state(
        self,
        model: _FSMModel,
        result: _StateValue,
        args: typing.Sequence[typing.Any] | None = None,
        kwargs: dict[str, typing.Any] | None = None,
    ) -> _StateValue:
        if args is None:
            args = ()
        if kwargs is None:
            kwargs = {}
        result_state = self.func(model, *args, **kwargs)
        if self.allowed_states and result_state not in self.allowed_states:
            raise InvalidResultState(
                f"{result_state} is not in list of allowed states\n{self.allowed_states}"
            )
        return result_state
