import json
import threading
import time

from app.prompts import PROFILE_MARKER
from tests.conftest import BACKEND, make_app


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _session(client, customer_id: str | None = None) -> str:
    body = {} if customer_id is None else {"customer_id": customer_id}
    response = client.post("/sessions", json=body)
    assert response.status_code == 200
    return response.json()["session_id"]


def test_draft_is_hidden_until_publish_and_scoped_to_customer(client, app):
    app.state.knowledge.add_customer(
        customer_id="other-co",
        company_name="Other Co",
        persona="You are the host for Other Co. Be brief.",
        handoff="email other@other-co.example",
        facts=[
            {
                "id": "hours",
                "keywords": ["hours"],
                "text": "Other Co is open by appointment only.",
            }
        ],
    )
    harbor = _session(client)
    other = _session(client, "other-co")
    original = client.post(
        "/turns/text",
        json={"session_id": harbor, "text": "What are your cafe hours?"},
    ).json()["reply"]
    assert "Wednesday" in original

    draft = {
        "facts": [
            {
                "id": "hours",
                "keywords": ["hours"],
                "text": "The cafe is open Monday only, 9am to noon.",
            }
        ]
    }
    saved = client.put("/knowledge/draft", json=draft, headers=_auth("dev-operator"))
    assert saved.status_code == 200
    assert saved.json()["channel"] == "draft"
    still = client.post(
        "/turns/text",
        json={"session_id": harbor, "text": "What are your cafe hours?"},
    ).json()["reply"]
    assert still == original
    assert "Monday" not in still

    forbidden = client.put(
        "/knowledge/draft",
        json=draft,
        headers={**_auth("other-operator"), "X-Customer-Id": "harbor-and-hearth"},
    )
    assert forbidden.status_code == 403

    published = client.post("/knowledge/publish", headers=_auth("dev-operator"))
    assert published.status_code == 200
    assert published.json()["channel"] == "published"
    updated = client.post(
        "/turns/text",
        json={"session_id": harbor, "text": "What are your cafe hours?"},
    ).json()["reply"]
    assert "Monday" in updated
    untouched = client.post(
        "/turns/text",
        json={"session_id": other, "text": "What are your hours?"},
    ).json()["reply"]
    assert "appointment" in untouched
    assert "Monday" not in untouched


def test_upload_stays_in_draft(client):
    session_id = _session(client)
    uploaded = client.post(
        "/knowledge/upload",
        content="DRAFT_ONLY_SENTINEL is the guest wifi password for the office.",
        headers={**_auth("dev-operator"), "Content-Type": "text/plain"},
    )
    assert uploaded.status_code == 200
    assert any("DRAFT_ONLY_SENTINEL" in fact["text"] for fact in uploaded.json()["facts"])
    reply = client.post(
        "/turns/text",
        json={"session_id": session_id, "text": "What is the guest wifi password?"},
    ).json()["reply"]
    assert "DRAFT_ONLY_SENTINEL" not in reply
    assert "host@harborandhearth.example" in reply


def test_analytics_feed_is_derived_and_idempotent(client, app):
    started = threading.Event()
    release = threading.Event()

    def slow_classify(text: str):
        started.set()
        release.wait(timeout=3)
        return "positive", ["greeting"]

    app.state.analytics.classifier = slow_classify
    session_id = _session(client)
    phrase = "Thanks, this is great"
    response = client.post("/turns/text", json={"session_id": session_id, "text": phrase})
    assert response.status_code == 200
    assert started.wait(timeout=2)
    updates, _cursor = app.state.analytics_store.feed("harbor-and-hearth", 0, 20)
    assert updates == []
    release.set()

    deadline = time.time() + 2
    updates = []
    while time.time() < deadline:
        updates, cursor = app.state.analytics_store.feed("harbor-and-hearth", 0, 20)
        if updates:
            break
        time.sleep(0.02)
    assert len(updates) == 1
    update = updates[0]
    assert update["sentiment"] == "positive"
    assert "greeting" in update["topics"]
    assert update["session_turn_count"] == 1
    assert "text" not in update
    assert phrase not in json.dumps(update)
    columns = {
        row[1]
        for row in app.state.db.conn.execute("PRAGMA table_info(analytics_turns)")
    }
    assert {"sentiment", "topics", "interaction_at", "session_id", "turn_id"} <= columns
    assert "transcript" not in columns
    assert "text" not in columns

    app.state.analytics_store.upsert(
        session_id=update["session_id"],
        turn_id=update["turn_id"],
        customer_id="harbor-and-hearth",
        sentiment="unclear",
        topics=["general"],
    )
    assert app.state.analytics_store.count_for_turn(update["session_id"], update["turn_id"]) == 1

    denied = client.get("/analytics/feed?customer_id=harbor-and-hearth")
    assert denied.status_code == 401
    scoped = client.get(
        "/analytics/feed?customer_id=other-co",
        headers=_auth("dev-organizer"),
    )
    assert scoped.status_code == 403
    feed = client.get(
        "/analytics/feed?customer_id=harbor-and-hearth&cursor=0",
        headers=_auth("dev-organizer"),
    )
    assert feed.status_code == 200
    body = feed.json()
    assert body["updates"][0]["sentiment"] in {"positive", "unclear"}
    again = client.get(
        f"/analytics/feed?customer_id=harbor-and-hearth&cursor={body['cursor']}",
        headers=_auth("dev-organizer"),
    )
    assert again.json()["updates"] == []
    assert session_id in app.state.sessions._sessions


def test_analytics_can_be_unavailable(tmp_path):
    def explode(_text: str):
        raise RuntimeError("classifier down")

    app = make_app(tmp_path, analytics_classifier=explode)
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        session_id = _session(client)
        assert client.post(
            "/turns/text",
            json={"session_id": session_id, "text": "When was Harbor & Hearth founded?"},
        ).status_code == 200
        deadline = time.time() + 2
        updates = []
        while time.time() < deadline:
            updates, _cursor = app.state.analytics_store.feed("harbor-and-hearth", 0, 10)
            if updates:
                break
            time.sleep(0.02)
    assert updates[0]["sentiment"] == "unavailable"
    assert updates[0]["topics"] == ["unavailable"]


def test_scripted_replies_are_preloaded_payloads():
    replies = json.loads((BACKEND / "demo" / "scripted_replies.json").read_text(encoding="utf-8"))
    assert 2 <= len(replies) <= 3
    for item in replies:
        assert item["reply"]
        assert item["match"]
        words = [entry["word"] for entry in item["timing"]]
        assert words
        assert item["timing"][0]["start_ms"] == 0
        previous = -1
        for entry in item["timing"]:
            assert entry["end_ms"] > entry["start_ms"]
            assert entry["start_ms"] >= previous
            previous = entry["end_ms"]


def test_profile_marker_is_documented():
    assert PROFILE_MARKER == "PROFILE_DATA_JSON:"
