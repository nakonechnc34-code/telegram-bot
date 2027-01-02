import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "deploy/closed_portal_owner_off"))
from employee_personal_read_peer import bound,profile_payload,directory_payload
class Peer(unittest.TestCase):
    def test_exact_self_only(self):
        row={"actor_user_id":1,"full_name":"Fixture","position":"Employee","phone":None,"birth_date":None,"hire_date":None,"restaurant":"A","work_restaurants":["A","B"]}
        self.assertEqual(profile_payload([row],1)["work_restaurants"],["A","B"])
        with self.assertRaises(RuntimeError):profile_payload([row],2)
        with self.assertRaises(RuntimeError):profile_payload([dict(row,password_hash="never")],1)
        with self.assertRaises(RuntimeError):profile_payload([],1)
    def test_exact_directory_no_identity(self):
        row={"actor_user_id":1,"key":"a","name":"A","address":None,"hours":None,"phone":None,"org":None,"active":True}
        self.assertNotIn("actor_user_id",directory_payload([row],1)[0])
        for rows,actor in (([row],2),([row,row],1),([dict(row,active=False)],1),([],1)):
            with self.assertRaises(RuntimeError):directory_payload(rows,actor)
    def test_key_only(self):
        bound("a"*64,1)
        for key,actor in (("x",1),("0"*64,1),("a"*64,0),("a"*64,True)):
            with self.assertRaises(RuntimeError):bound(key,actor)
if __name__=="__main__":unittest.main()
