"""Tests for the dashboard's team graph (mvp/console/topology.py and GET /api/graph).

The walk and the static copy are standard library and run everywhere. The check that the
live team equals STATIC_GRAPH needs google.adk and the endpoint test needs fastapi; both
skip cleanly without them, as in CI. Run inside the container::

    python -m unittest discover -s mvp/tests -q
"""

import importlib.util
import sys
import unittest
from pathlib import Path

MVP = Path(__file__).resolve().parents[1]
if str(MVP) not in sys.path:
    sys.path.insert(0, str(MVP))

from console import topology  # noqa: E402  after the path is set


def _have(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except ModuleNotFoundError:  # its parent package is missing
        return False


HAVE_ADK = _have("google.adk")
HAVE_FASTAPI = all(_have(m) for m in ("fastapi", "httpx"))


# Fakes named like ADK's classes: the walk tells groups apart by class name.
class Agent:
    def __init__(self, name, model=None, tools=(), sub_agents=()):
        self.name, self.model, self.tools, self.sub_agents = name, model, list(tools), list(sub_agents)


class LoopAgent(Agent):
    def __init__(self, name, max_iterations, sub_agents):
        super().__init__(name, sub_agents=sub_agents)
        self.max_iterations = max_iterations


class SequentialAgent(Agent):
    pass


class Gemini:
    def __init__(self, model):
        self.model = model


class FunctionTool:
    def __init__(self, func):
        self.name = func.__name__


def read_file(): ...
def submit_story(): ...
def commit_and_open_pr(): ...


def fake_team():
    analyst = Agent("code_analysis", Gemini("lite"), [read_file, submit_story])
    reviewer = Agent("code_review", "flash", [read_file, FunctionTool(commit_and_open_pr)])
    return SequentialAgent("dev_team", sub_agents=[
        Agent("orchestrator", Gemini("lite")),
        LoopAgent("define_story", 2, [analyst]),
        LoopAgent("build_and_verify", 3, [reviewer])])


class Walk(unittest.TestCase):

    def test_groups_agents_and_tools_with_parents_order_and_gates(self):
        nodes = {n["id"]: n for n in topology.walk(fake_team())}
        self.assertEqual(nodes["dev_team"], {"id": "dev_team", "kind": "sequential", "label": "Dev team",
                                             "parent": None})
        self.assertEqual(nodes["define_story"]["kind"], "loop")
        self.assertEqual(nodes["define_story"]["max_iterations"], 2)
        self.assertEqual(nodes["define_story"]["label"], "Story loop")
        self.assertEqual(nodes["build_and_verify"]["order"], 2)
        self.assertEqual(nodes["code_analysis"]["model"], "lite")
        self.assertEqual(nodes["code_review"]["model"], "flash")
        self.assertEqual(nodes["code_analysis"]["parent"], "define_story")
        self.assertEqual(nodes["code_analysis/read_file"],
                         {"id": "code_analysis/read_file", "kind": "tool", "label": "read_file",
                          "parent": "code_analysis", "order": 0})
        self.assertEqual(nodes["code_analysis/submit_story"]["gate"], "story")
        self.assertEqual(nodes["code_review/commit_and_open_pr"]["gate"], "pr")

    def test_labels_for_unknown_names(self):
        self.assertEqual(topology.label("code_analysis"), "Code analysis")
        self.assertEqual(topology.label("security_scan"), "Security scan")

    def test_graph_is_live_from_a_root_and_static_when_the_import_fails(self):
        live = topology.graph(fake_team)
        self.assertEqual((live["source"], live["root"]), ("live", "dev_team"))

        def broken():
            raise ModuleNotFoundError("No module named 'google.adk'")
        self.assertIs(topology.graph(broken), topology.STATIC_GRAPH)


class Static(unittest.TestCase):

    def test_the_static_copy_is_a_well_formed_tree(self):
        g = topology.STATIC_GRAPH
        self.assertEqual((g["source"], g["root"]), ("static", "dev_team"))
        ids = [n["id"] for n in g["nodes"]]
        self.assertEqual(len(ids), len(set(ids)))
        for n in g["nodes"]:
            self.assertIn(n["kind"], ("sequential", "loop", "agent", "tool"))
            self.assertTrue(n["parent"] is None or n["parent"] in ids, n)
        agents = [n["id"] for n in g["nodes"] if n["kind"] == "agent"]
        self.assertEqual(agents, ["orchestrator", "code_analysis", "architecture", "coding", "testing",
                                  "code_review"])
        gates = {n["id"]: n["gate"] for n in g["nodes"] if "gate" in n}
        self.assertEqual(gates, {"code_analysis/submit_stories": "story",
                                 "architecture/submit_architecture": "architecture",
                                 "code_review/commit_and_open_pr": "pr"})
        nodes = {n["id"]: n for n in g["nodes"]}
        self.assertEqual({k: nodes["define_design"][k] for k in ("kind", "parent", "order", "max_iterations")},
                         {"kind": "loop", "parent": "dev_team", "order": 2, "max_iterations": 2})
        self.assertEqual((nodes["architecture"]["parent"], nodes["build_and_verify"]["order"]),
                         ("define_design", 3))


def _without_models(nodes):
    return [{k: v for k, v in n.items() if k != "model"} for n in nodes]


@unittest.skipUnless(HAVE_ADK, "google.adk is not installed (it ships in the image)")
class LiveTeam(unittest.TestCase):

    def test_the_live_walk_equals_the_static_copy(self):
        from dev_team import agent  # noqa: PLC0415  needs ADK
        nodes = topology.walk(agent.root_agent)
        self.assertEqual(_without_models(nodes), _without_models(topology.STATIC_GRAPH["nodes"]))
        # Models come from TEAM_MODEL and REVIEW_MODEL, so compare with what agent.py chose.
        models = {n["id"]: n["model"] for n in nodes if n["kind"] == "agent"}
        self.assertEqual(models, {**dict.fromkeys(
            ("orchestrator", "code_analysis", "architecture", "coding", "testing"), agent.TEAM_MODEL),
            "code_review": agent.REVIEW_MODEL})
        static = {n["id"]: n["model"] for n in topology.STATIC_GRAPH["nodes"] if n["kind"] == "agent"}
        self.assertEqual(set(static.values()), {topology.TEAM_MODEL, topology.REVIEW_MODEL})


@unittest.skipUnless(HAVE_FASTAPI, "fastapi and httpx are not installed (they ship with google-adk)")
class Endpoint(unittest.TestCase):

    def test_get_graph_serves_the_topology(self):
        from console import server  # noqa: PLC0415  needs fastapi
        from fastapi.testclient import TestClient  # noqa: PLC0415

        fake = {"source": "live", "root": "team", "nodes": [
            {"id": "team", "kind": "sequential", "label": "Team", "parent": None}]}
        # /api/graph never asks ADK, so any client will do.
        app = server.create_app(object(), audit_dir=str(MVP / "no-such-dir"))
        app.state.graph = lambda: fake
        client = TestClient(app)
        response = client.get("/api/graph")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), fake)


if __name__ == "__main__":
    unittest.main()
