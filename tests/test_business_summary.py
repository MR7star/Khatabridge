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


def add_transaction(
    client, business_id, amount, transaction_type, transaction_date="2026-12-01"
):
    response = client.post(
        f"/businesses/{business_id}/transactions",
        json={
            "transaction_date": transaction_date,
            "description": "Daily transaction",
            "amount": amount,
            "transaction_type": transaction_type,
        },
    )
    assert response.status_code == 201


def test_summary_calculates_total_income_and_transaction_count(client):
    business_id = create_business(client)
    add_transaction(client, business_id, 0.1, "income")
    add_transaction(client, business_id, 0.2, "income")
    add_transaction(client, business_id, 5, "expense")

    response = client.get(f"/businesses/{business_id}/summary")

    assert response.status_code == 200
    assert response.json()["total_income"] == "0.3000"
    assert response.json()["transaction_count"] == 3


def test_summary_calculates_total_expenses_without_float_rounding(client):
    business_id = create_business(client)
    add_transaction(client, business_id, 0.1, "expense")
    add_transaction(client, business_id, 0.2, "expense")

    response = client.get(f"/businesses/{business_id}/summary")

    assert response.status_code == 200
    assert response.json()["total_expenses"] == "0.3000"


def test_summary_calculates_net_cash_flow(client):
    business_id = create_business(client)
    add_transaction(client, business_id, 10.2, "income")
    add_transaction(client, business_id, 0.2, "expense")

    response = client.get(f"/businesses/{business_id}/summary")

    assert response.status_code == 200
    assert response.json()["net_cash_flow"] == "10.0000"


def test_summary_returns_zero_values_for_business_without_transactions(client):
    business_id = create_business(client)

    response = client.get(f"/businesses/{business_id}/summary")

    assert response.status_code == 200
    assert response.json() == {
        "total_income": "0.0000",
        "total_expenses": "0.0000",
        "net_cash_flow": "0.0000",
        "transaction_count": 0,
    }


def test_summary_returns_404_for_nonexistent_business(client):
    response = client.get(
        "/businesses/999/summary?start_date=2026-12-01&end_date=2026-12-31"
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Business not found"}


def test_summary_applies_start_date_only_inclusively(client):
    business_id = create_business(client)
    add_transaction(client, business_id, 5, "income", "2026-11-30")
    add_transaction(client, business_id, 10, "income", "2026-12-01")
    add_transaction(client, business_id, 3, "expense", "2026-12-02")

    response = client.get(
        f"/businesses/{business_id}/summary?start_date=2026-12-01"
    )

    assert response.status_code == 200
    assert response.json() == {
        "total_income": "10.0000",
        "total_expenses": "3.0000",
        "net_cash_flow": "7.0000",
        "transaction_count": 2,
    }


def test_summary_applies_end_date_only_inclusively(client):
    business_id = create_business(client)
    add_transaction(client, business_id, 5, "income", "2026-11-30")
    add_transaction(client, business_id, 10, "income", "2026-12-01")
    add_transaction(client, business_id, 3, "expense", "2026-12-02")

    response = client.get(
        f"/businesses/{business_id}/summary?end_date=2026-12-01"
    )

    assert response.status_code == 200
    assert response.json() == {
        "total_income": "15.0000",
        "total_expenses": "0.0000",
        "net_cash_flow": "15.0000",
        "transaction_count": 2,
    }


def test_summary_applies_both_date_bounds_inclusively(client):
    business_id = create_business(client)
    add_transaction(client, business_id, 5, "income", "2026-11-30")
    add_transaction(client, business_id, 10, "income", "2026-12-01")
    add_transaction(client, business_id, 3, "expense", "2026-12-02")
    add_transaction(client, business_id, 8, "income", "2026-12-03")

    response = client.get(
        f"/businesses/{business_id}/summary"
        "?start_date=2026-12-01&end_date=2026-12-02"
    )

    assert response.status_code == 200
    assert response.json() == {
        "total_income": "10.0000",
        "total_expenses": "3.0000",
        "net_cash_flow": "7.0000",
        "transaction_count": 2,
    }


def test_summary_rejects_start_date_after_end_date(client):
    business_id = create_business(client)

    response = client.get(
        f"/businesses/{business_id}/summary"
        "?start_date=2026-12-02&end_date=2026-12-01"
    )

    assert response.status_code == 422
    assert response.json() == {
        "detail": "start_date must be on or before end_date"
    }


def test_summary_returns_zero_for_empty_date_period(client):
    business_id = create_business(client)
    add_transaction(client, business_id, 10, "income", "2026-11-30")

    response = client.get(
        f"/businesses/{business_id}/summary?start_date=2026-12-01"
    )

    assert response.status_code == 200
    assert response.json() == {
        "total_income": "0.0000",
        "total_expenses": "0.0000",
        "net_cash_flow": "0.0000",
        "transaction_count": 0,
    }
