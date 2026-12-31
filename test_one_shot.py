import unittest
from unittest.mock import AsyncMock, Mock
from one_shot import revoke


class TestRevoke(unittest.IsolatedAsyncioTestCase):
    async def test_revokes_active_session(self):
        c = Mock()
        c.is_connected.return_value = True
        c.is_user_authorized = AsyncMock(return_value=True)
        c.log_out = AsyncMock(return_value=True)
        self.assertTrue(await revoke(c))
        c.log_out.assert_awaited_once()

    async def test_failed_logout_reported(self):
        c = Mock()
        c.is_connected.return_value = True
        c.is_user_authorized = AsyncMock(return_value=True)
        c.log_out = AsyncMock(side_effect=RuntimeError())
        self.assertFalse(await revoke(c))

    async def test_unauthorized(self):
        c = Mock()
        c.is_connected.return_value = True
        c.is_user_authorized = AsyncMock(return_value=False)
        c.log_out = AsyncMock()
        self.assertTrue(await revoke(c))
        c.log_out.assert_not_awaited()
