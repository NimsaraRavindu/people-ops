# Copyright (c) 2026 WSO2 LLC. (https://www.wso2.com).
#
# WSO2 LLC. licenses this file to you under the Apache License,
# Version 2.0 (the "License"); you may not use this file except
# in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.


"""Routing of the Legal bucket's trigger phrases.

The agent orchestrator's pre-filter sends a question straight to a bucket when exactly one
bucket has a trigger phrase in it as a whole word (longer phrases win over phrases they
contain). These tests apply that same rule to this server's two buckets, so a trigger
phrase that pulls People Ops questions to Legal, or drops a Legal one, shows up here.
"""

import re
from typing import Optional

import pytest

from src.mcp.buckets import get_policy_bucket
from src.mcp.legal import get_legal_bucket
from src.mcp.rules import CITE_SOURCE_RULE


def _clean(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def _routed_bucket(message: str) -> Optional[str]:
    """The orchestrator's pre-filter (router.py, run_pre_filter): the one bucket whose
    longest whole-word trigger is in the message, or None when none or several match."""
    text = _clean(message)
    matched = []
    for kit in (get_policy_bucket(), get_legal_bucket()):
        for trigger in sorted(kit.trigger_phrases, key=len, reverse=True):
            t = _clean(trigger)
            if re.search(r"(?:\b|\A)" + re.escape(t) + r"(?:\b|\Z)", text):
                matched.append((kit.bucket, t))
                break
    kept = {b for b, t in matched if not any(t != other and t in other for _, other in matched)}
    return kept.pop() if len(kept) == 1 else None


@pytest.mark.parametrize(
    "question",
    [
        "Can I give a gift or pay for hospitality for a customer?",
        "Can I give a gift to a government official?",
        "Is a business gift to a supplier allowed?",
        "Can WSO2 sponsor an event run by a customer?",
        "How do I generate an NDA?",
        'Can I pay a small "speed fee" to get routine work done?',
    ],
)
def test_legal_questions_still_reach_legal(question):
    assert _routed_bucket(question) == "LEGAL_POLICIES"


@pytest.mark.parametrize(
    "question",
    [
        "Does WSO2 offer visa sponsorship?",
        "Can I expense a farewell gift?",
        "Can I claim a gift voucher for my team?",
    ],
)
def test_hr_questions_with_gift_or_sponsorship_are_not_sent_to_legal(question):
    assert _routed_bucket(question) != "LEGAL_POLICIES"


def test_no_single_word_gift_or_sponsorship_trigger():
    triggers = {_clean(t) for t in get_legal_bucket().trigger_phrases}
    assert not triggers & {"gift", "gifts", "sponsorship"}


# ── Scope: the Legal folder's documents decide what is covered, not a fixed topic list ──

def test_legal_scope_is_the_documents_not_a_fixed_list():
    prompt = get_legal_bucket().prompt_fragment
    assert "The documents in the Legal folder decide what is covered, not this list" in prompt
    # Today's documents include data protection, DORA and partner contracts (the Legal-Sales FAQs).
    for topic in ("data protection and privacy (GDPR", "the WSO2 DPA", "DORA", "partner resale and referral contracts"):
        assert topic in prompt


def test_definition_questions_are_searched_not_declined():
    prompt = get_legal_bucket().prompt_fragment
    assert "1a. A question about what a legal or regulatory term means" in prompt
    assert "is in scope, not general knowledge: search for it" in prompt
    # The no-result fallback is written once, in Rule 4; Rule 1a points to it.
    assert "answer from the excerpts (Rules 2–4 apply)" in prompt
    assert prompt.count("refer the user to") == 0


def test_descriptions_name_the_new_topics():
    kit = get_legal_bucket()
    assert "data protection (GDPR, DPA), DORA" in kit.description
    tool = next(t for t in kit.tools if t.name == "query_legal_policy")
    assert "DORA" in tool.description and "any other Legal document" in tool.description
    assert kit.version == "2026-12-09.1"


def test_description_fits_the_orchestrator_triage_limit():
    # run_triage in the orchestrator's router.py keeps only the first 200 characters.
    description = " ".join(get_legal_bucket().description.split())
    assert len(description) <= 200
    for topic in ("NDA", "GDPR", "DORA", "export control", "whistleblowing", "partner resale"):
        assert topic in description


@pytest.mark.parametrize(
    "question",
    [
        "What is GDPR?",
        "Is WSO2 GDPR compliant?",
        "Will you sign our DPA?",
        "Who are your subprocessors?",
        "Are you DORA compliant?",
        "What is DORA?",
        "Can you sign our DORA addendum?",
    ],
)
def test_data_protection_and_dora_questions_reach_legal_by_keyword(question):
    assert _routed_bucket(question) == "LEGAL_POLICIES"


# ── Citations link to the source document ──

@pytest.mark.parametrize("kit", [get_legal_bucket(), get_policy_bucket()], ids=["legal", "po"])
def test_citations_link_to_the_document_url_from_the_search(kit):
    prompt = kit.prompt_fragment
    assert "Per the [{document_name}]({url})" in prompt
    assert "Copy the url exactly as returned; never build, shorten or change one" in prompt
    assert kit.version == "2026-12-09.1"
    # One shared rule (src/mcp/rules.py), so the two buckets can't drift apart.
    assert CITE_SOURCE_RULE in prompt
