import re
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app import phone_lab
from app.core import PUBLIC_URL, now
from app.main import app
from app.models import Identity, User
from app.phone_lab import LabEvent, LabLine
from test_platform import API, PASSWORD, account, station


def contact(owner):
    row = owner.post(API + "/identities", json={"label": "Телефон магазина"}).json()
    return row, f"{API}/identities/{row['id']}/phone-lab"


def action(owner, path, state, name, **data):
    return owner.post(path + "/actions", json={"action": name, "version": state["version"], **data})


def test_lab_line_sms_call_and_owner_isolation(station):
    owner = account(station, "phone-owner@login.test")
    other = account(station, "other-phone@login.test")
    row, path = contact(owner)
    assert owner.get(path).json()["number"] is None
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: owner.post(path).json(), range(2)))
    state, repeated = results
    assert repeated == state and re.fullmatch(r"УЧ-\d{4}-\d{4}", state["number"])
    assert owner.get(API + "/phone/offers").json()["offers"] == []
    other_path = contact(other)[1]
    assert other.post(other_path).json()["number"] != state["number"]
    assert other.get(path).status_code == other.post(path).status_code == 404
    assert action(other, path, state, "receive_code").status_code == 404
    assert TestClient(app, base_url=PUBLIC_URL).get(path).status_code == 401
    assert owner.post(path + "/actions", headers={"X-CSRF-Token": ""},
                      json={"version": 1, "action": "receive_code"}).status_code == 403
    assert action(owner, path, state, "send_sms", text=" ").status_code == 422
    assert action(owner, path, state, "receive_code", text="ignored").status_code == 422

    started = state
    state = action(owner, path, state, "receive_code").json()
    assert re.fullmatch(r"Код учебного магазина: \d{6}", state["events"][0]["text"])
    assert action(owner, path, started, "receive_code").status_code == 409
    for cmd, direction, text in [("receive_sms", "in", "Заказ готов"), ("send_sms", "out", "Заберу сегодня")]:
        state = action(owner, path, state, cmd, text=text).json()
        assert state["events"][0]["text"] == text and state["events"][0]["direction"] == direction
    assert owner.get(path).json() == state
    with station() as db:
        encrypted = list(db.scalars(select(LabEvent.body)))
        assert all(value.startswith("v1.") and "Заказ" not in value for value in encrypted)
    state = action(owner, path, state, "receive_call").json()
    assert state["events"][0]["state"] == "ringing"
    assert action(owner, path, state, "place_call").status_code == 409
    state = action(owner, path, state, "answer").json()
    assert state["events"][0]["state"] == "connected"
    state = action(owner, path, state, "hang_up").json()
    completed = state["events"][0]
    assert completed["state"] == "completed" and completed["ended_at"] >= completed["answered_at"]
    state = action(owner, path, state, "receive_call").json()
    state = action(owner, path, state, "miss").json()
    assert state["events"][0]["state"] == "missed"
    state = action(owner, path, state, "place_call").json()
    assert state["events"][0]["state"] == "dialing" and state["events"][0]["direction"] == "out"
    state = action(owner, path, state, "disable").json()
    assert not state["enabled"] and state["events"][0]["state"] == "canceled"
    assert action(owner, path, state, "send_sms", text="Запрещено").status_code == 409
    restored = action(owner, path, state, "enable").json()
    assert restored["number"] == state["number"] and restored["events"] == state["events"]
    with station() as db:
        owner_id = db.get(Identity, row["id"]).user_id
        exported = list(phone_lab.export_lab_rows(db, owner_id))
        assert all(item["identity_id"] == row["id"] for _, item in exported)
        assert exported[0][0] == "lab_phone_lines" and exported[0][1]["number"] == restored["number"]
        assert any(kind == "lab_phone_events" and data["text"] == "Заберу сегодня" for kind, data in exported)

    owner.post(API + "/auth/step-up", json={"password": PASSWORD}).raise_for_status()
    owner.request("DELETE", path.removesuffix("/phone-lab") + "/email-alias",
                  json={"address": row["email_alias"]["address"], "version": row["version"]}).raise_for_status()
    assert owner.get(path).status_code == 404
    with station() as db:
        assert db.scalar(select(func.count()).select_from(LabEvent)) == 0
        assert db.scalar(select(func.count()).select_from(LabLine)) == 1
        db.execute(delete(User))
        db.commit()
        assert db.scalar(select(func.count()).select_from(LabLine)) == 0


def test_lab_timeout_conflict_and_local_only(station, monkeypatch):
    owner = account(station, "phone-timeout@login.test")
    _, path = contact(owner)
    state = owner.post(path).json()
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: action(owner, path, state, "receive_call"), range(2)))
    assert sorted(result.status_code for result in results) == [200, 409]
    waiting = owner.get(path).json()
    with station.begin() as db:
        call = db.scalar(select(LabEvent))
        call.created_at = now() - phone_lab.RING_SECONDS - 2
    assert action(owner, path, waiting, "answer").status_code == 409
    missed = owner.get(path).json()
    assert missed["events"][0]["state"] == "missed"
    state = action(owner, path, missed, "place_call").json()
    state = action(owner, path, state, "answer").json()
    state = action(owner, path, state, "hang_up").json()
    assert state["events"][0]["state"] == "completed" and state["events"][0]["direction"] == "out"
    monkeypatch.setenv("UKRYTIE_ENV", "production")
    assert not phone_lab.local_enabled()
    assert owner.get(path).status_code == owner.post(path).status_code == 404
    assert action(owner, path, state, "receive_code").status_code == 404

