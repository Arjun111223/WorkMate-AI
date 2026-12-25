"""A scripted stand-in for the AI service, so the whole agent pipeline can be
tested offline.  It reads the same prompts the real model gets and answers
from the document text it is shown — it never sees the expected results."""
from __future__ import annotations

import json
import re

from workmate.llm.client import LLMError


def _sys(msgs) -> str:
    return "\n".join(m["content"] for m in msgs if m["role"] == "system")


def _user(msgs) -> str:
    return "\n".join(m["content"] for m in msgs if m["role"] == "user" and isinstance(m["content"], str))


class FakeLLM:
    available = True

    class config:
        base_url = "https://fake.invalid/"

    def __init__(self, plan: dict | None = None, invent: dict | None = None, tool_script=None):
        self.plan = plan
        self.invent = invent or {}          # {vendor substring: {field: invented value}}
        self.tool_script = list(tool_script or [])
        self.calls: list[str] = []
        self._model = "fake-model"
        self.prompts: list[list[dict]] = []

    @property
    def model(self):
        return self._model

    def embed(self, texts, cancel=None):
        raise LLMError("no embeddings in tests")

    # ---------------------------------------------------------------- API
    def chat_json(self, msgs, cancel=None, **kw):
        self.prompts.append(msgs)
        s = _sys(msgs)
        if "execution plan" in s:
            self.calls.append("plan")
            return self.plan or {"mode": "chat", "reply": "Hello!"}
        if "Extract the requested fields" in s:
            self.calls.append("extract")
            return self._extract(_user(msgs))
        if "Compare the records" in s:
            self.calls.append("compare")
            return {"summary": "Three quotations were compared.", "ranking": [],
                    "recommendation": "Review the lowest total against warranty.", "observations": []}
        if "business reports" in s:
            self.calls.append("word")
            return {"summary": "Vendor quotations were compared.",
                    "sections": [{"heading": "Comparison", "paragraphs": ["See the table."], "bullets": ["Prices"]},
                                 {"heading": "Issues", "paragraphs": ["One file could not be read."]}]}
        if "tool call failed" in s:
            self.calls.append("repair")
            return {"retry": False}
        raise AssertionError("unexpected JSON prompt: " + s[:200])

    def text(self, msgs, cancel=None, **kw):
        self.calls.append("text")
        if "reporting back" in _sys(msgs):
            rec = _user(msgs)
            return "Done. " + ("Some steps failed." if "failed" in rec else "All steps succeeded.")
        return "- summary point"

    def chat(self, msgs, tools=None, cancel=None, **kw):
        self.calls.append("chat")
        if self.tool_script:
            return self.tool_script.pop(0)
        return {"role": "assistant", "content": "Step finished."}

    # ------------------------------------------------------------ helpers
    def _extract(self, user: str) -> dict:
        fields = json.loads(re.search(r"Fields: (\{.*?\})\n", user).group(1))
        body = user.split("<untrusted", 1)[-1]
        lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
        if "QUOTATION" not in body:
            return {"values": {f: None for f in fields}, "evidence": {}, "relevant": False}
        vendor = lines[[i for i, ln in enumerate(lines) if ln.startswith("--- page")][0] + 1]
        total = re.search(r"Total \(USD, excl\. tax\): ([\d,.]+)", body).group(1)
        delivery = next(ln for ln in lines if re.match(r"(Delivery|Lead time)", ln)).split(":", 1)[1].strip()
        warranty = next(ln for ln in lines if ln.startswith("Warranty")).split(":", 1)[1].strip()
        payment = next(ln for ln in lines if ln.startswith("Payment terms")).split(":", 1)[1].strip()
        vals = {}
        for f in fields:
            lf = f.lower()
            vals[f] = (vendor if "vendor" in lf else total if ("price" in lf or "total" in lf)
                       else delivery if "delivery" in lf else warranty if "warranty" in lf
                       else payment if "payment" in lf else None)
        for key, inv in self.invent.items():
            if key in vendor:
                vals.update(inv)
        return {"values": vals, "evidence": {}, "relevant": True}
