MODEL_PRICING = {
    "llama-3.1-8b-instant": {"prompt": 0.05 / 1000000, "completion": 0.05 / 1000000},
    "llama-3.3-70b-versatile": {"prompt": 0.60 / 1000000, "completion": 0.60 / 1000000},
    "gemini-1.5-pro": {"prompt": 1.25 / 1000000, "completion": 3.75 / 1000000},
}

def calculate_cost(model_name: str, prompt_tokens: int, completion_tokens: int) -> float:
    pricing = MODEL_PRICING.get(model_name, {"prompt": 0.0, "completion": 0.0})
    prompt_cost = prompt_tokens * pricing["prompt"]
    completion_cost = completion_tokens * pricing["completion"]
    return prompt_cost + completion_cost
