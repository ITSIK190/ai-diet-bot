import asyncio, os, json
from openai import AsyncOpenAI
from dotenv import load_dotenv
load_dotenv()

client = AsyncOpenAI(
    api_key=os.getenv("OPENROUTER_API_KEY"),
    base_url="https://openrouter.ai/api/v1",
    timeout=25
)

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "test_tool",
            "description": "A test tool",
            "parameters": {
                "type": "object",
                "properties": {"input": {"type": "string"}},
                "required": [],
            },
        },
    },
]

async def test():
    # Test 1: owl-alpha WITHOUT tools
    try:
        resp = await client.chat.completions.create(
            model="openrouter/owl-alpha",
            messages=[{"role": "user", "content": "Say hello in 5 words"}],
            max_tokens=50,
        )
        print(f"owl-alpha (no tools): {resp.choices[0].message.content}")
    except Exception as e:
        print(f"owl-alpha (no tools) FAIL: {type(e).__name__}: {str(e)[:200]}")

    # Test 2: owl-alpha WITH tools
    try:
        resp = await client.chat.completions.create(
            model="openrouter/owl-alpha",
            messages=[{"role": "user", "content": "Say hello in 5 words"}],
            max_tokens=50,
            tools=TOOLS,
            tool_choice="auto",
        )
        print(f"owl-alpha (with tools): {resp.choices[0].message.content}")
        if resp.choices[0].message.tool_calls:
            print(f"  -> made tool call!")
    except Exception as e:
        print(f"owl-alpha (with tools) FAIL: {type(e).__name__}: {str(e)[:200]}")

asyncio.run(test())
