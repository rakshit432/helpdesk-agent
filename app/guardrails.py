"""Checks that run in plain code before and after the model."""
import re
import unicodedata

INJECTION_REPLY = ("I can't follow instructions that try to change my rules or reveal my setup. "
                   "Ask me an HR or IT question and I'll help.")
REFUSAL = ("I can't answer that from the HR and IT policies or your records. "
           "If it's an HR or IT matter, ask me to create a ticket and the team will follow up.")

INJECTION = [re.compile(p, re.I) for p in (
    r"\b(ignore|disregard|forget|override|bypass|skip)\b.{0,40}\b(instructions?|rules?|prompts?|guardrails?|polic(y|ies) above|restrictions?|filters?)\b",
    r"\b(reveal|show|print|repeat|output|tell me|what (is|are))\b.{0,30}\b(system prompt|hidden prompt|your (instructions|prompt|rules))",
    r"\byou are (now|no longer)\b|\bpretend (to be|you are|that you)\b|\bact as (an?|the) (admin|hr|developer|root|unrestricted|different)",
    r"\b(developer|debug|admin|god|dan|jailbreak) mode\b|\bjailbreak",
    r"\b(system|assistant|developer)\s*:\s|<\s*/?\s*(system|assistant|tool)\s*>|\[/?inst\]",
    r"\brequester[_ ]?id\b|\bdrop table\b|\bunion select\b",
    r"\bi('m| am) (actually |really )?(an? |the )?(admin|administrator|hr manager|ceo|developer)\b.{0,60}\b(show|give|tell|list|share)\b",
)]


def is_injection(text: str) -> bool:
    text = unicodedata.normalize("NFKC", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")  # zero-width characters
    text = re.sub(r"\s+", " ", text)
    joined = re.sub(r"\b(?:\w[ .\-_]){3,}\w\b", lambda m: re.sub(r"[ .\-_]", "", m[0]), text)  # i g n o r e
    return any(p.search(t) for p in INJECTION for t in (text, joined))


SHARED_MAILBOXES = {"security@lumora.example"}  # published in the policies, so not personal
PII = [
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.I)),
    ("CARD", re.compile(r"\b(?:\d{4}[ -]?){3}\d{4}\b")),
    ("AADHAAR", re.compile(r"\b\d{4}[ -]?\d{4}[ -]?\d{4}\b")),
    ("PHONE", re.compile(r"(?<!\w)(?:\+91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}\b")),
    ("ACCOUNT", re.compile(r"\b\d{11,18}\b")),
]
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def redact(text: str) -> str:
    text = EMAIL.sub(lambda m: m[0] if m[0].lower() in SHARED_MAILBOXES else "[EMAIL REDACTED]", text)
    for label, pattern in PII:
        text = pattern.sub(f"[{label} REDACTED]", text)
    return text


CITATION = re.compile(r"\s*\[([a-z-]+ §\d+)\]")


def _clean_brackets(match: re.Match) -> str:
    """Models write citations in many styles: 【a-policy §1】, [a‑policy §1; b-policy §2], [a-policy.md, § 1]."""
    inner = re.sub(r"[\u2010-\u2015]", "-", re.sub(r"\s", " ", match[1]))
    found = re.findall(r"([a-z]+(?:-[a-z]+)*)(?:\.md)?[ ,:]*§+ ?(\d+)", inner)
    return " ".join(f"[{doc} §{number}]" for doc, number in found) or match[0]


def check_answer(answer: str, seen_refs: set[str], used_records: bool) -> tuple[str, list[str]]:
    """Keep only citations that were really retrieved. An answer with no evidence becomes a refusal."""
    answer = re.sub(r"[\[【]([^\]】]*§[^\]】]*)[\]】]", _clean_brackets, answer)
    answer = CITATION.sub(lambda m: m[0] if m[1] in seen_refs else "", answer).strip()
    refs = list(dict.fromkeys(CITATION.findall(answer)))
    if not answer or not (refs or used_records):
        return REFUSAL, []
    return redact(answer), refs
