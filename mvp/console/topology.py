"""The team's structure for the dashboard's node graph: GET /api/graph.

Walked from dev_team.agent.root_agent at request time (the import is lazy and the first
success is cached), so the graph is the team that actually runs. When the import fails (no
ADK, a missing setting), STATIC_GRAPH is served instead; a test that runs where ADK is
installed asserts the live walk equals it, so the copy cannot drift.

Standard library only at import time. See console/DASHBOARD_SPEC.md for the shape.
"""

import importlib
import threading

ROOT = "dev_team"
# As in dev_team/audit.py; submit_story is the story gate of the team before submit_stories.
GATE_TOOLS = {"submit_stories": "story", "submit_story": "story", "submit_architecture": "architecture",
              "commit_and_open_pr": "pr"}
LABELS = {
    "dev_team": "Dev team",
    "orchestrator": "Orchestrator",
    "define_story": "Story loop",
    "code_analysis": "Code analysis",
    "define_design": "Design loop",
    "architecture": "Architecture",
    "build_and_verify": "Build loop",
    "coding": "Coding",
    "testing": "Testing",
    "code_review": "Code review",
}
TEAM_MODEL, REVIEW_MODEL = "gemini-3.5-flash-lite", "gemini-3.5-flash"  # agent.py's defaults


def label(name: str) -> str:
    """A human label for an agent or a group: "code_analysis" -> "Code analysis"."""
    return LABELS.get(name) or name.replace("_", " ").strip().capitalize() or name


def _tool_name(tool) -> str:
    """A tool's name as the model sees it: a BaseTool's name, else the function's name."""
    name = getattr(tool, "name", None)
    return name if isinstance(name, str) and name else getattr(tool, "__name__", type(tool).__name__)


def _kind(agent) -> str:
    names = {c.__name__ for c in type(agent).__mro__}
    if "LoopAgent" in names:
        return "loop"
    if "SequentialAgent" in names:
        return "sequential"
    if "ParallelAgent" in names:
        return "parallel"
    return "agent"


def _model_name(agent) -> str | None:
    model = getattr(agent, "model", None)
    if isinstance(model, str):
        return model or None
    name = getattr(model, "model", None)  # a Gemini object
    return name if isinstance(name, str) and name else None


def walk(root) -> list[dict]:
    """Every node under an ADK agent, depth first: groups, agents and their tools."""
    nodes: list[dict] = []

    def visit(agent, parent: str | None, order: int | None) -> None:
        kind = _kind(agent)
        node = {"id": agent.name, "kind": kind, "label": label(agent.name), "parent": parent}
        if order is not None:
            node["order"] = order
        if kind == "loop":
            node["max_iterations"] = getattr(agent, "max_iterations", None)
        if kind == "agent":
            node["model"] = _model_name(agent)
        nodes.append(node)
        if kind == "agent":
            for i, tool in enumerate(getattr(agent, "tools", None) or []):
                name = _tool_name(tool)
                child = {"id": f"{agent.name}/{name}", "kind": "tool", "label": name,
                         "parent": agent.name, "order": i}
                if name in GATE_TOOLS:
                    child["gate"] = GATE_TOOLS[name]
                nodes.append(child)
        for i, sub in enumerate(getattr(agent, "sub_agents", None) or []):
            visit(sub, agent.name, i)

    visit(root, None, None)
    return nodes


def _static() -> list[dict]:
    read = ["list_files", "search_code", "semantic_search", "read_file"]
    agents = [  # (id, parent, order, model, tools), in agent.py's order
        ("orchestrator", "dev_team", 0, TEAM_MODEL, ["create_branch", *read]),
        ("code_analysis", "define_story", 0, TEAM_MODEL, [*read, "run_tests", "submit_stories"]),
        ("architecture", "define_design", 0, TEAM_MODEL, [*read, "write_doc", "submit_architecture"]),
        ("coding", "build_and_verify", 0, TEAM_MODEL,
         [*read, "edit_file", "create_file", "edit_new_test", "run_tests", "show_changes"]),
        ("testing", "build_and_verify", 1, TEAM_MODEL,
         [*read, "create_file", "edit_new_test", "run_tests"]),
        ("code_review", "build_and_verify", 2, REVIEW_MODEL,
         [*read, "show_changes", "run_tests", "approve_changes", "request_changes",
          "commit_and_open_pr"]),
    ]
    groups = {"dev_team": {"id": "dev_team", "kind": "sequential", "label": label("dev_team"),
                           "parent": None},
              "define_story": {"id": "define_story", "kind": "loop", "label": label("define_story"),
                               "parent": "dev_team", "order": 1, "max_iterations": 3},
              "define_design": {"id": "define_design", "kind": "loop", "label": label("define_design"),
                                "parent": "dev_team", "order": 2, "max_iterations": 2},
              "build_and_verify": {"id": "build_and_verify", "kind": "loop",
                                   "label": label("build_and_verify"), "parent": "dev_team", "order": 3,
                                   "max_iterations": 5}}
    nodes = [groups["dev_team"]]
    for name, parent, order, model, tools in agents:
        if parent in groups and groups[parent] not in nodes:
            nodes.append(groups[parent])
        nodes.append({"id": name, "kind": "agent", "label": label(name), "parent": parent,
                      "order": order, "model": model})
        for i, tool in enumerate(tools):
            node = {"id": f"{name}/{tool}", "kind": "tool", "label": tool, "parent": name, "order": i}
            if tool in GATE_TOOLS:
                node["gate"] = GATE_TOOLS[tool]
            nodes.append(node)
    return nodes


# The team as agent.py builds it with its default models, depth first like walk().
STATIC_GRAPH: dict = {"source": "static", "root": ROOT, "nodes": _static()}

_lock = threading.Lock()
_live: dict = {}  # the first live walk that worked, under "graph"


def _import_root():
    return importlib.import_module("dev_team.agent").root_agent


def graph(import_root=None) -> dict:
    """The team graph: the live walk of root_agent (cached once it worked), else STATIC_GRAPH.

    Args:
        import_root: returns the root agent; tests pass a fake. Default: imports
            dev_team.agent, which needs ADK.
    """
    with _lock:
        if "graph" in _live and import_root is None:
            return _live["graph"]
        try:
            root = (import_root or _import_root)()
            out = {"source": "live", "root": root.name, "nodes": walk(root)}
        except Exception:  # noqa: BLE001  no ADK, a missing setting: the static copy serves
            return STATIC_GRAPH
        if import_root is None:
            _live["graph"] = out
        return out
