import pytest
from sqlalchemy import text

from tests.conftest import bearer

PROFILE = "/api/v1/users/me/profile"


@pytest.fixture()
def signup_without_profile(signup, db_session_factory):
    """Sign up, then drop the profile that sign-up seeds from the full name."""

    def _signup(email: str) -> str:
        body = signup(email)
        with db_session_factory() as db:
            db.execute(
                text("DELETE FROM jobai.user_profiles WHERE user_id = :id"), {"id": body["user"]["id"]}
            )
            db.commit()
        return body["session"]["access_token"]

    return _signup


@pytest.fixture()
def token(signup_without_profile):
    return signup_without_profile("ada@example.com")


@pytest.mark.parametrize("method", ["get", "post", "patch"])
@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer not-a-real-token"}, {"Authorization": "Basic abc"}]
)
def test_profile_requires_authentication(client, method, headers):
    kwargs = {"headers": headers}
    if method != "get":
        kwargs["json"] = {"first_name": "Ada"}
    resp = getattr(client, method)(PROFILE, **kwargs)
    assert resp.status_code == 401
    assert client.get("/api/v1/users/me", headers=headers).status_code == 401


def test_create_profile(client, token):
    resp = client.post(
        PROFILE,
        headers=bearer(token),
        json={
            "first_name": "  Ada ",
            "last_name": "Lovelace",
            "country_code": "gb",
            "linkedin_url": "https://www.linkedin.com/in/ada",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["first_name"] == "Ada"
    assert body["country_code"] == "GB"
    assert body["linkedin_url"] == "https://www.linkedin.com/in/ada"
    assert body["middle_name"] is None

    again = client.post(PROFILE, headers=bearer(token), json={"first_name": "Ada"})
    assert again.status_code == 409


def test_create_profile_validation(client, token):
    assert client.post(PROFILE, headers=bearer(token), json={}).status_code == 422
    assert client.post(PROFILE, headers=bearer(token), json={"first_name": "  "}).status_code == 422
    resp = client.post(PROFILE, headers=bearer(token), json={"first_name": "Ada", "user_id": "x"})
    assert resp.status_code == 422


def test_get_profile(client, token):
    assert client.get(PROFILE, headers=bearer(token)).status_code == 404
    client.post(PROFILE, headers=bearer(token), json={"first_name": "Ada", "city": "London"})
    resp = client.get(PROFILE, headers=bearer(token))
    assert resp.status_code == 200
    assert resp.json()["first_name"] == "Ada"
    assert resp.json()["city"] == "London"


def test_update_profile(client, token):
    created = client.post(
        PROFILE, headers=bearer(token), json={"first_name": "Ada", "city": "London"}
    ).json()
    resp = client.patch(
        PROFILE,
        headers=bearer(token),
        json={"professional_headline": "Mathematician", "city": None},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["first_name"] == "Ada"
    assert body["professional_headline"] == "Mathematician"
    assert body["city"] is None
    assert body["updated_at"] >= created["updated_at"]

    assert client.patch(PROFILE, headers=bearer(token), json={}).status_code == 422
    assert client.patch(PROFILE, headers=bearer(token), json={"first_name": None}).status_code == 422


def test_update_missing_profile(client, token):
    assert client.patch(PROFILE, headers=bearer(token), json={"city": "Paris"}).status_code == 404


def test_cross_user_profile_access(client, signup_without_profile):
    ada = signup_without_profile("ada@example.com")
    bob = signup_without_profile("bob@example.com")
    client.post(PROFILE, headers=bearer(ada), json={"first_name": "Ada"})

    # Bob only ever sees his own (non-existent) profile, and cannot alter Ada's.
    assert client.get(PROFILE, headers=bearer(bob)).status_code == 404
    assert client.patch(PROFILE, headers=bearer(bob), json={"first_name": "Mallory"}).status_code == 404
    bob_profile = client.post(PROFILE, headers=bearer(bob), json={"first_name": "Bob"}).json()

    ada_profile = client.get(PROFILE, headers=bearer(ada)).json()
    assert ada_profile["first_name"] == "Ada"
    assert ada_profile["user_id"] != bob_profile["user_id"]


def test_profile_full_name_combines_first_and_last(client, signup, auth_provider):
    token = signup("pragna@example.com", full_name="Pragna Murkiker")["session"]["access_token"]
    profile = client.get(PROFILE, headers=bearer(token)).json()
    assert (profile["first_name"], profile["last_name"], profile["full_name"]) == ("Pragna", "Murkiker", "Pragna Murkiker")

    resp = client.patch(PROFILE, headers=bearer(token), json={"first_name": " Pragna Sai ", "last_name": "M"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["full_name"] == "Pragna Sai M"
    assert auth_provider.account("pragna@example.com").metadata["full_name"] == "Pragna Sai M"

    client.patch(PROFILE, headers=bearer(token), json={"city": "Pune"})
    assert auth_provider.account("pragna@example.com").metadata["full_name"] == "Pragna Sai M"


def test_existing_middle_name_stays_in_full_name(client, signup):
    token = signup("mary@example.com", full_name="Mary Dyke")["session"]["access_token"]
    resp = client.patch(PROFILE, headers=bearer(token), json={"middle_name": "Ann"})
    assert resp.json()["full_name"] == "Mary Ann Dyke"
    resp = client.patch(PROFILE, headers=bearer(token), json={"first_name": "Mary Ann", "middle_name": None})
    assert (resp.json()["middle_name"], resp.json()["full_name"]) == (None, "Mary Ann Dyke")


def test_create_profile_syncs_full_name(client, token, auth_provider):
    resp = client.post(PROFILE, headers=bearer(token), json={"first_name": "Ada", "last_name": "King"})
    assert resp.json()["full_name"] == "Ada King"
    assert auth_provider.account("ada@example.com").metadata["full_name"] == "Ada King"


@pytest.mark.parametrize("body", [{"first_name": "123"}, {"last_name": "--"}, {"last_name": "x" * 101}])
def test_name_validation(client, signup, body):
    token = signup("ada@example.com")["session"]["access_token"]
    assert client.patch(PROFILE, headers=bearer(token), json=body).status_code == 422


def test_name_saved_when_auth_metadata_update_fails(client, signup, auth_provider):
    token = signup("ada@example.com")["session"]["access_token"]
    auth_provider.fail_metadata_update = True
    resp = client.patch(PROFILE, headers=bearer(token), json={"last_name": "Byron"})
    assert resp.status_code == 200
    assert resp.json()["full_name"] == "Ada Byron"
    assert client.get(PROFILE, headers=bearer(token)).json()["last_name"] == "Byron"
