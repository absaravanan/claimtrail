"""Pytest helpers shared across backend tests."""

import asyncio
import inspect


def pytest_pyfunc_call(pyfuncitem):
    test_func = pyfuncitem.obj
    if not asyncio.iscoroutinefunction(test_func):
        return None

    signature = inspect.signature(test_func)
    kwargs = {
        name: value
        for name, value in pyfuncitem.funcargs.items()
        if name in signature.parameters
    }
    loop = asyncio.new_event_loop()
    try:
        asyncio.set_event_loop(loop)
        loop.run_until_complete(test_func(**kwargs))
    finally:
        asyncio.set_event_loop(None)
        loop.close()
    return True
