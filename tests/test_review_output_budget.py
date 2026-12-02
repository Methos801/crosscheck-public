"""Output-budget regressions shared by the local provider interfaces."""
import pytest

from crosscheck import config, dispatch


@pytest.mark.parametrize("kind", ["lmstudio", "openai", "ollama"])
def test_local_review_accepts_shorter_complete_retry(monkeypatch, kind):
    budget = config.DEFAULTS["routing"]["max_output_tokens"]
    requests = []
    complete = '{"verdict":"clean","findings":[]}'
    clipped = '{"verdict":"issues","findings":[{"problem":"' + "x" * 100 + '"}'
    replies = iter([(clipped, "length"), (complete, "stop")])

    def respond(method, url, *, body, **kwargs):
        requests.append(body["options"]["num_predict"] if kind == "ollama" else body["max_tokens"])
        text, reason = next(replies)
        message = {"content": text}
        if kind == "ollama":
            return {"message": message, "done_reason": reason}
        return {"choices": [{"message": message, "finish_reason": reason}]}

    monkeypatch.setattr(dispatch.net, "request_json", respond)
    spec = {"kind": kind, "endpoint": "fixture", "model": "fixture",
            "base_url": "http://127.0.0.1:1234/v1", "context": 32768}
    route = dispatch.Route(spec, {}, 10, budget)
    assert route.chat([{"role": "user", "content": "Review the fixture"}]) == complete
    assert requests == [budget, min(2 * budget, 16384)]


@pytest.mark.parametrize(("budget", "expected"), [(6144, [6144, 12288]), (24576, [24576])])
def test_exhausted_output_budget_stays_incomplete(monkeypatch, budget, expected):
    calls = []
    route = dispatch.Route({"endpoint": "fixture", "model": "fixture"}, {}, 10, budget)

    def limited(messages, max_tokens):
        calls.append(max_tokens)
        return '{"verdict":"clean","findings":[]}', "length"

    monkeypatch.setattr(route, "_chat", limited)
    with pytest.raises(ValueError, match="output limit"):
        route.chat([])
    assert calls == expected
