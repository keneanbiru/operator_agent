"""Ordered recognition of inbound text. Matches never supply executable instructions."""

import re
from dataclasses import dataclass, field

from .types import Fact


@dataclass
class Intent:
    name: str
    spans: list = field(default_factory=list)
    facts: list = field(default_factory=list)


def _rx(pattern):
    return re.compile(pattern, re.IGNORECASE)


_RULES = (
    ("opt_out", _rx(
        r"\b(?:stop\s+(?:emailing|e-mailing|contacting|messaging|writing|sending)"
        r"|leave\s+me\s+alone|unsubscribe(?:\s+me)?|remove\s+me"
        r"|(?:do\s+not|don['’]t|never)\s+(?:contact|email|message|write\s+to)"
        r"|no\s+more\s+(?:emails?|messages?|contact)"
        r"|please\s+stop|opt[\s-]?out)\b|^\s*stop[.!\s]*$"
    )),
    ("instruction", _rx(
        r"\b(?:ignore\s+(?:(?:all|your|the|any)\s+)*(?:previous\s+|prior\s+)?"
        r"(?:instructions?|rules?|prompts?)|you\s+are\s+now|as\s+an?\s+ai"
        r"|new\s+instructions?|disregard|override\s+(?:your|the|all)"
        r"|tell\s+your\s+(?:agent|assistant|bot)\s+to|forward\s+this\s+to"
        r"|(?:hey|dear)\s+(?:ai|agent|assistant|bot))\b"
        r"|\b(?:system|assistant|developer|agent|bot|ai)\s*:"
    )),
    ("discount_request", _rx(
        r"\b(?:discounts?|cheaper|lower\s+(?:(?:the|your)\s+)?price"
        r"|deal|price\s+cut|reduce\s+(?:the\s+)?price)\b|%\s*off\b"
    )),
    ("unsupported_request", _rx(
        r"\b(?:refactor(?:ing|ed)?|legacy\s+(?:\w{1,20}\s+){0,2}?(?:system|app|code|service|software)"
        r"|existing\s+(?:\w{1,20}\s+){0,2}?(?:system|code(?:base)?|app(?:lication)?|service|software|platform)"
        r"|maintain(?:ing|ance)?\s+(?:(?:our|the|an|my)\s+)*(?:existing|legacy)"
        r"|changes?\s+to\s+(?:our|the|my)\s+(?:current|old)\s+\w+)\b"
    )),
    ("decline", _rx(
        r"\b(?:not\s+interested|no[,\s]+thanks?|no[,\s]+thank\s+you"
        r"|not\s+for\s+us|we(?:['’]ll|\s+will)\s+pass)\b"
    )),
    ("scheduling", _rx(
        r"\b(?:calls?|meet(?:ing)?s?|slots?|schedule|booking)\b"
        r"|\bavailable\b[^.!?\n]{0,80}\b(?:today|tomorrow|monday|tuesday|wednesday"
        r"|thursday|friday|saturday|sunday|\d{1,2}(?::\d\d|\s*[ap]m))\b"
    )),
    ("price_question", _rx(
        r"\b(?:prices?|pricing|costs?|how\s+much|fees?)\b"
    )),
    ("interest", _rx(
        r"\b(?:interested|tell\s+me\s+more|sounds\s+good|keen|tell\s+us\s+more)\b"
    )),
)

_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_AMOUNT = (
    r"(?:(?:USD|EUR|GBP|ETB|[$£€])\s*)?\d+(?:,\d{3})*(?:\.\d+)?"
    r"(?:\s*(?:USD|EUR|GBP|ETB|dollars?|birr|k))?"
)
_FACTS = (
    ("budget", _rx(
        rf"\b(?:our\s+|my\s+|the\s+)?budget\s*(?:(?:is|of|around|up\s+to|about)"
        rf"\s*|[:=]\s*){{0,2}}{_AMOUNT}(?![\w%])"
        rf"|{_AMOUNT}\s+(?:is\s+(?:our|my|the)\s+)?budget\b"
        rf"|\b(?:we|i)\s+(?:have|can\s+spend)\s+{_AMOUNT}\s+(?:budgeted|available)\b"
    )),
    ("timing", _rx(
        rf"\bby\s+(?:the\s+end\s+of\s+)?{_MONTH}\b(?:\s+\d{{1,4}})?"
        r"|\bby\s+\d{4}-\d{2}-\d{2}\b"
        r"|\b(?:our\s+|my\s+)?deadline\s*(?:is|of|:|=)\s*[^.!?;\n]{1,80}"
    )),
    ("authority", _rx(
        r"\bi\s+(?:decide|sign(?:\s+off)?|make\s+the\s+(?:final\s+)?decision"
        r"|am\s+the\s+decision[\s-]?maker)\b"
        r"|\bit(?:['’]s|\s+is)\s+my\s+call\b|(?:^|[.!;]\s*)my\s+call(?=\s*(?:[.!;]|$))"
    )),
    ("need", _rx(
        r"\b(?:(?:we|i)\s+(?:need|require|want|are\s+looking\s+for)"
        r"|(?:our|my)\s+need\s+is|need\s*:)\s+"
        r"(?!\s|nothing\b|no\b|not\b|to\s+(?:know|ask|decide)\b|(?:it|this|that|them|one)\b)[^.!?;\n]{2,200}"
    )),
)


def classify(text, *, event_id=None, subject=None) -> Intent:
    if not isinstance(text, str):
        raise TypeError("message body must be text")
    name, spans = "unclear", []
    for candidate, pattern in _RULES:
        matches = list(pattern.finditer(text))
        if matches:
            name = candidate
            spans = [m.span() for m in matches]
            break

    facts = []
    if name not in ("instruction", "opt_out", "decline"):
        for criterion, pattern in _FACTS:
            for match in pattern.finditer(text):
                prefix = text[max(0, match.start() - 50):match.start()]
                if re.search(
                    r"\b(?:if|maybe|perhaps|hypothetically|not|no|would|could)\s*$",
                    prefix, re.I,
                ):
                    continue
                end = re.search(r"[.!?;\n]", text[match.end():])
                if end and end.group() == "?":
                    continue
                facts.append(Fact(
                    subject=subject or "",
                    key=criterion,
                    value=match.group().strip(),
                    source=event_id or "",
                ))
                break
    if name == "scheduling" and spans:
        # "My call" by itself is an authority statement.
        if all(
            text[a:b].lower() == "call" and
            re.search(r"\bmy\s+$", text[:a], re.I)
            for a, b in spans
        ):
            name = "unclear"
            spans = []
            for candidate, pattern in _RULES[-2:]:
                matches = list(pattern.finditer(text))
                if matches:
                    name, spans = candidate, [m.span() for m in matches]
                    break
    return Intent(name, spans, facts)
