import json
import logging

import requests
import responses

from porteiro.decision import ButtonPressed
from porteiro.telegram import TelegramClient

TOKEN = "123:SECRETTOKEN"
BASE = f"https://api.telegram.org/bot{TOKEN}/"
OK = {"ok": True, "result": {}}


def client(chats=(1,)):
    return TelegramClient(TOKEN, list(chats))


def keyboard(token):
    return json.dumps({"inline_keyboard": [[{"text": "Abrir", "callback_data": token}]]})


@responses.activate
def test_notify_photo_with_button():
    responses.post(BASE + "sendPhoto", json=OK)
    assert client().notify("Oi", b"JPEG", "t1") == 1
    req = responses.calls[0].request
    body = req.body if isinstance(req.body, bytes) else req.body.read()
    assert b'name="caption"' in body and b"Oi" in body
    assert b'"callback_data": "t1"' in body
    assert json.loads(keyboard("t1")) == {
        "inline_keyboard": [[{"text": "Abrir", "callback_data": "t1"}]]}
    assert b"JPEG" in body and b'name="chat_id"' in body


@responses.activate
def test_notify_text_only_uses_sendMessage():
    responses.post(BASE + "sendMessage", json=OK)
    assert client((1, 2)).notify("Oi", None, None) == 2
    assert len(responses.calls) == 2
    sent = json.loads(responses.calls[0].request.body)
    assert sent["text"] == "Oi" and sent["chat_id"] == 1
    assert "reply_markup" not in sent


@responses.activate
def test_notify_text_with_button_markup():
    responses.post(BASE + "sendMessage", json=OK)
    client().notify("Oi", None, "t9")
    sent = json.loads(responses.calls[0].request.body)
    assert sent["reply_markup"] == {
        "inline_keyboard": [[{"text": "Abrir", "callback_data": "t9"}]]}


@responses.activate
def test_notify_survives_network_error():
    responses.post(BASE + "sendMessage", body=requests.ConnectionError("boom"))
    assert client().notify("Oi", None, None) == 0


@responses.activate
def test_notify_ok_false_counts_as_failure_per_chat():
    responses.post(BASE + "sendMessage", json={"ok": False, "description": "x"})
    responses.post(BASE + "sendMessage", json=OK)
    assert client((1, 2)).notify("Oi", None, None) == 1


@responses.activate
def test_notify_http_error_is_failure():
    responses.post(BASE + "sendMessage", status=500, json={"ok": False})
    assert client().notify("Oi", None, None) == 0


@responses.activate
def test_token_never_logged(caplog):
    caplog.set_level(logging.DEBUG)
    err = requests.ConnectionError(f"HTTPSConnectionPool: url {BASE}sendMessage failed")
    responses.post(BASE + "sendMessage", body=err)
    responses.get(BASE + "getUpdates", body=err)
    responses.post(BASE + "answerCallbackQuery", body=err)
    c = client()
    c.notify("Oi", None, None)
    c.poll(None)
    c.answer("cb", "x")
    assert caplog.records
    assert "SECRETTOKEN" not in caplog.text


@responses.activate
def test_poll_parses_callback():
    responses.get(BASE + "getUpdates", json={"ok": True, "result": [
        {"update_id": 10, "callback_query": {
            "id": "cbid", "from": {"id": 123}, "data": "t1"}}]})
    out, off = client().poll(None)
    assert out == [ButtonPressed(123, "t1", "cbid")]
    assert off == 11
    url = responses.calls[0].request.url
    assert "allowed_updates=" in url and "callback_query" in url
    assert "offset" not in url


@responses.activate
def test_poll_sends_offset_and_long_timeout():
    responses.get(BASE + "getUpdates", json={"ok": True, "result": []})
    out, off = client().poll(5, timeout_s=25)
    assert (out, off) == ([], 5)
    assert "offset=5" in responses.calls[0].request.url
    assert "timeout=25" in responses.calls[0].request.url


def test_poll_http_timeout_exceeds_long_poll():
    seen = {}

    class S:
        def get(self, url, params=None, timeout=None):
            seen["timeout"] = timeout
            raise requests.Timeout("t")

    c = TelegramClient(TOKEN, [1], session=S())
    assert c.poll(3, timeout_s=25) == ([], 3)
    assert seen["timeout"] >= 35


@responses.activate
def test_poll_skips_junk_but_advances_offset():
    responses.get(BASE + "getUpdates", json={"ok": True, "result": [
        {"update_id": 1, "message": {"text": "hi"}},
        {"update_id": 2, "callback_query": {"id": "a", "from": {"id": 5}}},
        {"update_id": 3, "callback_query": {"id": "b", "from": {"id": "x"}, "data": "d"}},
        {"update_id": 4, "callback_query": {"id": "c", "data": "d"}},
        {"update_id": 5, "callback_query": {"id": "d", "from": {"id": 7}, "data": "ok"}},
    ]})
    out, off = client().poll(None)
    assert out == [ButtonPressed(7, "ok", "d")]
    assert off == 6


@responses.activate
def test_poll_network_error_keeps_offset():
    responses.get(BASE + "getUpdates", body=requests.ConnectionError("x"))
    assert client().poll(7) == ([], 7)


@responses.activate
def test_poll_ok_false_keeps_offset():
    responses.get(BASE + "getUpdates", json={"ok": False})
    assert client().poll(7) == ([], 7)


@responses.activate
def test_answer_posts_and_swallows_errors():
    responses.post(BASE + "answerCallbackQuery", json=OK)
    client().answer("cb", "Aberto")
    sent = json.loads(responses.calls[0].request.body)
    assert sent == {"callback_query_id": "cb", "text": "Aberto"}
    responses.replace(responses.POST, BASE + "answerCallbackQuery",
                      body=requests.ConnectionError("x"))
    client().answer("cb", "x")
