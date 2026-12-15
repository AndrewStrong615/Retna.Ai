"""Test helper for the value-bound review protocol: sign, and if the server answers with review items, confirm exactly
those items (with the fingerprints it sent) and sign again. On a branch without list checks the first call succeeds."""


def confirm_items(items):
    return [{"item_id": i["item_id"], "fingerprint": i["fingerprint"]} for i in items if "confirm" in i["actions"]]


def sign_confirming(c, headers, eid, body):
    r = c.post(f"/encounters/{eid}/sign", headers=headers, json=body)
    d = r.json().get("detail") if r.status_code == 422 else None
    if isinstance(d, dict) and d.get("code") == "review_required":
        r = c.post(f"/encounters/{eid}/sign", headers=headers, json={
            **body, "acknowledgements": confirm_items(d["review"]["items"])})
    return r


def acks_for(c, headers, eid, body, only=None):
    """The value-bound confirmations the server asks for right now (a refused probe has no side effects)."""
    r = c.post(f"/encounters/{eid}/sign", headers=headers, json=body)
    d = r.json()["detail"]
    assert r.status_code == 422 and d["code"] == "review_required", r.text
    return [a for a in confirm_items(d["review"]["items"]) if only is None or a["item_id"] in only]
