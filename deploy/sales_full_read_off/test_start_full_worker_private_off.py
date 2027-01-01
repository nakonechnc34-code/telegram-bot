import unittest
from stage_full_worker_off import runtime_args,UID,GID
from start_full_worker_private_off import exact_container,expected_mounts,NAME
class WorkerStart(unittest.TestCase):
    def test_exact_container_profile(self):
        image="sha256:"+"a"*64;args=runtime_args(image,"IMMUTABLE_POINTER_V1");p={"image_id":image,"worker_args":args}
        c={"Name":"/"+NAME,"Image":image,"Id":"fixture","Config":{"User":f"{UID}:{GID}","Entrypoint":["python"],"Cmd":["-I","-B","/worker-code/private_reader_runtime.py"]},"HostConfig":{"NetworkMode":"none","ReadonlyRootfs":True,"Privileged":False,"AutoRemove":True,"Memory":384*1024*1024,"NanoCpus":1000000000,"PidsLimit":32,"CapDrop":["ALL"],"SecurityOpt":["no-new-privileges=true"],"PortBindings":None},"Mounts":[dict(Type="bind",Source=s,Destination=d,RW=w) for s,d,w in expected_mounts(args)]}
        self.assertEqual(exact_container(c,p),"fixture")
        c["Mounts"].append(dict(Type="bind",Source="/etc",Destination="/unexpected",RW=False))
        with self.assertRaises(RuntimeError):exact_container(c,p)
        c["Mounts"].pop();c["HostConfig"]["NetworkMode"]="bridge"
        with self.assertRaises(RuntimeError):exact_container(c,p)
if __name__=="__main__":unittest.main()
