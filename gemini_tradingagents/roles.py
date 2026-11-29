"""Which model does which job. Override any role with an env var, e.g. GD_MODEL_JUDGE=xai/grok-4.7.

Fork note: defaults point at the local 9router (OpenAI-compatible). Per-token cost is $0.00 in the
report because usage rides subscriptions, not metered API billing.
"""
import os

# Prices, USD per 1M tokens (input, output). Unknown models show $0.00: router runs on subscriptions.
PRICES = {
    "gemini-4-hydrogen": (1.50, 7.50),
    "gemini-4-argon": (2.00, 10.00),
    "gemini-4-neon": (3.00, 15.00),
    "gemini-4-carbon": (2.00, 10.00),
}

ROLES = {
    # Data + backtests: needs an agentic model that executes the plan, not one that re-verifies forever
    "collector": "xai/grok-4.5",
    # Flagship reasoning model. Three analysts run in parallel
    "analyst": "xai/grok-4.7",
    # Debate + trade plan
    "strategist": "xai/grok-4.5",
    # Risk manager with a veto, final auditor
    "judge": "glm/glm-5.3",
}


def model_for(role):
    return os.environ.get(f"GD_MODEL_{role.upper()}", ROLES[role])
