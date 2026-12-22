"""Conservative local text estimate when the provider count is unavailable.

OpenAI's tokenizer groups GPT-6.x with GPT-5.x/o1/o3 (o200k family).
Local tokenization cannot see server-added message framing; retain the
existing 4,000-token overhead and compare to subsequent reported usage.
No approximation is used for requests with dynamically fetched tool context.
"""
import json

OVERHEAD = 4000  # existing message/formatting safety allowance


def local_input_bound(body):
    try:
        import tiktoken
        enc=tiktoken.get_encoding("o200k_base")
        # Same message strings as generation. Also count the JSON request
        # including escaping and other fields, choose the more conservative.
        text=body["input"]
        if isinstance(text,list):
            text="\n".join(c["text"] for item in text for c in item["content"] if c["type"]=="input_text")
        if not isinstance(text,str) or not isinstance(body.get("instructions"),str):return None
        tokens=len(enc.encode_ordinary(text))+len(enc.encode_ordinary(body["instructions"]))
        envelope=len(enc.encode_ordinary(json.dumps(body,ensure_ascii=False)))
        return max(tokens,envelope)+OVERHEAD
    except (ImportError,ValueError,TypeError,KeyError,OSError):
        return None
