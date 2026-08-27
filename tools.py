import datetime
from anthropic import Anthropic
from anthropic.types import ToolParam, ToolResultBlockParam

from dotenv import load_dotenv
load_dotenv()

def get_current_datetime(date_format="%Y-%m-%d %H:%M:%S"):
    if not date_format:
        raise ValueError("date_format cannot be empty")
    return datetime.datetime.now().strftime(date_format)

get_current_datetime_schema = ToolParam({
    "name": "get_current_datetime",
    "description": "Get the current date and time, formatted according to a Python strftime format string.",
    "input_schema": {
        "type": "object",
        "properties": {
            "date_format": {
                "type": "string",
                "description": "A Python strftime format string (e.g. '%Y-%m-%d %H:%M:%S').",
                "default": "%Y-%m-%d %H:%M:%S"
            }
        },
        "required": []
    }
})

def add_duration_to_datetime(datetime_str, duration=0, unit="seconds", input_format="%Y-%m-%d %H:%M:%S"):
    start = datetime.datetime.strptime(datetime_str, input_format)
    delta = datetime.timedelta(**{unit: float(duration)})
    return (start + delta).strftime(input_format)

add_duration_to_datetime_schema = ToolParam({
    "name": "add_duration_to_datetime",
    "description": "Add a duration to a datetime and return the resulting datetime as a formatted string.",
    "input_schema": {
        "type": "object",
        "properties": {
            "datetime_str": {
                "type": "string",
                "description": "The starting datetime, parsed according to input_format.",
            },
            "duration": {
                "type": "number",
                "description": "The amount of time to add (may be negative to subtract).",
                "default": 0,
            },
            "unit": {
                "type": "string",
                "description": "The unit of the duration.",
                "enum": ["seconds", "minutes", "hours", "days", "weeks"],
                "default": "seconds",
            },
            "input_format": {
                "type": "string",
                "description": "A Python strptime/strftime format string for parsing datetime_str and formatting the result.",
                "default": "%Y-%m-%d %H:%M:%S",
            },
        },
        "required": ["datetime_str"],
    }
})

def set_reminder(content, timestamp=None):
    """No-op reminder: pretends to schedule a reminder and confirms it."""
    return f"Reminder set for {timestamp}: {content}"

set_reminder_schema = ToolParam({
    "name": "set_reminder",
    "description": "Set a reminder with the given content, optionally at a specific timestamp.",
    "input_schema": {
        "type": "object",
        "properties": {
            "content": {
                "type": "string",
                "description": "The text of the reminder.",
            },
            "timestamp": {
                "type": "string",
                "description": "When the reminder should fire (e.g. '2026-08-27 14:00:00').",
            },
        },
        "required": ["content"],
    }
})

MODEL = "claude-haiku-4-5"
TOOL_SCHEMAS = [
    get_current_datetime_schema,
    add_duration_to_datetime_schema,
    set_reminder_schema,
]
MAX_ITERATIONS = 10

TOOLS = {
    "get_current_datetime": get_current_datetime,
    "add_duration_to_datetime": add_duration_to_datetime,
    "set_reminder": set_reminder,
}

def run_tool(block):
    """Execute a single tool_use block, returning its tool_result param."""
    try:
        result = TOOLS[block.name](**block.input)
        return ToolResultBlockParam({
            "type": "tool_result",
            "tool_use_id": block.id,
            "content": str(result),
        })
    except Exception as e:
        return ToolResultBlockParam({
            "type": "tool_result",
            "tool_use_id": block.id,
            "content": f"Error: {e}",
            "is_error": True,
        })

client = Anthropic()

messages = [{
    "role": "user",
    "content": "Set a reminder for my doctors appointment. Its 12 hours from now.",
    # "content": "What is the exact time, formatted as HH:MM:SS?",
}]

# Agentic loop: keep exchanging messages until Claude stops requesting tools.
iterations = 0
while True:
    response = client.messages.create(
        model=MODEL,
        max_tokens=1000,
        messages=messages,
        tools=TOOL_SCHEMAS,
    )
    messages.append({
        "role": "assistant",
        "content": response.content,
    })

    # Show the conversation as it unfolds: print each block of this turn.
    for block in response.content:
        if block.type == "text":
            print(block.text)
        elif block.type == "tool_use":
            print(f"[tool_use] {block.name}({block.input})")

    if response.stop_reason != "tool_use":
        break

    iterations += 1
    if iterations >= MAX_ITERATIONS:
        raise RuntimeError(f"Tool loop did not finish within {MAX_ITERATIONS} iterations")

    tool_results: list[ToolResultBlockParam] = [
        run_tool(block)
        for block in response.content
        if block.type == "tool_use"
    ]
    messages.append({
        "role": "user",
        "content": tool_results,
    })