"""Test script for qwen3.6-flash model via OpenAI-compatible API."""

import json
from openai import OpenAI

BASE_URL = "https://cwaln.com/v1"
API_KEY = "sk-K7Xmfnel10irvuZjfwbINmbwumV4aV7t0ReAx0mRLkk73mHr"
MODEL = "qwen3.7-plus"

client = OpenAI(base_url=BASE_URL, api_key=API_KEY)

# Step 1: List available models
print("Step 1: Listing available models...")
models = client.models.list()
print(f"Total models: {len(models.data)}")
# qwen_models = [m for m in models.data if "qwen" in m.id.lower() or "flash" in m.id.lower()]
qwen_models = [m for m in models.data]
print(f"Qwen/Flash models found ({len(qwen_models)}):")
for m in qwen_models:
    print(f"  - {m.id}")

# Step 2: Try the target model
print(f"\nStep 2: Testing model: {MODEL}")
print(f"Base URL: {BASE_URL}")
print("-" * 50)

response = client.chat.completions.create(
    model=MODEL,
    messages=[{"role": "user", "content": "Say hello in one sentence."}],
    temperature=0.7,
    max_tokens=128,
)

print(f"Response: {response.choices[0].message.content}")
print(f"Usage: {response.usage}")
