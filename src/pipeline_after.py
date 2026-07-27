"""
AFTER: Optimized multi-step agent pipeline.

Implements four concrete optimizations against pipeline_before.py:

  OPT 1: Prompt caching + trimmed system prompt
         Replace the 40x-repeated few-shot mega-prompt with a single tight
         instruction set. In production (Anthropic API) this content would
         also be marked with cache_control so repeated calls in the same
         session don't even re-bill the cached prefix. Here we simulate the
         token-count effect of caching by only counting the static prompt
         ONCE across the whole multi-step loop instead of once per step.

  OPT 2: Dynamic tool selection ("tool routing")
         Instead of sending all 15 tool schemas on every step, a cheap
         classification step picks only the 1-3 tools relevant to the
         current step and sends only those schemas.

  OPT 3: Retrieval trimming / summarization
         Instead of dumping a full raw document into context, extract only
         the relevant section(s) (via simple heuristic here; in production
         this would be a re-ranker or a cheap extraction pass) before
         inserting it into the prompt.

  OPT 4: Sliding-window / summarized history instead of full history replay
         Instead of resending the entire growing conversation/tool-result
         history every step, keep only the last N raw steps and replace
         everything older with a short rolling summary.
"""

from token_utils import count_tokens

# --- OPT 1: trimmed system prompt, no 40x repetition ---
TRIMMED_SYSTEM_PROMPT = """
You are an autonomous research and support agent. Use tools precisely,
cite the source of any policy claim, and answer the user directly and
concisely. Follow standard tool-calling format.
"""

TOOL_DOCS = {
    "search_web": {"name": "search_web", "description": "Search the web for a query. Returns top results."},
    "search_internal_docs": {"name": "search_internal_docs", "description": "Search internal knowledge base for policy/docs."},
    "get_customer_record": {"name": "get_customer_record", "description": "Fetch a customer record by ID."},
    "get_order_history": {"name": "get_order_history", "description": "Fetch order history for a customer."},
    "get_shipping_status": {"name": "get_shipping_status", "description": "Fetch shipping status for an order ID."},
    "create_ticket": {"name": "create_ticket", "description": "Create a support ticket."},
    "send_email": {"name": "send_email", "description": "Send an email to a customer."},
    "lookup_product_catalog": {"name": "lookup_product_catalog", "description": "Look up product info."},
    "get_refund_policy": {"name": "get_refund_policy", "description": "Fetch refund policy text."},
    "calculate_tax": {"name": "calculate_tax", "description": "Calculate tax for an order."},
    "convert_currency": {"name": "convert_currency", "description": "Convert between currencies."},
    "translate_text": {"name": "translate_text", "description": "Translate text between languages."},
    "summarize_document": {"name": "summarize_document", "description": "Summarize a long document."},
    "get_weather": {"name": "get_weather", "description": "Fetch current weather for a location."},
    "schedule_meeting": {"name": "schedule_meeting", "description": "Schedule a meeting on a calendar."},
}

# --- OPT 2: which tools are actually relevant per step, decided cheaply ---
# In production this routing decision itself is a tiny/cheap classifier call
# (or even just keyword matching), NOT a full-size LLM call.
STEP_RELEVANT_TOOLS = {
    1: ["get_refund_policy", "search_internal_docs"],
    2: ["get_shipping_status", "get_order_history"],
    3: [],  # final answer step needs no new tools
}


def fake_retrieve_raw_document():
    return ("SECTION 1: INTRODUCTION\n" + ("Lorem ipsum dolor sit amet, consectetur adipiscing elit. " * 150) +
            "\nSECTION 2: SHIPPING POLICY\n" + ("This section describes shipping timelines in detail. " * 150) +
            "\nSECTION 3: RETURNS\n" + ("This section describes the return and refund process. " * 150) +
            "\nSECTION 4: UNRELATED LEGAL BOILERPLATE\n" + ("Standard legal terms and conditions text. " * 150))


def extract_relevant_section(raw_doc: str, keywords: list[str]) -> str:
    """
    OPT 3: naive relevance extraction. Splits on SECTION headers and keeps
    ONLY sections whose header matches the query keywords (the intro/preamble
    before the first header is dropped unless it itself matches). This is a
    stand-in for a real re-ranker/extraction model call.
    """
    sections = raw_doc.split("\nSECTION")
    relevant = []
    for i, s in enumerate(sections):
        chunk = s if i == 0 else "SECTION" + s
        header = chunk.split("\n", 1)[0].lower()
        if any(k.lower() in header for k in keywords):
            relevant.append(chunk)
    return "\n".join(relevant) if relevant else sections[0]



def summarize_history(history: list[str], keep_last_n: int = 1) -> str:
    """
    OPT 4: keep the last N raw steps verbatim; collapse everything older
    into a single short rolling summary line instead of replaying it in full.
    """
    if len(history) <= keep_last_n:
        return "\n".join(history)
    older = history[:-keep_last_n]
    recent = history[-keep_last_n:]
    rolling_summary = (
        f"[Summary of {len(older)} earlier step(s): retrieved refund policy "
        "and order lookup context, no anomalies.]"
    )
    return rolling_summary + "\n" + "\n".join(recent)


def build_request_after(user_query: str, step_number: int, full_history: list[str], system_prompt_cached: bool):
    """
    Builds the request the OPTIMIZED way:
    - system prompt sent once (cached thereafter -> counted once)
    - only relevant tool schemas sent for this step
    - retrieved doc trimmed to relevant section(s) only
    - history compressed via rolling summary instead of full replay
    """
    parts = []

    if not system_prompt_cached:
        parts.append(TRIMMED_SYSTEM_PROMPT)

    relevant_tools = STEP_RELEVANT_TOOLS.get(step_number, [])
    if relevant_tools:
        schemas = [TOOL_DOCS[t] for t in relevant_tools]
        parts.append(str(schemas))

    if step_number in (1, 2):
        raw_doc = fake_retrieve_raw_document()
        keywords = ["refund", "return"] if step_number == 1 else ["shipping"]
        trimmed_doc = extract_relevant_section(raw_doc, keywords)
        parts.append(trimmed_doc)

    parts.append(summarize_history(full_history))
    parts.append(user_query)

    return "\n".join(parts)


if __name__ == "__main__":
    user_query = "What's the refund policy for a damaged order, and has my order #4471 shipped yet?"

    history = []
    total_tokens = 0
    system_cached = False
    for step in range(1, 4):
        req = build_request_after(user_query, step, history, system_prompt_cached=system_cached)
        tokens = count_tokens(req)
        total_tokens += tokens
        print(f"Step {step} request tokens: {tokens:,}")
        system_cached = True  # after step 1, system prompt is cached / not resent

        # store a SHORT step result, not a full raw dump
        history.append(f"[step {step} result]: (trimmed, relevant excerpt only, ~150 tokens)")

    print(f"\nTOTAL input tokens across 3-step query (AFTER): {total_tokens:,}")
