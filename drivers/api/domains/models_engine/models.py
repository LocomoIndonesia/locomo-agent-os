from pydantic import BaseModel
from typing import Optional

class SemanticAskPayload(BaseModel):
    project_code: str
    prompt: str
    model: Optional[str] = None
    provider: Optional[str] = None
    system_prompt: Optional[str] = None
    temperature: Optional[float] = 0.7
    max_tokens: Optional[int] = 1500
    top_k: Optional[int] = 5
    save_interaction: Optional[bool] = False

class SemanticSearchPayload(BaseModel):
    query: str
    project_code: Optional[str] = "locomo-bridge"
