# ADK discovers `app` (then `root_agent`) by importing this package, so the import is the point.
from . import agent

__all__ = ["agent"]
