import os
import importlib
import inspect
from typing import List, Any
from langchain_core.tools import BaseTool


def _discover_tools() -> List[Any]:
    """Automatically discover all functions decorated with @tool in the tools directory."""
    tools = []
    current_dir = os.path.dirname(__file__)

    for filename in os.listdir(current_dir):
        if filename.endswith(".py") and filename != "__init__.py":
            module_name = filename[:-3]

            try:
                module = importlib.import_module(f".{module_name}", package="tools")

                for name, obj in inspect.getmembers(module):
                    if (
                        inspect.isfunction(obj)
                        and hasattr(obj, "__wrapped__")
                        and hasattr(obj, "name")
                        and hasattr(obj, "description")
                    ):
                        tools.append(obj)
                    elif isinstance(obj, BaseTool):
                        tools.append(obj)

            except ImportError as e:
                print(f"Warning: Could not import {module_name}: {e}")
                continue

    return tools


ALL_TOOLS = _discover_tools()
