"""AI DLC console: a FastAPI backend (server.py) and a React frontend (web/) to run the dev
team, answer its two human gates, read its stories and see what every run did and cost.

runs.py and feedback_view.py are standard library only, so CI tests them with nothing
installed; server.py and adk_client.py are the thin layers around them. See SPEC.md.
"""
