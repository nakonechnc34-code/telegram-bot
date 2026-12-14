import unittest
from dataclasses import replace
from policy import Assignment, Subject, StaffTarget, permitted, allowed_restaurants

actor = Subject(1, " Специалист  по стандартам ", True)
target = StaffTarget(2, "Повар", "demo-a", True)
grants = Assignment(frozenset({"demo-a", "demo-c", "office"}), frozenset({"list", "read", "edit_dates"}))
active = frozenset({"demo-a", "demo-b", "office"})

def check(action="read", user=actor, rules=grants, item=target):
    return permitted(user, rules, active, action, item, feature_enabled=True)

class PolicyTests(unittest.TestCase):
    def test_feature_default_off_and_no_implicit_access(self):
        self.assertFalse(permitted(actor, grants, active, "read", target))
        self.assertFalse(check(rules=None))
        self.assertFalse(check(rules=replace(grants,restaurant_keys=frozenset())))
    def test_scope_and_nonexistent_or_inactive_site(self):
        self.assertEqual(allowed_restaurants(actor,grants,active,"list",feature_enabled=True), frozenset({"demo-a"}))
        for key in ("demo-b", "demo-c", "office", ""):
            self.assertFalse(check(item=replace(target,restaurant_key=key)))
    def test_actor_role_no_admin_or_other_roles(self):
        for wrong in ("Тайный гость", "Аудитор", "HR", "Руководитель проекта", "Территориальный управляющий", "Повар"):
            self.assertFalse(check(user=replace(actor, position=wrong)))
        self.assertFalse(check(user=replace(actor,administrator=True)))
        self.assertFalse(check(user=replace(actor,active=False)))
    def test_permissions_are_independent(self):
        self.assertTrue(check("list", item=None))
        self.assertTrue(check("read"))
        self.assertTrue(check("edit_dates"))
        self.assertFalse(check("upload"))
        self.assertFalse(check("delete"))
        self.assertFalse(check("download"))
        self.assertTrue(check("upload", rules=replace(grants,actions=grants.actions|{"upload"})))
    def test_target_recheck_on_every_action(self):
        for action in ("read","edit_dates","upload"):
            for bad in (replace(target,active=False),replace(target,administrator=True),
                        replace(target,position=" Тайный Гость "),replace(target,user_id=actor.user_id)):
                self.assertFalse(check(action,rules=replace(grants,actions=grants.actions|{"upload"}),item=bad))
    def test_scope_and_grants_revoked_between_requests(self):
        self.assertTrue(check("edit_dates"))
        self.assertFalse(check("edit_dates",rules=replace(grants, actions=frozenset({"list","read"}))))
        self.assertFalse(check("edit_dates",item=replace(target,restaurant_key="demo-b")))
        self.assertFalse(check("edit_dates",rules=replace(grants, actions=frozenset({"list","edit_dates"}))))
