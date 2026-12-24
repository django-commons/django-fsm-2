Changelog
=========

Unreleased
~~~~~~~~~~

- Admin: run the transition and the save in a single ``transaction.atomic()``, so ``post_transition`` side effects (e.g. ``django_fsm_log`` rows) roll back if the save fails
- Admin: **Backwards-incompatible** - ``FSMAdminMixin`` now applies a form-less transition in ``save_model`` (previously in ``response_change``, after a second ``save()``), so a transition button click saves once. ``response_change`` no longer applies the transition itself, and the transition path persists the object with ``obj.save()`` instead of calling ``super().save_model()``, so ``save_model`` overrides further along the class hierarchy are skipped when a transition button is used
- Admin: **Backwards-incompatible** - if a transition cannot be applied from the change form (denied, not allowed or concurrent change), the object's own field edits are not saved either (previously they had already been saved before the transition ran)
- Admin: **Backwards-incompatible** - only handle ``TransitionNotAllowed``/``ConcurrentTransition`` when applying a transition; other exceptions now propagate (HTTP 500) instead of being shown as an admin error message
- Fix ``FSMAdminMixin`` running a transition body twice when it raised ``TypeError`` (and
  dropping ``by`` on the retry): ``by=request.user`` is now passed only when the transition
  accepts ``by`` or ``**kwargs``. **Behavior change:** a decorator that wraps a transition
  without ``functools.wraps`` hides its real signature, so ``by`` is passed even if the wrapped
  method does not accept it and raises ``TypeError``; use ``functools.wraps``
- Fix ``FSMModelMixin.refresh_from_db`` leaving protected fields unprotected when the refresh
  raises, e.g. ``DoesNotExist`` after the row was deleted
- Fix FSM fields connecting a new ``class_prepared`` receiver every time they are added to a
  model class. Migrations re-render model classes from the migration state after each
  operation, so receivers piled up and every ``class_prepared`` called all of them, making
  ``migrate`` on an empty database slow down quadratically. Transitions are now collected by a
  single module-level receiver
- Fix ``graph_transitions`` not marking the initial state when the field has ``choices`` (the
  node label was compared to the default value) or a falsy default such as ``0``
- Document the transition lifecycle (the target state is applied after the method body returns)
  and that calling a transition method directly never checks permissions
- Fix ``FSMKeyField`` raising ``KeyError`` instead of loading the value when the state
  field is deferred (e.g. via ``.only()``/``.defer()``)


