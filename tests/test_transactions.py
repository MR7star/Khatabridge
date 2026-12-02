import pytest


def create_business(client):
    response = client.post(
        "/businesses",
        json={
            "business_name": "Corner Shop",
            "owner_name": "Sam Lee",
            "business_type": "Retail",
            "monthly_revenue": 12000,
        },
    )
    assert response.status_code == 200
    return response.json()["business"]["id"]


def transaction_payload(**overrides):
    payload = {
        "transaction_date": "2026-11-30",
        "description": "Stock purchase",
        "amount": 250.5,
        "transaction_type": "expense",
    }
    payload.update(overrides)
    return payload


def test_create_transaction_persists_and_returns_saved_fields(client):
    business_id = create_business(client)

    response = client.post(
        f"/businesses/{business_id}/transactions",
        json=transaction_payload(),
    )

    assert response.status_code == 200
    transaction = response.json()["transaction"]
    assert transaction["id"] == 1
    assert transaction["business_id"] == business_id
    assert transaction["transaction_date"] == "2026-11-30"
    assert transaction["description"] == "Stock purchase"
    assert transaction["amount"] == 250.5
    assert transaction["transaction_type"] == "expense"
    assert transaction["category"] is None
    assert transaction["created_at"]

    listed = client.get(f"/businesses/{business_id}/transactions")
    assert listed.status_code == 200
    assert listed.json()["transactions"] == [transaction]


@pytest.mark.parametrize(
    "overrides,invalid_field",
    [
        ({"amount": 0}, "amount"),
        ({"amount": -2}, "amount"),
        ({"description": ""}, "description"),
        ({"description": "   "}, "description"),
        ({"transaction_type": "transfer"}, "transaction_type"),
        ({"transaction_date": "not-a-date"}, "transaction_date"),
        ({"category": "   "}, "category"),
    ],
)
def test_create_transaction_rejects_invalid_inputs(client, overrides, invalid_field):
    business_id = create_business(client)

    response = client.post(
        f"/businesses/{business_id}/transactions",
        json=transaction_payload(**overrides),
    )

    assert response.status_code == 422
    assert any(error["loc"][-1] == invalid_field for error in response.json()["detail"])


def test_list_transactions_orders_by_transaction_date_newest_first(client):
    business_id = create_business(client)
    for transaction_date, description in [
        ("2026-11-28", "Older sale"),
        ("2026-12-01", "Newest sale"),
        ("2026-11-30", "Middle sale"),
    ]:
        response = client.post(
            f"/businesses/{business_id}/transactions",
            json=transaction_payload(
                transaction_date=transaction_date,
                description=description,
                transaction_type="income",
            ),
        )
        assert response.status_code == 200

    response = client.get(f"/businesses/{business_id}/transactions")

    assert response.status_code == 200
    assert [item["description"] for item in response.json()["transactions"]] == [
        "Newest sale",
        "Middle sale",
        "Older sale",
    ]


def test_create_transaction_trims_and_returns_category(client):
    business_id = create_business(client)

    response = client.post(
        f"/businesses/{business_id}/transactions",
        json=transaction_payload(category="  Supplies  "),
    )

    assert response.status_code == 200
    assert response.json()["transaction"]["category"] == "Supplies"

    listed = client.get(f"/businesses/{business_id}/transactions")
    assert listed.status_code == 200
    assert listed.json()["transactions"][0]["category"] == "Supplies"


def test_list_transactions_filters_by_exact_trimmed_category(client):
    business_id = create_business(client)
    for category in ["Supplies", "Transport", "supplies", None]:
        response = client.post(
            f"/businesses/{business_id}/transactions",
            json=transaction_payload(category=category),
        )
        assert response.status_code == 200

    filtered = client.get(
        f"/businesses/{business_id}/transactions",
        params={"category": "  Supplies  "},
    )
    case_sensitive = client.get(
        f"/businesses/{business_id}/transactions",
        params={"category": "supplies"},
    )

    assert filtered.status_code == 200
    assert [item["category"] for item in filtered.json()["transactions"]] == [
        "Supplies"
    ]
    assert case_sensitive.status_code == 200
    assert [item["category"] for item in case_sensitive.json()["transactions"]] == [
        "supplies"
    ]


@pytest.mark.parametrize("method", ["post", "get"])
def test_transactions_return_404_for_nonexistent_business(client, method):
    url = "/businesses/999/transactions"
    if method == "post":
        response = client.post(url, json=transaction_payload())
    else:
        response = client.get(url)

    assert response.status_code == 404
    assert response.json() == {"detail": "Business not found"}
