"""Small compatibility facade for the LangGraph copilot workflow."""

from supplyops_api.schemas import CopilotAskResponse
from supplyops_api.workflow import GroqKeyMissingError, GroqRequestError, run_workflow


async def answer_question(question: str, organization_id: str) -> CopilotAskResponse:
    """Run the bounded, read-only workflow for one authenticated organization."""
    return await run_workflow(question, organization_id)
