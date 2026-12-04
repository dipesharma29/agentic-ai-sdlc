"""The same Fix Agent on a stronger model.

Same instruction, same tools, same guardrails; only the model differs. It sits next to
fix_agent in the ADK web dropdown so the two can be compared on the same task, and it
shows that the model is a setting, not a rebuild.
"""

import os

from fix_agent.agent import root_agent as _fix_agent

root_agent = _fix_agent.clone(update={
    "name": "fix_agent_flash",
    "model": os.getenv("FLASH_MODEL", "gemini-3.5-flash"),
    "description": "Fix Agent on a stronger model, for tasks that span several files or need careful reasoning.",
})
