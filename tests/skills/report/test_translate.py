from skills.report import translate as translate_mod


def test_the_body_is_rendered_on_the_translate_purpose_chunk_by_chunk(monkeypatch):
    asked = []

    class LLM:
        def __init__(self, timeout):
            self.timeout = timeout

        def invoke(self, prompt):
            asked.append(prompt)
            return "  译文  "

    monkeypatch.setattr("core.llm.get_translate_llm", lambda timeout: LLM(timeout))
    text = "a" * 6000 + "\n" + "b" * 10
    assert translate_mod.translate_body(text) == "译文\n译文"
    assert len(asked) == 2 and "a" * 6000 in asked[0] and "b" * 10 in asked[1] and "a" * 6000 not in asked[1]
