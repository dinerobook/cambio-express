"""An address of the old server-rendered pages still opens its page in
the app."""


def test_transfers_page_redirects_to_spa(logged_in_client):
    resp = logged_in_client.get("/transfers", follow_redirects=False)
    assert resp.status_code == 301
    assert resp.headers["Location"] == "/app/transfers"
