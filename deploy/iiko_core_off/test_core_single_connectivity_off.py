import unittest
from unittest.mock import Mock
import core_single_connectivity_off as c
class Tests(unittest.TestCase):
 def test_success(self):
  record=Mock();send=Mock(side_effect=[(200,{'token':'fixture'},{}),(200,{'organizations':[{'id':f'00000000-0000-0000-0000-{i+1:012d}'} for i in range(18)]},{})])
  self.assertTrue(c.probe({'fixture':'value'},record,send));self.assertEqual(send.call_count,2);self.assertEqual(record.call_count,4)
  self.assertEqual(send.call_args_list[1].args[2],'fixture')
 def test_denial_once(self):
  r=Mock();s=Mock(return_value=(401,None,{'reason':'OTHER'}));self.assertFalse(c.probe({},r,s));self.assertEqual(s.call_count,1);self.assertEqual(r.call_count,2)
 def test_timeout_once(self):
  r=Mock();s=Mock(side_effect=TimeoutError());self.assertFalse(c.probe({},r,s));self.assertEqual(s.call_count,1)
 def test_duplicate_not_success(self):
  r=Mock();s=Mock(side_effect=[(200,{'token':'fixture'},{}),(200,{'organizations':[{'id':'00000000-0000-0000-0000-000000000001'}]*18},{})]);self.assertFalse(c.probe({},r,s));self.assertEqual(s.call_count,2)
if __name__=='__main__':unittest.main()
