"""Serve the isolated HTTP lab against a loopback disposable database."""
import asyncio
from aiohttp import web
from tests.procurement_invoice_http_lab import fixture_lab,app_for
from routes import portal_session

async def run():
    portal_session.PORTAL_HOST="localhost:8770"
    portal_session.PORTAL_ORIGIN="http://localhost:8770"
    async with fixture_lab() as (pool,lab,_,__):
        await pool.execute("UPDATE procurement_invoice_policy SET enabled=true,media_ttl_seconds=3600,retention_approved_at=now()")
        runner=web.AppRunner(app_for(lab),access_log=None)
        await runner.setup()
        try:
            await web.TCPSite(runner,"127.0.0.1",8770).start()
            await asyncio.Event().wait()
        finally:await runner.cleanup()

if __name__=="__main__":asyncio.run(run())
