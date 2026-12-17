"""Cliente ISAPI do Hikvision DS-KB8112-IM: abrir porta, URL RTSP e fluxo de eventos."""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from typing import Iterable, Iterator
from urllib.parse import quote

import requests
from requests.auth import HTTPDigestAuth

from porteiro.config import DeviceConfig

_OPEN_BODY = b"<RemoteControlDoor><cmd>open</cmd></RemoteControlDoor>"
_CONNECT_TIMEOUT_S = 5.0


class DoorError(Exception):
    """Falha ao falar com o porteiro; a mensagem é o motivo em português."""


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _find_text(root: ET.Element, name: str) -> str | None:
    for el in root.iter():
        if _local(el.tag) == name:
            return (el.text or "").strip()
    return None


class HikvisionClient:
    def __init__(self, device: DeviceConfig, timeout_s: float = 5.0,
                 session: requests.Session | None = None):
        self._device = device
        self._timeout_s = timeout_s
        self._session = session or requests.Session()
        self._session.auth = HTTPDigestAuth(device.user, device.password)

    def _url(self, path: str) -> str:
        return f"http://{self._device.host}{path}"

    def open_door(self) -> None:
        url = self._url(f"/ISAPI/AccessControl/RemoteControl/door/{self._device.door_id}")
        try:
            resp = self._session.put(url, data=_OPEN_BODY, timeout=self._timeout_s,
                                     headers={"Content-Type": "application/xml"})
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
            raise DoorError("tempo esgotado") from None
        except requests.exceptions.RequestException as exc:
            raise DoorError(f"falha de rede ({type(exc).__name__})") from None
        if resp.status_code == 401:
            raise DoorError("senha ou usuário recusados")
        if resp.status_code != 200:
            raise DoorError(f"resposta {resp.status_code}")
        try:
            code = _find_text(ET.fromstring(resp.content), "statusCode")
        except ET.ParseError:
            code = None
        if code != "1":
            raise DoorError("porteiro recusou o comando")

    def rtsp_url(self) -> str:
        d = self._device
        return (f"rtsp://{quote(d.user, safe='')}:{quote(d.password, safe='')}"
                f"@{d.host}:554/Streaming/Channels/{d.rtsp_channel}")

    def alert_stream(self) -> Iterator[dict]:
        """Eventos do porteiro até a conexão cair (o chamador reconecta)."""
        url = self._url("/ISAPI/Event/notification/alertStream")
        try:
            resp = self._session.get(url, stream=True,
                                     timeout=(_CONNECT_TIMEOUT_S, None))
        except requests.exceptions.RequestException as exc:
            raise DoorError("tempo esgotado") from exc
        with resp:
            if resp.status_code == 401:
                raise DoorError("senha ou usuário recusados")
            if resp.status_code != 200:
                raise DoorError(f"resposta {resp.status_code}")
            m = re.search(r'boundary="?([^";]+)"?', resp.headers.get("Content-Type", ""))
            boundary = m.group(1).encode() if m else b"MIME_boundary"
            for headers, body in split_multipart(resp.iter_content(chunk_size=4096), boundary):
                event = parse_alert_part(body, headers.get("content-type", ""))
                if event is not None:
                    yield event


def split_multipart(chunks: Iterable[bytes], boundary: bytes) -> Iterator[tuple[dict, bytes]]:
    """Separa um fluxo multipart em (cabeçalhos em minúsculas, corpo).

    Usa Content-Length quando existe, para entregar o evento sem esperar o
    próximo delimitador (o porteiro só o envia no próximo evento).
    """
    delim = b"\r\n--" + boundary
    buf = b"\r\n"  # permite casar o primeiro delimitador, que não tem CRLF antes
    it = iter(chunks)

    def more() -> bool:
        nonlocal buf
        try:
            buf += next(it)
            return True
        except StopIteration:
            return False

    while True:
        # delimitador
        while (i := buf.find(delim)) < 0:
            if not more():
                return
        buf = buf[i + len(delim):]
        while len(buf) < 2:
            if not more():
                return
        if buf.startswith(b"--"):
            return
        # resto da linha do delimitador + cabeçalhos
        while (j := buf.find(b"\r\n\r\n")) < 0:
            if not more():
                return
        head = buf[:j].split(b"\r\n", 1)
        head_block = head[1] if len(head) > 1 else b""
        headers = {}
        for line in head_block.split(b"\r\n"):
            k, sep, v = line.partition(b":")
            if sep:
                headers[k.decode("latin-1").strip().lower()] = v.decode("latin-1").strip()
        buf = buf[j + 4:]
        # corpo
        length = headers.get("content-length", "")
        if length.isdigit():
            n = int(length)
            while len(buf) < n:
                if not more():
                    return
            body, buf = buf[:n], buf[n:]
        else:
            while (k := buf.find(delim)) < 0:
                if not more():
                    return
            body, buf = buf[:k], buf[k:]
        yield headers, body


def parse_alert_part(body: bytes, content_type: str) -> dict | None:
    """Interpreta um evento (XML ou JSON); None se não for um evento legível."""
    text = body.decode("utf-8", errors="replace").strip()
    if not text:
        return None
    try:
        if text.startswith("<"):
            root = ET.fromstring(body.strip())
            event_type = _find_text(root, "eventType")
            event_state = _find_text(root, "eventState")
        elif text.startswith("{"):
            data = json.loads(text)
            event_type = data.get("eventType")
            event_state = data.get("eventState")
        else:
            return None
    except (ET.ParseError, ValueError, AttributeError):
        return None
    if not event_type:
        return None
    return {"eventType": str(event_type), "eventState": str(event_state or ""), "raw": text}


def is_doorbell(event: dict, doorbell_types: list[str]) -> bool:
    return event.get("eventType") in doorbell_types and event.get("eventState") != "inactive"
