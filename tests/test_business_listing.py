def profile(name, revenue=25000):
    return {
        "business_name": name,
        "owner_name": f"{name} Owner",
        "business_type": "Retail",
        "monthly_revenue": revenue,
    }


def create_business(client, name, revenue=25000):
    response = client.post("/businesses", json=profile(name, revenue))
    assert response.status_code == 201
    return response.json()["business"]


def test_business_listing_requires_authentication(anonymous_client):
    response = anonymous_client.get("/businesses")

    assert response.status_code == 401


def test_business_listing_returns_empty_list_for_user_without_businesses(
    client, second_user_client
):
    create_business(second_user_client, "Other User Shop")

    response = client.get("/businesses")

    assert response.status_code == 200
    assert response.json() == {"businesses": []}


def test_business_listing_returns_profile_without_owner_id_and_formats_revenue(client):
    created = create_business(client, "Example Store", 25000)

    response = client.get("/businesses")

    assert response.status_code == 200
    profiles = response.json()["businesses"]
    assert profiles == [created]
    assert profiles[0]["monthly_revenue"] == "25000.0000"
    assert all("owner_id" not in item for item in profiles)


def test_business_listing_returns_all_businesses_in_ascending_id_order(client):
    first = create_business(client, "First Shop")
    second = create_business(client, "Second Shop")
    third = create_business(client, "Third Shop")

    response = client.get("/businesses")

    assert response.status_code == 200
    profiles = response.json()["businesses"]
    assert [item["id"] for item in profiles] == sorted(
        [first["id"], second["id"], third["id"]]
    )
    assert {item["business_name"] for item in profiles} == {
        "First Shop",
        "Second Shop",
        "Third Shop",
    }
    assert all("owner_id" not in item for item in profiles)


def test_business_listing_isolated_between_users_and_ignores_owner_id_query(
    client, second_user_client
):
    own_profile = create_business(client, "User A Shop")
    other_profile = create_business(second_user_client, "User B Shop")

    user_a_response = client.get(f"/businesses?owner_id={other_profile['id']}")
    user_b_response = second_user_client.get(
        f"/businesses?owner_id={own_profile['id']}"
    )

    assert user_a_response.status_code == user_b_response.status_code == 200
    assert user_a_response.json() == {"businesses": [own_profile]}
    assert user_b_response.json() == {"businesses": [other_profile]}
