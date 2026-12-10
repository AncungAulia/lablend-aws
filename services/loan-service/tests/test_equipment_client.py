import pytest
import requests

import equipment_client as ec


class FakeResponse:
    def __init__(self, status, body=None):
        self.status_code = status
        self._body = body or {}

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


@pytest.fixture()
def calls(monkeypatch):
    log = []

    def install(response=None, exc=None):
        def fake_request(method, url, timeout=None, **kwargs):
            log.append((method, url, timeout, kwargs))
            if exc:
                raise exc
            return response

        monkeypatch.setattr(ec.requests, "request", fake_request)
        return log

    return install


def test_get_uses_base_url_and_timeout(calls, monkeypatch):
    monkeypatch.setenv("EQUIPMENT_SERVICE_URL", "http://eq:5000/")
    log = calls(FakeResponse(200, {"name": "Laptop"}))
    assert ec.get_equipment("abc") == {"name": "Laptop"}
    assert log[0][:3] == ("GET", "http://eq:5000/equipment/abc", 3)


def test_get_404_returns_none(calls):
    calls(FakeResponse(404))
    assert ec.get_equipment("abc") is None


def test_set_status_sends_json(calls):
    log = calls(FakeResponse(200))
    assert ec.set_status("abc", "BORROWED") is True
    assert log[0][3]["json"] == {"status": "BORROWED"}


def test_set_status_404_returns_false(calls):
    calls(FakeResponse(404))
    assert ec.set_status("abc", "BORROWED") is False


def test_connection_error_raises_unavailable(calls):
    calls(exc=requests.ConnectionError("refused"))
    with pytest.raises(ec.EquipmentUnavailable):
        ec.get_equipment("abc")


def test_server_error_raises_unavailable(calls):
    calls(FakeResponse(503))
    with pytest.raises(ec.EquipmentUnavailable):
        ec.set_status("abc", "AVAILABLE")


def test_ping(calls):
    calls(FakeResponse(200))
    assert ec.ping() is True
    calls(exc=requests.Timeout("slow"))
    assert ec.ping() is False
