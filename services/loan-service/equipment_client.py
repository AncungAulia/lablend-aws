"""HTTP client used by loan-service to talk to equipment-service."""

import os

import requests

TIMEOUT_SECONDS = 3


class EquipmentUnavailable(Exception):
    """equipment-service could not be reached or answered with a server error."""


def _base_url():
    return os.environ.get("EQUIPMENT_SERVICE_URL", "http://equipment-service:5000").rstrip("/")


def _request(method, path, **kwargs):
    try:
        res = requests.request(method, f"{_base_url()}{path}", timeout=TIMEOUT_SECONDS, **kwargs)
    except requests.RequestException as exc:
        raise EquipmentUnavailable(str(exc)) from exc
    if res.status_code >= 500:
        raise EquipmentUnavailable(f"equipment-service answered {res.status_code}")
    return res


def get_equipment(equipment_id):
    """Return the equipment as a dict, or None if it does not exist."""
    res = _request("GET", f"/equipment/{equipment_id}")
    if res.status_code == 404:
        return None
    res.raise_for_status()
    return res.json()


def set_status(equipment_id, status):
    """Set the equipment status. Returns False if the equipment does not exist."""
    res = _request("PUT", f"/equipment/{equipment_id}", json={"status": status})
    if res.status_code == 404:
        return False
    res.raise_for_status()
    return True


def ping():
    try:
        return _request("GET", "/equipment/health").status_code == 200
    except EquipmentUnavailable:
        return False
