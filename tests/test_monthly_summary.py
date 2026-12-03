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


def add_transaction(client, business_id, transaction_date, amount, transaction_type):
    response = client.post(
        f"/businesses/{business_id}/transactions",
        json={
            "transaction_date": transaction_date,
            "description": "Monthly summary test transaction",
            "amount": amount,
            "transaction_type": transaction_type,
        },
    )
    assert response.status_code == 201


def test_monthly_summary_combines_transactions_in_same_month(client):
    business_id = create_business(client)
    add_transaction(client, business_id, "2026-01-02", 0.1, "income")
    add_transaction(client, business_id, "2026-01-15", 0.2, "income")
    add_transaction(client, business_id, "2026-01-31", 0.05, "expense")

    response = client.get(f"/businesses/{business_id}/monthly-summary")

    assert response.status_code == 200
    assert response.json() == {
        "monthly_summaries": [
            {
                "month": "2026-01",
                "total_income": "0.3000",
                "total_expenses": "0.0500",
                "net_cash_flow": "0.2500",
                "transaction_count": 3,
            }
        ]
    }


def test_monthly_summary_orders_months_chronologically(client):
    business_id = create_business(client)
    add_transaction(client, business_id, "2026-03-01", 30, "income")
    add_transaction(client, business_id, "2026-01-01", 10, "income")
    add_transaction(client, business_id, "2026-02-01", 5, "expense")

    response = client.get(f"/businesses/{business_id}/monthly-summary")

    assert response.status_code == 200
    assert [item["month"] for item in response.json()["monthly_summaries"]] == [
        "2026-01",
        "2026-02",
        "2026-03",
    ]
    assert [item["net_cash_flow"] for item in response.json()["monthly_summaries"]] == [
        "10.0000",
        "-5.0000",
        "30.0000",
    ]


def test_monthly_summary_date_bounds_are_inclusive(client):
    business_id = create_business(client)
    add_transaction(client, business_id, "2026-11-30", 5, "income")
    add_transaction(client, business_id, "2026-12-01", 10, "income")
    add_transaction(client, business_id, "2026-12-31", 3, "expense")
    add_transaction(client, business_id, "2027-01-01", 8, "income")

    response = client.get(
        f"/businesses/{business_id}/monthly-summary"
        "?start_date=2026-12-01&end_date=2026-12-31"
    )

    assert response.status_code == 200
    assert response.json()["monthly_summaries"] == [
        {
            "month": "2026-12",
            "total_income": "10.0000",
            "total_expenses": "3.0000",
            "net_cash_flow": "7.0000",
            "transaction_count": 2,
        }
    ]


def test_monthly_summary_allows_either_date_bound_alone(client):
    business_id = create_business(client)
    add_transaction(client, business_id, "2026-11-30", 5, "income")
    add_transaction(client, business_id, "2026-12-01", 10, "income")
    add_transaction(client, business_id, "2026-12-31", 3, "expense")
    add_transaction(client, business_id, "2027-01-01", 8, "income")

    start_only = client.get(
        f"/businesses/{business_id}/monthly-summary?start_date=2026-12-01"
    )
    end_only = client.get(
        f"/businesses/{business_id}/monthly-summary?end_date=2026-12-31"
    )

    assert start_only.status_code == 200
    assert [
        item["month"] for item in start_only.json()["monthly_summaries"]
    ] == ["2026-12", "2027-01"]
    assert end_only.status_code == 200
    assert [item["month"] for item in end_only.json()["monthly_summaries"]] == [
        "2026-11",
        "2026-12",
    ]


def test_monthly_summary_returns_empty_list_for_empty_period(client):
    business_id = create_business(client)
    add_transaction(client, business_id, "2026-11-30", 10, "income")

    response = client.get(
        f"/businesses/{business_id}/monthly-summary?start_date=2026-12-01"
    )

    assert response.status_code == 200
    assert response.json() == {"monthly_summaries": []}


def test_monthly_summary_returns_404_for_nonexistent_business(client):
    response = client.get("/businesses/999/monthly-summary")

    assert response.status_code == 404
    assert response.json() == {"detail": "Business not found"}


def test_monthly_summary_rejects_start_date_after_end_date(client):
    business_id = create_business(client)

    response = client.get(
        f"/businesses/{business_id}/monthly-summary"
        "?start_date=2026-12-02&end_date=2026-12-01"
    )

    assert response.status_code == 422
    assert response.json() == {
        "detail": "start_date must be on or before end_date"
    }
