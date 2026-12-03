"""Processador independente do Django. Uma verificação por vez."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import logging
import random
import signal
from urllib.parse import urlsplit
from uuid import uuid4

from guardian_api.probe import Probe
from guardian_api.repository import LinkRepository
from guardian_api.monitoring import Monitoring, enabled
from guardian_api.alerts import dispatch

logger = logging.getLogger(__name__)


async def process_one(repository, probe, clock=lambda: datetime.now(timezone.utc)):
    now = clock()
    until = now + timedelta(minutes=2)
    claim = await asyncio.to_thread(repository.claim, uuid4(), now, until)
    if claim is None:
        return False
    host = urlsplit(claim['url']).hostname.lower().rstrip('.')
    if not await asyncio.to_thread(repository.acquire_domain, host, claim['lease_id'], until):
        await asyncio.to_thread(repository.release_claim, claim)
        return False
    try:
        result = await probe.verify(claim['url'])
        checked = clock()
        next_check = checked + timedelta(hours=72, seconds=random.randint(0, 7200))
        await asyncio.to_thread(repository.complete, claim, result.status, checked, next_check)
    finally:
        await asyncio.to_thread(repository.release_domain, host, claim['lease_id'])
    return True


@asynccontextmanager
async def processing():
    stop = asyncio.Event()
    tasks = [asyncio.create_task(link_loop(stop))]
    if enabled():
        tasks.extend((asyncio.create_task(monitor_loop(stop)),
                      asyncio.create_task(alert_loop(stop))))
    try:
        yield
    finally:
        stop.set()
        _, pending = await asyncio.wait(tasks, timeout=20)
        for task in pending:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def run():
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, stop.set)
    async with processing():
        await stop.wait()


async def monitor_loop(stop):
    monitor = Monitoring()
    while not stop.is_set():
        try:
            await monitor.collect()
        except Exception as error:
            logger.error('Monitoramento indisponível (%s)', type(error).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=900)
        except TimeoutError:
            pass


async def alert_loop(stop):
    while not stop.is_set():
        try:
            await asyncio.to_thread(dispatch)
        except Exception as error:
            logger.error('Entrega de alertas indisponível (%s)', type(error).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=30)
        except TimeoutError:
            pass


async def link_loop(stop):
    repository, probe = LinkRepository(), Probe()
    while not stop.is_set():
        try:
            await process_one(repository, probe)
        except Exception as error:
            # URLs, senhas e mensagens do driver não entram nos logs.
            logger.error('Ciclo do Guardião indisponível (%s)', type(error).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=1)
        except TimeoutError:
            pass


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())
