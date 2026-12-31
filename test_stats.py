import unittest
from types import SimpleNamespace as NS
from stats import (to_nanos, fmt_stars, collect_stars, collect_gifts, nft_value,
                   IncompleteHistory, NANO, render_gifts, render_stars)


class TestStats(unittest.IsolatedAsyncioTestCase):
    def test_precision(self):
        self.assertEqual(to_nanos(NS(amount=-2, nanos=-500000000)), -2500000000)
        self.assertEqual(fmt_stars(-2500000000), "-2.5")
        self.assertEqual(fmt_stars(1), "0.000000001")
        self.assertEqual(fmt_stars(100*NANO), "100")

    async def test_short_pages_and_pending(self):
        calls = []
        async def request(offset):
            calls.append(offset)
            if not offset:
                return NS(balance=NS(amount=0,nanos=0), history=[NS(amount=NS(amount=-6323,nanos=0))],next_offset="next")
            return NS(balance=NS(amount=0,nanos=0), history=[
                NS(amount=NS(amount=6323,nanos=0)),
                NS(amount=NS(amount=-900,nanos=0),failed=True)],next_offset=None)
        result = await collect_stars(request, delay=0)
        self.assertEqual(calls, ["", "next"])
        self.assertEqual((result.transactions,result.sent,result.received,result.excluded,result.balance),
                         (3,6323*NANO,6323*NANO,1,0))
        self.assertIn("Звезд получено: 6323",render_stars(result))

    async def test_offset_cycle(self):
        async def request(offset):
            return NS(balance=NS(amount=0,nanos=0),history=[],next_offset="same")
        with self.assertRaises(IncompleteHistory):
            await collect_stars(request,delay=0)

    async def test_gifts(self):
        async def request(offset):
            return NS(gifts=[
                NS(gift=NS(stars=50,limited=False),unsaved=True),
                NS(gift=NS(stars=100,limited=True),unsaved=False),
                NS(gift=NS(slug="Test-1",limited=True),unsaved=False)],next_offset=None)
        g, slugs = await collect_gifts(request,delay=0)
        self.assertEqual((g.total,g.regular,g.limited,g.unique,g.hidden,g.visible,g.total_stars),
                         (3,1,1,1,1,2,150))
        self.assertEqual(slugs,["Test-1"])
        self.assertIn("NFT подарков: 1",render_gifts("test",g,"593 RUB"))

    async def test_partial_nft_price(self):
        async def request(slug):
            if slug == "missing":
                raise RuntimeError()
            return NS(currency="RUB",value=59300)
        self.assertEqual(await nft_value(["a","missing"],request),"593 RUB (оценка 1/2 NFT)")

    async def test_history_failure(self):
        async def request(offset):
            if offset:
                raise RuntimeError()
            return NS(balance=NS(amount=0,nanos=0),history=[],next_offset="later")
        with self.assertRaises(RuntimeError):
            await collect_stars(request,delay=0)
