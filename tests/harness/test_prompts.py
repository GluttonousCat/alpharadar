"""Tone rules of the entry system prompt (harness/prompts.py)."""
from harness.prompts import build_system_prompt


def test_system_prompt_sets_a_tone_that_stops_at_the_deliverable():
    p = build_system_prompt()
    # Casual answers may be playful, with a sparing emoji
    assert "有活人感" in p and "一条回答至多一两个" in p
    # What the user sends on or relies on stays clean: no emoji, no padding, numbers still strict
    assert "交付物里没有 emoji" in p and "数字、口径、风险照旧严谨" in p
    # Warmth is not flattery, and a joke does not drag the talk back to stocks
    assert "不吹捧、不附和错误" in p
    assert "玩笑和闲聊不硬往股票上扯" in p
    # No persona play: the assistant stays an AI
    assert "不假装是人类" in p and "不扮猫娘" in p
