from app.core.rbac import P, Role, has_permission, permissions_for


def test_owner_has_every_permission() -> None:
    assert set(permissions_for(Role.OWNER)) == {p.value for p in P}


def test_admin_cannot_delete_org() -> None:
    assert not has_permission(Role.ADMIN, P.ORG_DELETE)
    assert has_permission(Role.ADMIN, P.MEMBERS_MANAGE)


def test_observer_is_read_only() -> None:
    writes = [p for p in permissions_for(Role.OBSERVER) if not p.endswith(":read")]
    assert writes == []
    assert not has_permission(Role.OBSERVER, P.AI_INVOKE)


def test_engineer_cannot_approve_remediation_or_command() -> None:
    assert has_permission(Role.ENGINEER, P.ACTIONS_PROPOSE)
    assert not has_permission(Role.ENGINEER, P.ACTIONS_APPROVE)
    assert not has_permission(Role.ENGINEER, P.INCIDENTS_COMMAND)


def test_commander_can_approve_postmortems_but_sre_cannot() -> None:
    assert has_permission(Role.INCIDENT_COMMANDER, P.POSTMORTEMS_APPROVE)
    assert not has_permission(Role.SRE_ENGINEER, P.POSTMORTEMS_APPROVE)
    assert has_permission(Role.SRE_ENGINEER, P.EVALUATION_RUN)
