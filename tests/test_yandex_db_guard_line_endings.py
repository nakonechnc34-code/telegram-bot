"""Only exact reviewed guard definitions in LF or CRLF pass."""
import unittest
from utils import yandex_db


class GuardLineEndingTests(unittest.TestCase):
    def test_exact_lf_and_exact_uniform_crlf(self):
        lf=dict(yandex_db._EXPECTED_GUARDS)
        crlf={key:value.replace("\n","\r\n") for key,value in lf.items()}
        self.assertTrue(yandex_db._guard_definitions_match(lf))
        self.assertTrue(yandex_db._guard_definitions_match(crlf))

    def test_semantic_and_non_line_ending_changes_still_fail(self):
        for newline in ("\n","\r\n"):
            source={name:body.replace("\n",newline) for name,body in yandex_db._EXPECTED_GUARDS.items()}
            for before,after in (("IS TRUE","IS FALSE"),("FOR SHARE","FOR UPDATE"),("expected","1")):
                modified=dict(source)
                modified["owner_active"]=modified["owner_active"].replace(before,after,1)
                self.assertNotEqual(modified,source)
                self.assertFalse(yandex_db._guard_definitions_match(modified))
            modified=dict(source)
            modified["topic_conflict"]+=" "
            self.assertFalse(yandex_db._guard_definitions_match(modified))
            modified=dict(source)
            modified.pop("owner_active")
            self.assertFalse(yandex_db._guard_definitions_match(modified))
        mixed=dict(yandex_db._EXPECTED_GUARDS)
        mixed["owner_active"]=mixed["owner_active"].replace("\n","\r\n")
        self.assertFalse(yandex_db._guard_definitions_match(mixed))


if __name__=="__main__":
    unittest.main()
