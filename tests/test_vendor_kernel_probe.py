import asyncio
import errno
import unittest
from unittest.mock import AsyncMock, Mock, patch

from scripts import vendor_kernel_probe as child
from utils import vendor_kernel_probe as runtime


class KernelProbeTests(unittest.TestCase):
    def test_explicit_gate_only(self):
        uid = "aaaa1111-2222-4333-8444-555555555555"
        self.assertIsNone(runtime.run_id({}))
        self.assertIsNone(runtime.run_id({runtime.ENABLE:"1",runtime.RUN_ID:"bad"}))
        self.assertIsNone(runtime.run_id({runtime.RUN_ID:uid}))
        self.assertEqual(runtime.run_id({runtime.ENABLE:"1",runtime.RUN_ID:uid}), uid)

    def test_error_classes(self):
        for err, expected in [(errno.EPERM,13),(errno.EACCES,13),(errno.EINVAL,12),
                              (errno.ENOSYS,12),(errno.EUSERS,14),(errno.ENOSPC,14),
                              (errno.EAGAIN,14),(errno.ENOMEM,14),(errno.EIO,16)]:
            self.assertEqual(child.failure(err),expected)

    def test_nonroot_zero_capabilities(self):
        status={"Uid":"10001 10001 10001 10001","Gid":"10001 10001 10001 10001",
                "CapEff":"0","CapPrm":"0","CapInh":"0","CapAmb":"0"}
        self.assertTrue(child.valid_identity(status,10001,10001,[]))
        self.assertFalse(child.valid_identity(status,0,10001,[]))
        self.assertFalse(child.valid_identity(status,10001,10001,[0]))
        for k in ("CapEff","CapPrm","CapInh","CapAmb"):
            self.assertFalse(child.valid_identity(dict(status,**{k:"1"}),10001,10001,[]))
        self.assertFalse(child.valid_identity(dict(status,Uid="10001 10001 0 10001"),10001,10001,[]))
        self.assertFalse(child.valid_identity({},10001,10001,[]))

    def test_child_wait_proof(self):
        self.assertEqual(child.wait_result(42,lambda *_:(42,0)),0)
        self.assertEqual(child.wait_result(42,lambda *_:(42,256)),15)
        self.assertEqual(child.wait_result(42,lambda *_:(42,9)),15)
        self.assertEqual(child.wait_result(42,lambda *_:(99,0)),15)
        self.assertEqual(child.wait_result(42,Mock(side_effect=OSError)),15)

    def test_exact_clone_requested_only_after_identity_guard(self):
        with patch.object(child.sys,"platform","linux"), patch.object(child.os,"uname",return_value=Mock(machine="x86_64")), patch.object(child,"status_fields",return_value={}), patch.object(child,"valid_identity",return_value=False), patch.object(child,"clone_userns") as clone:
            self.assertEqual(child.probe(),11)
            clone.assert_not_called()
        for result, expected in [((-1,errno.EPERM),13),((42,0),0)]:
            with patch.object(child.sys,"platform","linux"), patch.object(child.os,"uname",return_value=Mock(machine="x86_64")), patch.object(child,"status_fields",return_value={}), patch.object(child,"valid_identity",return_value=True), patch.object(child.os,"readlink",return_value="user:[1]"), patch.object(child,"clone_userns",return_value=result) as clone, patch.object(child,"wait_result",return_value=0):
                self.assertEqual(child.probe(),expected)
                clone.assert_called_once_with(56)

    def test_fixed_status(self):
        self.assertEqual(runtime.child_reason(0),"userns_clone_admitted_and_distinct")
        self.assertEqual(runtime.child_reason(13),"userns_clone_denied")
        self.assertEqual(runtime.child_reason(-9),"userns_clone_unverified")
        self.assertEqual(runtime.child_reason(999),"userns_clone_unverified")


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_disabled_never_spawns(self):
        with patch.object(runtime,"run_id",return_value=None), patch.object(runtime,"run_child",new_callable=AsyncMock) as spawn:
            await runtime.run()
            spawn.assert_not_awaited()

    async def test_marker_blocks_replay(self):
        with patch.object(runtime,"run_id",return_value="run"), patch.object(runtime.asyncio,"sleep",new_callable=AsyncMock), patch.object(runtime,"mark_once",return_value=False), patch.object(runtime,"run_child",new_callable=AsyncMock) as spawn:
            await runtime.run()
            spawn.assert_not_awaited()

    async def test_child_allowed_and_denied_no_env_leak(self):
        for rc,reason in [(0,"userns_clone_admitted_and_distinct"),(13,"userns_clone_denied")]:
            p=Mock(returncode=rc)
            p.wait=AsyncMock(return_value=rc)
            with patch.object(runtime.asyncio,"create_subprocess_exec",new_callable=AsyncMock,return_value=p) as spawn:
                self.assertEqual(await runtime.run_child(),reason)
                kwargs=spawn.await_args.kwargs
                self.assertEqual(kwargs["env"],{"LANG":"C.UTF-8"})
                self.assertEqual(kwargs["user"],10001)
                self.assertEqual(kwargs["group"],10001)
                self.assertEqual(kwargs["extra_groups"],[])
                self.assertTrue(kwargs["close_fds"])

    async def test_timeout_kills_only_group_and_reaps(self):
        p=Mock(returncode=None,pid=123)
        p.wait=AsyncMock()
        async def fake_wait_for(awaitable, timeout):
            await awaitable
            if p.wait.await_count == 1:
                raise asyncio.TimeoutError
            p.returncode=-9
            return -9
        with patch.object(runtime.asyncio,"create_subprocess_exec",new_callable=AsyncMock,return_value=p), patch.object(runtime.asyncio,"wait_for",side_effect=fake_wait_for), patch.object(runtime.os,"killpg") as kill:
            self.assertEqual(await runtime.run_child(),"userns_clone_timeout")
            kill.assert_called_once_with(123,runtime.signal.SIGKILL)
            self.assertEqual(p.wait.await_count,2)


if __name__ == "__main__":
    unittest.main()