django-fsm-2 4.3.0 2026-10-28
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Update ``State.get_state`` signature to remove ``transition`` parameter (It wasn't used in ``RETURN_VALUE`` and ``GET_STATE`` and was buggy)
- Add Unfold support to admin
- Add Django 6.1 support
- Add ``TransitionConditionsUnmet`` with ``failed_condition`` for unmet conditions
- Add ``NoTransition`` and ``InvalidTransition`` subclasses for ``TransitionNotAllowed``
- Move admin transition buttons after save buttons so that a transition is not used as the default button when pressing the Enter key (#145)
- Fix ``FSMAdminMixin`` not enforcing a transition's ``permission`` when applied via
  ``_apply_fsm_transition`` directly, i.e. the submit-row button for transitions with no
  form configured (the common case). **Behavior change:** if you have a
  ``permission`` set on a transition, it is now actually enforced on these paths
- Fix stray "None"s in admin when a transition has no configured ``help_text`` (#148)
- Fix ``FSMAdminMixin`` not writing a Django admin ``LogEntry`` for applied transitions,
  so state changes made in the admin no longer disappear from the object's "History"
- Fix ``on_error`` being silently ignored when set to a falsy-but-valid state value
  (e.g. ``0``)
- Make ``graph_transitions``'s ``Command`` fully subclassable
  (``get_transition_edge_attrs``/``get_state_node_attrs`` styling hooks, plus
  ``node_name``/``node_label``/``all_fsm_fields_data``/``one_fsm_fields_data``/
  ``generate_dot`` as overridable methods) for colorizing and customizing the
  exported GraphViz diagram (#154)
- Add python 3.15 support


django-fsm-2 4.2.4 2026-03-16
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Fix GET_STATE and RETURN_VALUE without allowed_states defined
- Introduce ``ANY_STATE`` and ``ANY_OTHER_STATE`` constants


django-fsm-2 4.2.3 2026-03-15
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Make admin compatible with FSMIntegerField and FSMKeyField


django-fsm-2 4.2.2 2026-03-14
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Instantiate ``Transition.conditions`` with an empty ``Iterable`` instead of ``None``

django-fsm-2 4.2.1 2026-03-09
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Fix ``django_fsm.admin`` import failures when Django generic types are not
  runtime-subscriptable


django-fsm-2 4.2.0 2026-03-07
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Add typing
- Improve transition equality (#97)
- Drop support for python 3.8 & 3.9 (#86)
- Add Admin Integration (with custom form management) (#49)


django-fsm-2 4.1.0 2025-11-03
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Add support for Django 6.0
- Add support for Django 5.2
- Add support for python 3.14
- Add support for python 3.13


django-fsm-2 4.0.0 2024-09-02
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Add support for Django 5.1
- Remove support for Django 3.2
- Remove support for Django 4.0
- Remove support for Django 4.1
- Move the project to ``django-commons``


django-fsm-2 3.0.0 2024-03-26
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

First release of the forked version of django-fsm

- Drop support for Python < 3.8.
- Add support for python 3.11
- Add support for python 3.12
- Drop support for django < 3.2
- Add support for django 4.2
- Add support for django 5.0
- Enable Github actions for testing
- Remove South support...if exists

django-fsm 2.8.1 2022-08-15
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Improve fix for get_available_FIELD_transition

django-fsm 2.8.0 2021-11-05
~~~~~~~~~~~~~~~~~~~~~~~~~~

- Fix get_available_FIELD_transition on django>=3.2
- Fix refresh_from_db for ConcurrentTransitionMixin


django-fsm 2.7.1 2020-10-13
~~~~~~~~~~~~~~~~~~~~~~~~~~

- Fix warnings on Django 3.1+


django-fsm 2.7.0 2019-12-03
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Django 3.0 support
- Test on Python 3.8


django-fsm 2.6.1 2019-04-19
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Update pypi classifiers to latest django/python supported versions
- Several fixes for graph_transition command


django-fsm 2.6.0 2017-06-08
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Fix django 1.11 compatibility
- Fix TypeError in `graph_transitions` command when using django's lazy translations


django-fsm 2.5.0 2017-03-04
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- graph_transition command fix for django 1.10
- graph_transition command supports GET_STATE targets
- signal data extended with method args/kwargs and field
- sets allowed to be passed to the transition decorator


django-fsm 2.4.0 2016-05-14
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- graph_transition command now works with multiple  FSM's per model
- Add ability to set target state from transition return value or callable


django-fsm 2.3.0 2015-10-15
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Add source state shortcut '+' to specify transitions from all states except the target
- Add object-level permission checks
- Fix translated labels for graph of FSMIntegerField
- Fix multiple signals for several transition decorators


django-fsm 2.2.1 2015-04-27
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Improved exception message for unmet transition conditions.
- Don't send post transition signal in case of no state changes on
  exception
- Allow empty string as correct state value
- Improved graphviz fsm visualisation
- Clean django 1.8 warnings

django-fsm 2.2.0 2014-09-03
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Support for `class
  substitution <http://schinckel.net/2013/06/13/django-proxy-model-state-machine/>`__
  to proxy classes depending on the state
- Added ConcurrentTransitionMixin with optimistic locking support
- Default db\_index=True for FSMIntegerField removed
- Graph transition code migrated to new graphviz library with python 3
  support
- Ability to change state on transition exception

django-fsm 2.1.0 2014-05-15
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Support for attaching permission checks on model transitions

django-fsm 2.0.0 2014-03-15
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Backward incompatible release
- All public code import moved directly to django\_fsm package
- Correct support for several @transitions decorator with different
  source states and conditions on same method
- save parameter from transition decorator removed
- get\_available\_FIELD\_transitions return Transition data object
  instead of tuple
- Models got get\_available\_FIELD\_transitions, even if field
  specified as string reference
- New get\_all\_FIELD\_transitions method contributed to class

django-fsm 1.6.0 2014-03-15
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- FSMIntegerField and FSMKeyField support

django-fsm 1.5.1 2014-01-04
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Ad-hoc support for state fields from proxy and inherited models

django-fsm 1.5.0 2013-09-17
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Python 3 compatibility

django-fsm 1.4.0 2011-12-21
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Add graph\_transition command for drawing state transition picture

django-fsm 1.3.0 2011-07-28
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Add direct field modification protection

django-fsm 1.2.0 2011-03-23
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Add pre\_transition and post\_transition signals

django-fsm 1.1.0 2011-02-22
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Add support for transition conditions
- Allow multiple FSMField in one model
- Contribute get\_available\_FIELD\_transitions for model class

django-fsm 1.0.0 2010-10-12
~~~~~~~~~~~~~~~~~~~~~~~~~~~

- Initial public release
