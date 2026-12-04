import pytest


def create_business(client):
    profile = {
        "business_name": "Owner Shop",
        "owner_name": "Profile Contact",
        "business_type": "Retail",
        "monthly_revenue": 12000,
    }
    response = client.post("/businesses", json=profile)
    assert response.status_code == 201
    return response.json()["business"]["id"]


def transaction_payload():
    return {
        "transaction_date": "2026-12-01",
        "description": "Sample sale",
        "amount": 25,
        "transaction_type": "income",
    }


def test_owner_can_access_every_business_route(client):
    business_id = create_business(client)
    created = client.post(
        f"/businesses/{business_id}/transactions", json=transaction_payload()
    )
    assert created.status_code == 201

    responses = [
        client.get(f"/businesses/{business_id}"),
        client.get(f"/businesses/{business_id}/transactions"),
        client.get(f"/businesses/{business_id}/summary"),
        client.get(f"/businesses/{business_id}/category-summary"),
        client.get(f"/businesses/{business_id}/monthly-summary"),
    ]

    assert all(response.status_code == 200 for response in responses)


def test_unauthenticated_users_cannot_access_protected_business_routes(
    client, anonymous_client
):
    business_id = create_business(client)
    route_requests = [
        ("get", "/businesses"),
        ("get", f"/businesses/{business_id}"),
        ("post", f"/businesses/{business_id}/transactions"),
        ("get", f"/businesses/{business_id}/transactions"),
        ("get", f"/businesses/{business_id}/summary"),
        ("get", f"/businesses/{business_id}/category-summary"),
        ("get", f"/businesses/{business_id}/monthly-summary"),
    ]

    for method, path in route_requests:
        if method == "post":
            response = anonymous_client.post(path, json=transaction_payload())
        else:
            response = anonymous_client.get(path)
        assert response.status_code == 401, path

    create_response = anonymous_client.post(
        "/businesses",
        json={
            "business_name": "No Auth Shop",
            "owner_name": "Contact",
            "business_type": "Retail",
            "monthly_revenue": 100,
        },
    )
    assert create_response.status_code == 401


def test_root_and_health_remain_public(anonymous_client):
    assert anonymous_client.get("/").status_code == 200
    assert anonymous_client.get("/health").status_code == 200


def test_pagination_parameters_do_not_bypass_business_ownership(
    client, second_user_client, anonymous_client
):
    business_id = create_business(client)
    path = f"/businesses/{business_id}/transactions?page=100&page_size=1"

    anonymous = anonymous_client.get(path)
    cross_user = second_user_client.get(path)
    nonexistent = client.get("/businesses/999999/transactions?page=100&page_size=1")

    assert anonymous.status_code == 401
    assert cross_user.status_code == 404
    assert nonexistent.status_code == 404
    assert cross_user.json() == nonexistent.json() == {"detail": "Business not found"}


@pytest.mark.parametrize(
    "method,path_suffix",
    [
        ("get", ""),
        ("post", "/transactions"),
        ("get", "/transactions"),
        ("get", "/summary"),
        ("get", "/category-summary"),
        ("get", "/monthly-summary"),
    ],
)
def test_other_users_receive_same_404_for_business_data(
    client, second_user_client, method, path_suffix
):
    business_id = create_business(client)
    created_transaction = client.post(
        f"/businesses/{business_id}/transactions", json=transaction_payload()
    )
    assert created_transaction.status_code == 201

    path = f"/businesses/{business_id}{path_suffix}"
    if method == "post":
        response = second_user_client.post(path, json=transaction_payload())
    else:
        response = second_user_client.get(path)

    nonexistent = client.get(f"/businesses/999999{path_suffix}")
    assert response.status_code == 404
    assert response.json() == {"detail": "Business not found"}
    assert response.json() == nonexistent.json()


def test_business_creation_rejects_owner_id_from_request_body(client):
    response = client.post(
        "/businesses",
        json={
            "business_name": "Owner Shop",
            "owner_name": "Profile Contact",
            "business_type": "Retail",
            "monthly_revenue": 12000,
            "owner_id": 999999,
        },
    )

    assert response.status_code == 422
    assert any(error["loc"][-1] == "owner_id" for error in response.json()["detail"])
