import pytest
import requests
import responses
from requests.auth import HTTPDigestAuth

from porteiro.config import DeviceConfig
from porteiro.hikvision import (
    DoorError,
    HikvisionClient,
    is_doorbell,
    parse_alert_part,
    split_multipart,
)

URL = "http://10.0.0.5/ISAPI/AccessControl/RemoteControl/door/1"
OK = "<ResponseStatus><statusCode>1</statusCode></ResponseStatus>"


def make_client(password="segredo"):
    return HikvisionClient(DeviceConfig(host="10.0.0.5", user="admin", password=password))


@responses.activate
def test_open_door_ok():
    responses.put(URL, body=OK)
    client = make_client()
    client.open_door()
    req = responses.calls[0].request
    assert b"<cmd>open</cmd>" in req.body
    assert req.headers["Content-Type"] == "application/xml"


def test_session_uses_digest_auth():
    client = make_client()
    assert isinstance(client._session.auth, HTTPDigestAuth)


@responses.activate
def test_open_door_401():
    responses.put(URL, status=401)
    with pytest.raises(DoorError, match="senha ou usuário recusados"):
        make_client().open_door()


@responses.activate
@pytest.mark.parametrize("exc", [
    requests.exceptions.ConnectTimeout(),
    requests.exceptions.ReadTimeout(),
    requests.exceptions.ConnectionError(),
])
def test_open_door_timeout(exc):
    responses.put(URL, body=exc)
    with pytest.raises(DoorError, match="tempo esgotado"):
        make_client().open_door()


@responses.activate
def test_open_door_other_status():
    responses.put(URL, status=500)
    with pytest.raises(DoorError, match="resposta 500"):
        make_client().open_door()


@responses.activate
def test_open_door_status_not_ok():
    responses.put(URL, body="<ResponseStatus><statusCode>4</statusCode></ResponseStatus>")
    with pytest.raises(DoorError, match="porteiro recusou"):
        make_client().open_door()


@responses.activate
def test_open_door_namespaced_ok():
    responses.put(URL, body='<ResponseStatus xmlns="http://www.hikvision.com/ver20/XMLSchema">'
                            "<statusCode>1</statusCode></ResponseStatus>")
    make_client().open_door()


@responses.activate
def test_open_door_unparseable_200_is_refusal():
    responses.put(URL, body="lixo")
    with pytest.raises(DoorError, match="porteiro recusou"):
        make_client().open_door()


def test_rtsp_url_quotes_password():
    assert make_client("a@b:c").rtsp_url() == (
        "rtsp://admin:a%40b%3Ac@10.0.0.5:554/Streaming/Channels/102")


XML_EVENT = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b'<EventNotificationAlert version="2.0" xmlns="http://www.hikvision.com/ver20/XMLSchema">'
    b"<eventType>X</eventType><eventState>active</eventState></EventNotificationAlert>"
)


def test_parse_xml_event():
    ev = parse_alert_part(XML_EVENT, "application/xml; charset=UTF-8")
    assert ev["eventType"] == "X"
    assert ev["eventState"] == "active"
    assert "EventNotificationAlert" in ev["raw"]


def test_parse_json_event():
    body = b'{"eventType": "Y", "eventState": "inactive"}'
    ev = parse_alert_part(body, "application/json")
    assert ev["eventType"] == "Y" and ev["eventState"] == "inactive"


def test_parse_garbage_returns_none():
    assert parse_alert_part(b"\x00\x01garbage", "application/xml") is None
    assert parse_alert_part(b"nope", "application/json") is None
    assert parse_alert_part(b"", "") is None


def test_is_doorbell():
    ev = {"eventType": "X", "eventState": "active", "raw": ""}
    assert is_doorbell(ev, ["X"])
    assert not is_doorbell(ev, ["Z"])
    assert not is_doorbell(ev, [])
    assert not is_doorbell({**ev, "eventState": "inactive"}, ["X"])


def _payload(boundary=b"MIME_boundary"):
    p1 = XML_EVENT
    p2 = XML_EVENT.replace(b">X<", b">Y<")
    b = b"--" + boundary
    return (
        b + b"\r\nContent-Type: application/xml; charset=\"UTF-8\"\r\n"
        b"Content-Length: " + str(len(p1)).encode() + b"\r\n\r\n" + p1 + b"\r\n"
        + b + b"\r\nContent-Type: application/xml\r\n\r\n" + p2 + b"\r\n"
        + b + b"--\r\n"
    ), p1, p2


@pytest.mark.parametrize("size", [1, 3, 7, 50, 10_000])
def test_split_multipart_odd_chunks(size):
    data, p1, p2 = _payload()
    chunks = [data[i:i + size] for i in range(0, len(data), size)]
    parts = list(split_multipart(chunks, b"MIME_boundary"))
    assert [body for _, body in parts] == [p1, p2]
    assert parts[0][0]["content-type"].startswith("application/xml")


@responses.activate
def test_alert_stream_end_to_end():
    data, _, _ = _payload()
    responses.get("http://10.0.0.5/ISAPI/Event/notification/alertStream", body=data,
                  headers={"Content-Type": "multipart/mixed; boundary=MIME_boundary"})
    events = list(make_client().alert_stream())
    assert [e["eventType"] for e in events] == ["X", "Y"]
    assert responses.calls[0].request.url.endswith("/alertStream")


@responses.activate
def test_alert_stream_skips_unparseable_and_quoted_boundary():
    b = b"--B"
    data = (b + b"\r\nContent-Type: image/jpeg\r\n\r\n\xff\xd8junk\r\n"
            + b + b"\r\nContent-Type: application/xml\r\n\r\n" + XML_EVENT + b"\r\n" + b + b"--\r\n")
    responses.get("http://10.0.0.5/ISAPI/Event/notification/alertStream", body=data,
                  headers={"Content-Type": 'multipart/mixed; boundary="B"'})
    assert [e["eventType"] for e in make_client().alert_stream()] == ["X"]


@responses.activate
def test_alert_stream_http_error():
    responses.get("http://10.0.0.5/ISAPI/Event/notification/alertStream", status=401)
    with pytest.raises(DoorError, match="senha ou usuário recusados"):
        list(make_client().alert_stream())


def test_split_multipart_yields_without_waiting_for_next_boundary():
    data, p1, _ = _payload()
    first_only = data[:data.index(b"\r\n--MIME_boundary", 5)]  # termina no fim do 1o corpo
    parts = list(split_multipart([first_only], b"MIME_boundary"))
    assert [b for _, b in parts] == [p1]
