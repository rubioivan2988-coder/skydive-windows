"""Mocked httpx SSE streaming tests for Gemini, OpenAI-compatible, Ollama, and Demo providers."""

import json
import threading
from unittest.mock import MagicMock, patch

from skydive.brain.providers import DemoProvider, GeminiProvider, OllamaProvider, OpenAICompatibleProvider
from skydive.models.actions import DoneAction, SayAction, StreamingActionParser


def _mock_stream_response(lines: list[str], status_code: int = 200):
    resp = MagicMock()
    resp.status_code = status_code
    resp.iter_lines.return_value = iter(lines)
    resp.read.return_value = b""
    cm = MagicMock()
    cm.__enter__.return_value = resp
    cm.__exit__.return_value = False
    return cm


def test_gemini_provider_sse_streaming():
    sse_lines = [
        'data: {"candidates":[{"content":{"parts":[{"text":"{\\"action\\":\\"say\\",\\"text\\":\\"Hola\\"}\\n"}]}}]}',
        'data: {"candidates":[{"content":{"parts":[{"text":"{\\"action\\":\\"done\\",\\"summary\\":\\"OK\\"}\\n"}]}}]}',
        "data: [DONE]",
    ]
    mock_client = MagicMock()
    mock_client.stream.return_value = _mock_stream_response(sse_lines)
    mock_client.__enter__.return_value = mock_client
    mock_client.__exit__.return_value = False

    with patch("skydive.brain.providers.httpx.Client", return_value=mock_client):
        prov = GeminiProvider(api_key="test-key", model="gemini-flash-latest")
        parser = StreamingActionParser()
        actions = []
        for chunk in prov.stream_turn("sys", "hola", "AAAA", [], threading.Event()):
            actions.extend(parser.feed(chunk))
        actions.extend(parser.flush())

    assert len(actions) == 2
    assert isinstance(actions[0], SayAction)
    assert isinstance(actions[1], DoneAction)


def test_openai_provider_sse_streaming():
    sse_lines = [
        'data: {"choices":[{"delta":{"content":"{\\"action\\":\\"say\\",\\"text\\":\\"Listo\\"}\\n"}}]}',
        'data: {"choices":[{"delta":{"content":"{\\"action\\":\\"done\\",\\"summary\\":\\"Fin\\"}\\n"}}]}',
        "data: [DONE]",
    ]
    mock_client = MagicMock()
    mock_client.stream.return_value = _mock_stream_response(sse_lines)
    mock_client.__enter__.return_value = mock_client
    mock_client.__exit__.return_value = False

    with patch("skydive.brain.providers.httpx.Client", return_value=mock_client):
        prov = OpenAICompatibleProvider("openai", "sk-test", "https://api.openai.com/v1", "gpt-4o-mini")
        parser = StreamingActionParser()
        actions = []
        for chunk in prov.stream_turn("sys", "hola", "AAAA", [], threading.Event()):
            actions.extend(parser.feed(chunk))
        actions.extend(parser.flush())

    assert len(actions) == 2
    assert isinstance(actions[0], SayAction)
    assert isinstance(actions[1], DoneAction)


def test_ollama_provider_ndjson_streaming():
    lines = [
        json.dumps({"message": {"content": '{"action":"say","text":"Local"}\n'}}),
        json.dumps({"message": {"content": '{"action":"done","summary":"Hecho"}\n'}}),
    ]
    mock_client = MagicMock()
    mock_client.stream.return_value = _mock_stream_response(lines)
    mock_client.__enter__.return_value = mock_client
    mock_client.__exit__.return_value = False

    with patch("skydive.brain.providers.httpx.Client", return_value=mock_client):
        prov = OllamaProvider("http://127.0.0.1:11434", "llama3.2-vision")
        parser = StreamingActionParser()
        actions = []
        for chunk in prov.stream_turn("sys", "hola", "AAAA", [], threading.Event()):
            actions.extend(parser.feed(chunk))
        actions.extend(parser.flush())

    assert len(actions) == 2
    assert isinstance(actions[0], SayAction)
    assert isinstance(actions[1], DoneAction)


def test_demo_provider_runs_offline():
    prov = DemoProvider(fast_for_test=True)
    parser = StreamingActionParser()
    actions = []
    for chunk in prov.stream_turn("sys", "abre bloc de notas", "", [], threading.Event()):
        actions.extend(parser.feed(chunk))
    actions.extend(parser.flush())
    assert any(isinstance(a, SayAction) for a in actions)
    assert any(isinstance(a, DoneAction) for a in actions)
