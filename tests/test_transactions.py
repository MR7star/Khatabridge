import pytest
from datetime import date
from decimal import Decimal

from backend.app.models import Transaction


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
    assert response.status_code == 201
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

    assert response.status_code == 201
    transaction = response.json()["transaction"]
    assert transaction["id"] == 1
    assert transaction["business_id"] == business_id
    assert transaction["transaction_date"] == "2026-11-30"
    assert transaction["description"] == "Stock purchase"
    assert transaction["amount"] == "250.5000"
    assert transaction["transaction_type"] == "expense"
    assert transaction["category"] is None
    assert transaction["created_at"]

    listed = client.get(f"/businesses/{business_id}/transactions")
    assert listed.status_code == 200
    assert listed.json()["items"] == [transaction]
    assert listed.json()["total_items"] == 1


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
        assert response.status_code == 201

    response = client.get(f"/businesses/{business_id}/transactions")

    assert response.status_code == 200
    assert [item["description"] for item in response.json()["items"]] == [
        "Newest sale",
        "Middle sale",
        "Older sale",
    ]
    assert response.json()["page"] == 1
    assert response.json()["page_size"] == 20
    assert response.json()["total_items"] == 3
    assert response.json()["total_pages"] == 1
    assert response.json()["has_next"] is False
    assert response.json()["has_previous"] is False


def add_stored_transactions(test_db_session_factory, business_id, count, category="Sales"):
    with test_db_session_factory() as db:
        db.add_all(
            [
                Transaction(
                    business_id=business_id,
                    transaction_date=date(2026, 12, 1),
                    description=f"Transaction {index}",
                    amount=Decimal("1.0000"),
                    transaction_type="income",
                    category=category if index % 2 == 0 else "Supplies",
                )
                for index in range(1, count + 1)
            ]
        )
        db.commit()


def test_transaction_pagination_default_and_custom_page(client, test_db_session_factory):
    business_id = create_business(client)
    add_stored_transactions(test_db_session_factory, business_id, 45)

    first_page = client.get(f"/businesses/{business_id}/transactions")
    middle_page = client.get(
        f"/businesses/{business_id}/transactions?page=2&page_size=7"
    )
    final_page = client.get(
        f"/businesses/{business_id}/transactions?page=3&page_size=20"
    )

    assert first_page.status_code == 200
    assert first_page.json()["page"] == 1
    assert first_page.json()["page_size"] == 20
    assert first_page.json()["total_items"] == 45
    assert first_page.json()["total_pages"] == 3
    assert first_page.json()["has_next"] is True
    assert first_page.json()["has_previous"] is False
    assert len(first_page.json()["items"]) == 20
    assert [item["id"] for item in middle_page.json()["items"]] == list(
        range(38, 31, -1)
    )
    assert middle_page.json()["page"] == 2
    assert middle_page.json()["page_size"] == 7
    assert middle_page.json()["has_next"] is True
    assert middle_page.json()["has_previous"] is True
    assert [item["id"] for item in final_page.json()["items"]] == [
        5, 4, 3, 2, 1
    ]
    assert final_page.json()["has_next"] is False
    assert final_page.json()["has_previous"] is True


def test_empty_and_beyond_final_pages_have_valid_metadata(client, test_db_session_factory):
    business_id = create_business(client)
    empty = client.get(f"/businesses/{business_id}/transactions")
    assert empty.status_code == 200
    assert empty.json() == {
        "items": [],
        "page": 1,
        "page_size": 20,
        "total_items": 0,
        "total_pages": 0,
        "has_next": False,
        "has_previous": False,
    }

    add_stored_transactions(test_db_session_factory, business_id, 5)
    beyond = client.get(
        f"/businesses/{business_id}/transactions?page=4&page_size=2"
    )
    assert beyond.status_code == 200
    assert beyond.json() == {
        "items": [],
        "page": 4,
        "page_size": 2,
        "total_items": 5,
        "total_pages": 3,
        "has_next": False,
        "has_previous": True,
    }


def test_category_filter_is_applied_before_pagination_and_count(
    client, test_db_session_factory
):
    business_id = create_business(client)
    add_stored_transactions(test_db_session_factory, business_id, 9)

    response = client.get(
        f"/businesses/{business_id}/transactions?category=Sales&page=2&page_size=2"
    )

    assert response.status_code == 200
    assert response.json()["total_items"] == 4
    assert response.json()["total_pages"] == 2
    assert response.json()["page"] == 2
    assert len(response.json()["items"]) == 2
    assert all(item["category"] == "Sales" for item in response.json()["items"])


@pytest.mark.parametrize(
    "query",
    [
        "page=0",
        "page=-1",
        "page_size=0",
        "page_size=-1",
        "page_size=101",
    ],
)
def test_transaction_pagination_rejects_invalid_values(client, query):
    business_id = create_business(client)

    response = client.get(f"/businesses/{business_id}/transactions?{query}")

    assert response.status_code == 422
    assert any(
        error["loc"][1] in {"page", "page_size"}
        for error in response.json()["detail"]
    )


def test_create_transaction_trims_and_returns_category(client):
    business_id = create_business(client)

    response = client.post(
        f"/businesses/{business_id}/transactions",
        json=transaction_payload(category="  Supplies  "),
    )

    assert response.status_code == 201
    assert response.json()["transaction"]["category"] == "Supplies"

    listed = client.get(f"/businesses/{business_id}/transactions")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["category"] == "Supplies"


def test_list_transactions_filters_by_exact_trimmed_category(client):
    business_id = create_business(client)
    for category in ["Supplies", "Transport", "supplies", None]:
        response = client.post(
            f"/businesses/{business_id}/transactions",
            json=transaction_payload(category=category),
        )
        assert response.status_code == 201

    filtered = client.get(
        f"/businesses/{business_id}/transactions",
        params={"category": "  Supplies  "},
    )
    case_sensitive = client.get(
        f"/businesses/{business_id}/transactions",
        params={"category": "supplies"},
    )

    assert filtered.status_code == 200
    assert [item["category"] for item in filtered.json()["items"]] == [
        "Supplies"
    ]
    assert case_sensitive.status_code == 200
    assert [item["category"] for item in case_sensitive.json()["items"]] == [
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
