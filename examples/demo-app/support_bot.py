"""A tiny 'support bot' that summarises a customer ticket with an LLM.

It uses the official OpenAI SDK, which sends requests to OpenAI
unless OPENAI_BASE_URL says otherwise. That one variable is the whole switch.

    uv run --no-project --with openai support_bot.py
"""
import os

from openai import OpenAI

TICKET = """Customer: Maria Ivanova, account 4471, Sofia.
Our invoice for November was charged twice to the company card.
Please refund one payment and confirm by email."""

client = OpenAI()  # reads OPENAI_API_KEY and OPENAI_BASE_URL from the environment
model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")

print(f"-> sending the ticket to {client.base_url} (model {model})\n")
reply = client.chat.completions.create(
    model=model,
    max_tokens=80,
    messages=[
        {"role": "system", "content": "Summarise the support ticket in one short sentence."},
        {"role": "user", "content": TICKET},
    ],
)
print(reply.choices[0].message.content)
