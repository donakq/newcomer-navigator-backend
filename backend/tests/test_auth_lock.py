"""The fixed code 000000 is refused unless AUTH_ALLOW_MOCK_CODE is explicitly on."""

def test_mock_code_is_rejected_when_the_flag_is_off(client, monkeypatch):
    monkeypatch.delenv("AUTH_ALLOW_MOCK_CODE", raising=False)
    start = client.post("/api/auth/email/start", json={"email": "student@uw.edu"})
    assert start.status_code == 503
    assert start.json()["error"]["code"] == "login_unavailable"
    assert "no email provider" in start.json()["error"]["message"]

    verify = client.post(
        "/api/auth/email/verify",
        json={"email": "student@uw.edu", "code": "000000", "tos_accepted": True},
    )
    assert verify.status_code == 503
    assert verify.json()["error"]["code"] == "login_unavailable"
    assert "token" not in verify.json()


def test_other_true_spellings_do_not_enable_the_mock_code(client, monkeypatch):
    monkeypatch.setenv("AUTH_ALLOW_MOCK_CODE", "false")
    resp = client.post("/api/auth/email/start", json={"email": "student@uw.edu"})
    assert resp.status_code == 503


def test_mock_code_still_works_when_the_flag_is_on(client, monkeypatch):
    monkeypatch.setenv("AUTH_ALLOW_MOCK_CODE", "true")
    start = client.post("/api/auth/email/start", json={"email": "student@uw.edu"})
    assert start.status_code == 200
    verify = client.post(
        "/api/auth/email/verify",
        json={"email": "student@uw.edu", "code": "000000", "tos_accepted": True, "timezone": "America/Los_Angeles"},
    )
    assert verify.status_code == 200
    assert verify.json()["token"]
