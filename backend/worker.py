"""Optional worker for background agent jobs and evaluations.

Set BACKGROUND_SERVICES=worker on the API, then run python worker.py.
"""
import asyncio
import logging
import signal

async def main():
    from services.agent_jobs import agent_job_service
    from services.evals import eval_service
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await agent_job_service.start()
    await eval_service.start()
    try:
        await stop.wait()
    finally:
        await agent_job_service.stop()
        await eval_service.stop()

if __name__ == "__main__":
    import settings
    settings.configure_runtime_environment()
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
