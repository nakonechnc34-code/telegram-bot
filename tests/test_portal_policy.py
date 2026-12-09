from utils.portal_policy import ACTIONS, GUEST, Role, Scope, resolve


def test_manager_department_capabilities_and_ceiling():
    assert resolve(Role.EMPLOYEE, "academy.learn") == Scope.SELF
    assert resolve(Role.EMPLOYEE, "orders.open") == Scope.NONE
    for action in ("orders.open","orders.submit"):
        assert resolve(Role.MANAGER, action) == Scope.OWN
        assert resolve(Role.MANAGER, action, {action:"network"}) == Scope.NONE
        assert resolve(Role.MANAGER, action, {action:"own_restaurant"}, {action:"none"}) == Scope.NONE
    for action in ("sales.open","time.open","schedule.open","control.open","admin.open"):
        assert resolve(Role.MANAGER, action) == Scope.NONE
        assert resolve(Role.MANAGER, action, {action:"own_restaurant"}) == Scope.NONE
        assert resolve(Role.TERRITORY, action) == Scope.TERRITORY
    assert resolve(Role.OTHER, "sales.read", {"sales.read":"territory"}) == Scope.TERRITORY
    assert resolve(Role.OTHER, "sales.read", {"sales.read":"territory"}, {"sales.read":None}) == Scope.TERRITORY


def test_fixed_boundaries_are_not_grantable_by_overrides():
    every = dict.fromkeys(ACTIONS, "network")
    for action in ACTIONS:
        expected = Scope.ASSIGNED if action in GUEST else Scope.NONE
        assert resolve(Role.GUEST, action, every, every) == expected
        if ACTIONS[action].owner_only:
            for role in Role:
                if role != Role.OWNER:
                    assert resolve(role, action, every, every) == Scope.NONE
    assert resolve(Role.OWNER, "admin.rights") == Scope.NETWORK
    assert resolve(Role.PROJECT, "time.payroll", every, every) == Scope.NONE
    assert resolve(Role.HR, "time.payroll") == Scope.NETWORK
    assert resolve(Role.OTHER, "made_up", {"made_up":"network"}) == Scope.NONE


def test_malformed_and_non_member_scopes_fail_closed():
    assert resolve("owner", "admin.rights") == Scope.NONE
    for bad in (True, {}, "assigned_tasks", "self"):
        assert resolve(Role.HR, "orders.open", {"orders.open":bad}) == Scope.NONE


def test_action_cannot_escape_a_closed_or_narrower_section():
    from utils.portal_policy import action_scope
    assert action_scope(Role.MANAGER,"orders.submit",None,{"orders.open":"none"})==Scope.NONE
    assert action_scope(Role.HR,"orders.consolidate",{"orders.open":"territory"})==Scope.TERRITORY
    assert action_scope(Role.GUEST,"control.guest.submit")==Scope.ASSIGNED
    assert action_scope(Role.GUEST,"control.audit")==Scope.NONE
