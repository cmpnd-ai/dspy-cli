"""discord-mod: classify a DSPy Discord message as allowed, a job post to move, or spam.

The deployable file for Cmpnd. `cmpnd deploy program.py discord-mod` uploads it,
and the poller on the Amp Box calls the deployed version for every new message.
"""

import os
from pathlib import Path
from typing import Literal

import dspy


class JobPostingSignature(dspy.Signature):
    """Classify a Discord message for a DSPy (LLM framework) server.

    DELETE any message mentioning blockchain, crypto, NFTs, or Web3 - these are always spam.
    MOVE job postings/seeking to #jobs channel unless already there. Also include long introductions that seem to be more about posting qualifications than just saying hi.
    ALLOW general discussion about DSPy, help questions, or casual mentions of work."""

    message: str = dspy.InputField(desc="The Discord message content")
    author: str = dspy.InputField(desc="The message author's username")
    channel_name: str = dspy.InputField(desc="The channel where the message was posted")

    intent: Literal["post_job", "seek_job", "other"] = dspy.OutputField(
        desc="The user's intent: 'post_job' if offering a job, 'seek_job' if looking for work, 'other' for general discussion"
    )
    action: Literal["allow", "move", "flag", "delete"] = dspy.OutputField(
        desc="Action to take: 'allow' if appropriate for channel, 'move' if should be in jobs channel, 'flag' for manual review, 'delete' if spam/violation"
    )
    reason: str = dspy.OutputField(desc="Brief explanation of the classification and recommended action")


# Cmpnd supplies the provider key on the platform; locally it comes from the
# environment. Never write a key here.
lm = dspy.LM(
    "openai/gpt-6-luna",
    api_base=os.environ.get("AZURE_API_BASE"),
    api_key=os.environ.get("AZURE_API_KEY"),
    model_type="chat",
)
dspy.configure(lm=lm)

program = dspy.ChainOfThought(JobPostingSignature)

_state = Path(__file__).parent / "optimized.json"
if _state.exists():
    program.load(_state)
    program.set_lm(lm)
