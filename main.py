import json

from dotenv import load_dotenv
load_dotenv()

from anthropic import Anthropic

from validators import validate_json, validate_python, validate_regex

VALIDATORS = {
    "json": validate_json,
    "python": validate_python,
    "regex": validate_regex,
}

client = Anthropic()

system_prompt = """
You are a patient math tutor.
Do not directly answer a student's questions.
Guide them to a solution step by step.
"""

def add_user_message(messages, text):
    user_message = {"role": "user", "content": text}
    messages.append(user_message)
    print(f"user: {text}")

def add_assistant_message(messages, text):
    assistant_message = {"role": "assistant", "content": text}
    messages.append(assistant_message)
    print(f"assistant: {text}")

def chat(messages, system=None, stop_sequences=[], model="claude-sonnet-4-5"):
    params = {
        "model": model,
        "max_tokens": 1000,
        "messages": messages,
    }
    if system:
        params["system"] = system
    if stop_sequences:
        params["stop_sequences"] = stop_sequences
    
    response = client.messages.create(**params)
    text = response.content[0].text
    print(f"response: {text}")
    return text

def generate_dataset():
    prompt = """
Generate an evaluation dataset for a prompt evaluation. The dataset will be used to evaluate prompts that generate Python, JSON, or Regex specifically for AWS-related tasks. Generate an array of JSON objects, each representing task that requires Python, JSON, or a Regex to complete.

Example output:
```json
[
\{
    "task": "Description of task",
    "format": "python" | "json" | "regex"
\},
...additional
]
```

* Focus on tasks that can be solved by writing a single Python function, a single JSON object, or a single regex
* Focus on tasks that do not require writing much code
* Respond only with Python, JSON, or a plain Regex
* Do not add any comments or commentary or explanation

Please generate 3 objects.
"""

    messages = []
    add_user_message(messages, prompt)
    add_assistant_message(messages, "```json")
    text = chat(messages, stop_sequences=["```"])
    return json.loads(text)

def run_sample_chat():
    # Start with an empty message list
    messages = []

    # Add the initial user question
    add_user_message(messages, "Define quantum computing in one sentence")

    # Get Claude's response
    answer = chat(messages)

    # Add Claude's response to the conversation history
    add_assistant_message(messages, answer)

    # Add a follow-up question
    add_user_message(messages, "What cloud providers support quantum computing?")

    # Get the follow-up response with full context
    final_answer = chat(messages)

def run_test_case_prompt(test_case):
    """Merges the prompt and test case input, then returns the result"""
    prompt = f"""
    Please solve the following task:

    {test_case["task"]}
    """
    
    messages = []
    add_user_message(messages, prompt)
    output = chat(messages, model="claude-haiku-4-5")
    return output

def run_test_case(test_case):
    output = run_test_case_prompt(test_case)

    # Grade the output
    model_grade = grade_by_model(test_case, output)
    code_grade = grade_by_code(test_case, output)

    score = (model_grade["score"] + code_grade) / 2
    reasoning = model_grade["reasoning"]
    return { "output": output, "test_case": test_case, "score": score, "reasoning": reasoning }


def run_eval(dataset):
    """Loads the dataset and calls run_test_case with each case"""
    results = []
    
    for test_case in dataset:
        result = run_test_case(test_case)
        results.append(result)
    
    return results

def grade_by_model(test_case, output):
    # Create evaluation prompt
    eval_prompt = f"""
    You are an expert code reviewer. Evaluate this AI-generated solution.

    <task>
    {test_case["task"]}
    </task>

    <solution>
    {output}
    </solution>

    Provide your evaluation as a structured JSON object with:
    - "strengths": An array of 1-3 key strengths
    - "weaknesses": An array of 1-3 key areas for improvement  
    - "reasoning": A concise explanation of your assessment
    - "score": A number between 1-10
    """
    
    messages = []
    add_user_message(messages, eval_prompt)
    add_assistant_message(messages, "```json")

    eval_text = chat(messages, stop_sequences=["```"])
    return json.loads(eval_text)

def grade_by_code(test_case, output):
    validator = VALIDATORS[test_case["format"]]
    return validator(output)

# dataset = generate_dataset()

# with open('dataset.json', 'w') as f:
#     json.dump(dataset, f, indent=2)

with open("dataset.json", "r") as f:
    dataset = json.load(f)

results = run_eval(dataset)
print(json.dumps(results, indent=2))