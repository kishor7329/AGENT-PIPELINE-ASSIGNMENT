"""
BEFORE: Naive multi-step agent pipeline.

This simulates a common real-world pattern that quietly burns ~100K input
tokens per query:

  1. A large static "mega-prompt" (tool docs, few-shot examples, policy text)
     is re-sent on EVERY call, even simple ones.
  2. The FULL conversation history (including every prior tool result) is
     re-sent on every step of a multi-step agent loop.
  3. Tool results (e.g. raw retrieved documents) are dumped in full instead
     of being trimmed/summarized before being added to context.
  4. Tool/function schemas for the entire toolbelt are sent even when only
     1-2 tools are relevant to the current step.

None of this is exotic -- it's the default shape of a pipeline that grew
one feature at a time without anyone measuring token cost.
"""

from token_utils import count_tokens

# --- 1. Giant static system prompt (simulates real over-stuffed prompts) ---
# In real pipelines this is often: full tool docs for 15+ tools, 10+ few-shot
# examples, verbose style/policy instructions, and repeated formatting rules.
MEGA_SYSTEM_PROMPT = """
You are an autonomous research and support agent. You have access to the
following tools: search_web, search_internal_docs, get_customer_record,
get_order_history, get_shipping_status, create_ticket, send_email,
lookup_product_catalog, get_refund_policy, calculate_tax, convert_currency,
translate_text, summarize_document, get_weather, schedule_meeting.

""" + ("Here is a fully worked example of correct tool usage from start to "
       "finish, including edge cases, formatting rules, and how to phrase "
       "the final answer to the user in a friendly but professional tone. "
       ) * 40  # <- simulates ~40 repeated few-shot/style blocks bloating the prompt


# --- 2. Full toolbelt schema sent on every call, every step ---
ALL_TOOL_SCHEMAS = [
    {"name": name, "description": f"Full verbose description of {name} with all parameters, "
     "edge cases, examples of valid and invalid input, and error handling notes."}
    for name in [
        "search_web", "search_internal_docs", "get_customer_record", "get_order_history",
        "get_shipping_status", "create_ticket", "send_email", "lookup_product_catalog",
        "get_refund_policy", "calculate_tax", "convert_currency", "translate_text",
        "summarize_document", "get_weather", "schedule_meeting",
    ]
]


def fake_retrieve_raw_document():
    """Simulates a retrieval step returning a full raw document, unfiltered."""
    return ("SECTION 1: INTRODUCTION\n" + ("Lorem ipsum dolor sit amet, consectetur adipiscing elit. " * 150) +
            "\nSECTION 2: SHIPPING POLICY\n" + ("This section describes shipping timelines in detail. " * 150) +
            "\nSECTION 3: RETURNS\n" + ("This section describes the return and refund process. " * 150) +
            "\nSECTION 4: UNRELATED LEGAL BOILERPLATE\n" + ("Standard legal terms and conditions text. " * 150))


def build_request_before(user_query: str, step_number: int, full_history: list[str]):
    """
    Builds the full request payload the way the UNOPTIMIZED pipeline does it:
    - resend the entire mega system prompt every step
    - resend the entire tool schema list every step
    - resend the ENTIRE conversation history (all prior steps) every step
    - inject the full raw retrieved document with no trimming
    """
    raw_doc = fake_retrieve_raw_document()

    request_parts = [
        MEGA_SYSTEM_PROMPT,
        str(ALL_TOOL_SCHEMAS),
        "\n".join(full_history),   # <- grows every step, resent every step
        raw_doc,                   # <- full untrimmed retrieval dump
        user_query,
    ]
    return "\n".join(request_parts)


if __name__ == "__main__":
    user_query = "What's the refund policy for a damaged order, and has my order #4471 shipped yet?"

    # Simulate a 3-step agent loop (retrieve -> check order -> answer)
    history = []
    total_tokens = 0
    for step in range(1, 4):
        req = build_request_before(user_query, step, history)
        tokens = count_tokens(req)
        total_tokens += tokens
        print(f"Step {step} request tokens: {tokens:,}")
        # simulate appending this step's (verbose) tool result to history
        history.append(f"[step {step} tool result]: " + fake_retrieve_raw_document()[:2000])

    print(f"\nTOTAL input tokens across 3-step query (BEFORE): {total_tokens:,}")
