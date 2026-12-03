import pytest


def create_business(client):
    response = client.post(
        "/businesses",
        json={
            "business_name": "Decimal Shop",
            "owner_name": "Owner",
            "business_type": "Retail",
            "monthly_revenue": 1000,
        },
    )
    assert response.status_code == 201
    return response.json()["business"]["id"]


def add_transaction(client, business_id, amount, transaction_type, date, category):
    return client.post(
        f"/businesses/{business_id}/transactions",
        json={
            "transaction_date": date,
            "description": "Precision test transaction",
            "amount": amount,
            "transaction_type": transaction_type,
            "category": category,
        },
    )


def test_decimal_amounts_persist_and_sum_exactly(client):
    business_id = create_business(client)
    first = add_transaction(
        client, business_id, "0.10", "income", "2026-01-02", "Sales"
    )
    second = add_transaction(
        client, business_id, 0.20, "income", "2026-01-03", "Sales"
    )

    assert first.status_code == second.status_code == 201
    assert first.json()["transaction"]["amount"] == "0.1000"
    assert second.json()["transaction"]["amount"] == "0.2000"

    listed = client.get(f"/businesses/{business_id}/transactions")
    summary = client.get(f"/businesses/{business_id}/summary")

    assert [item["amount"] for item in listed.json()["items"]] == [
        "0.2000",
        "0.1000",
    ]
    assert summary.json() == {
        "total_income": "0.3000",
        "total_expenses": "0.0000",
        "net_cash_flow": "0.3000",
        "transaction_count": 2,
    }


def test_multiple_decimal_places_are_exact_in_all_summary_groupings(client):
    business_id = create_business(client)
    add_transaction(client, business_id, "1.2345", "income", "2026-01-01", "Sales")
    add_transaction(client, business_id, "0.0001", "income", "2026-01-02", "Sales")
    add_transaction(
        client, business_id, "0.2345", "expense", "2026-01-03", "Supplies"
    )
    add_transaction(client, business_id, "0.1000", "income", "2026-02-01", None)

    summary = client.get(f"/businesses/{business_id}/summary")
    category_summary = client.get(f"/businesses/{business_id}/category-summary")
    monthly_summary = client.get(f"/businesses/{business_id}/monthly-summary")

    assert summary.json() == {
        "total_income": "1.3346",
        "total_expenses": "0.2345",
        "net_cash_flow": "1.1001",
        "transaction_count": 4,
    }
    by_category = {
        item["category"]: item
        for item in category_summary.json()["category_summaries"]
    }
    assert by_category["Sales"]["total_income"] == "1.2346"
    assert by_category["Sales"]["net_cash_flow"] == "1.2346"
    assert by_category["Supplies"]["total_expenses"] == "0.2345"
    assert by_category["Uncategorized"]["total_income"] == "0.1000"
    by_month = {
        item["month"]: item for item in monthly_summary.json()["monthly_summaries"]
    }
    assert by_month["2026-01"]["total_income"] == "1.2346"
    assert by_month["2026-01"]["total_expenses"] == "0.2345"
    assert by_month["2026-01"]["net_cash_flow"] == "1.0001"
    assert by_month["2026-02"]["net_cash_flow"] == "0.1000"


@pytest.mark.parametrize(
    "amount",
    [
        0,
        -0.01,
        "NaN",
        "Infinity",
        "-Infinity",
        "0.00001",
        "123456789012345.0000",
    ],
)
def test_transaction_amount_rejects_invalid_decimal_values(client, amount):
    business_id = create_business(client)
    response = add_transaction(
        client, business_id, amount, "income", "2026-01-01", "Sales"
    )

    assert response.status_code == 422
    assert any(error["loc"][-1] == "amount" for error in response.json()["detail"])


def test_transaction_amount_accepts_numeric_strings_and_fixed_scale_boundary(client):
    business_id = create_business(client)
    response = add_transaction(
        client,
        business_id,
        "123456.1234",
        "income",
        "2026-01-01",
        "Sales",
    )

    assert response.status_code == 201
    assert response.json()["transaction"]["amount"] == "123456.1234"
    retrieved = client.get(f"/businesses/{business_id}/transactions")
    assert retrieved.json()["items"][0]["amount"] == "123456.1234"
