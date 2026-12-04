from fastapi.routing import APIRoute

from backend.app.main import app
from backend.app.models import Business, Transaction
from backend.app.schemas import BusinessProfileResponse, TransactionResponse


def test_every_api_route_declares_a_response_model():
    routes = [route for route in app.routes if isinstance(route, APIRoute)]

    assert routes
    assert all(route.response_model is not None for route in routes)


def test_orm_models_validate_against_public_response_schemas():
    business = Business(
        id=7,
        business_name="Corner Shop",
        owner_name="Owner",
        business_type="Retail",
        monthly_revenue=125.5,
        owner_id=88,
    )
    transaction = Transaction(
        id=9,
        business_id=7,
        transaction_date="2026-12-01",
        description="Sale",
        amount="125.5000",
        transaction_type="income",
        category=None,
        created_at="2026-12-01T10:00:00+00:00",
    )

    business_response = BusinessProfileResponse.model_validate(business)
    transaction_response = TransactionResponse.model_validate(transaction)

    assert business_response.model_dump() == {
        "id": 7,
        "business_name": "Corner Shop",
        "owner_name": "Owner",
        "business_type": "Retail",
        "monthly_revenue": "125.5000",
    }
    assert transaction_response.model_dump(mode="json")["amount"] == "125.5000"
    assert "owner_id" not in business_response.model_dump()
    assert "password_hash" not in transaction_response.model_dump()


def test_openapi_has_response_models_for_all_api_endpoints():
    schema = app.openapi()
    paths = schema["paths"]

    expected_models = {
        ("/auth/register", "post"): "UserRegistrationResponse",
        ("/auth/login", "post"): "LoginTokenResponse",
        ("/businesses", "post"): "BusinessCreateResponse",
        ("/businesses", "get"): "BusinessListResponse",
        ("/businesses/{business_id}", "get"): "BusinessReadResponse",
        ("/businesses/{business_id}/transactions", "post"): "TransactionCreateResponse",
        ("/businesses/{business_id}/transactions", "get"): "PaginatedResponse_TransactionResponse_",
        ("/businesses/{business_id}/summary", "get"): "BusinessSummaryResponse",
        ("/businesses/{business_id}/monthly-summary", "get"): "MonthlySummaryResponse",
        ("/businesses/{business_id}/category-summary", "get"): "CategorySummaryResponse",
        ("/health/live", "get"): "HealthResponse",
        ("/health/ready", "get"): "ReadinessResponse",
    }

    for (path, method), schema_name in expected_models.items():
        response_schema = paths[path][method]["responses"]["200"]["content"][
            "application/json"
        ]["schema"] if method == "get" and path != "/health/ready" else None
        if response_schema is None:
            operation = paths[path][method]
            success_code = operation["responses"].get("201") or operation["responses"].get("200")
            response_schema = success_code["content"]["application/json"]["schema"]
        assert response_schema["$ref"].endswith(f"/{schema_name}")


def test_openapi_protects_business_routes_and_leaves_public_routes_public():
    schema = app.openapi()
    paths = schema["paths"]

    assert "security" not in paths["/"]["get"]
    assert "security" not in paths["/health/live"]["get"]
    assert "security" not in paths["/auth/register"]["post"]
    assert "security" not in paths["/auth/login"]["post"]

    protected_operations = [
        paths["/businesses"]["post"],
        paths["/businesses"]["get"],
        paths["/businesses/{business_id}"]["get"],
        paths["/businesses/{business_id}/transactions"]["post"],
        paths["/businesses/{business_id}/transactions"]["get"],
        paths["/businesses/{business_id}/summary"]["get"],
        paths["/businesses/{business_id}/category-summary"]["get"],
        paths["/businesses/{business_id}/monthly-summary"]["get"],
    ]
    for operation in protected_operations:
        assert {"HTTPBearer": []} in operation["security"]
    assert schema["components"]["securitySchemes"]["HTTPBearer"]["scheme"] == "bearer"


def test_openapi_documents_standard_success_and_expected_error_codes():
    paths = app.openapi()["paths"]

    assert "201" in paths["/auth/register"]["post"]["responses"]
    assert "200" in paths["/auth/login"]["post"]["responses"]
    assert "201" in paths["/businesses"]["post"]["responses"]
    assert "200" in paths["/businesses"]["get"]["responses"]
    assert "200" in paths["/businesses/{business_id}"]["get"]["responses"]
    assert "201" in paths["/businesses/{business_id}/transactions"]["post"]["responses"]
    assert "200" in paths["/businesses/{business_id}/transactions"]["get"]["responses"]
    assert "401" in paths["/businesses"]["post"]["responses"]
    assert "404" in paths["/businesses/{business_id}/summary"]["get"]["responses"]
    assert "429" in paths["/auth/login"]["post"]["responses"]
    assert "413" in paths["/businesses"]["post"]["responses"]


def test_openapi_documents_transaction_pagination_constraints_and_schema():
    schema = app.openapi()
    operation = schema["paths"]["/businesses/{business_id}/transactions"]["get"]
    parameters = {parameter["name"]: parameter for parameter in operation["parameters"]}

    assert parameters["page"]["schema"]["default"] == 1
    assert parameters["page"]["schema"]["minimum"] == 1
    assert parameters["page_size"]["schema"]["default"] == 20
    assert parameters["page_size"]["schema"]["minimum"] == 1
    assert parameters["page_size"]["schema"]["maximum"] == 100
    assert operation["responses"]["200"]["content"]["application/json"]["schema"][
        "$ref"
    ].endswith("/PaginatedResponse_TransactionResponse_")


def test_openapi_error_responses_use_documented_error_schema():
    schema = app.openapi()
    for path, method, code, schema_name in [
        ("/auth/register", "post", "409", "ErrorResponse"),
        ("/auth/login", "post", "401", "ErrorResponse"),
        ("/auth/login", "post", "429", "ErrorResponse"),
        ("/businesses/{business_id}", "get", "404", "ErrorResponse"),
        ("/health/ready", "get", "503", "ReadinessResponse"),
    ]:
        error_schema = schema["paths"][path][method]["responses"][code]["content"][
            "application/json"
        ]["schema"]
        assert error_schema["$ref"].endswith(f"/{schema_name}")


def test_openapi_financial_fields_are_strings_with_four_decimal_examples():
    schema = app.openapi()
    components = schema["components"]["schemas"]
    transaction_amount = components["TransactionResponse"]["properties"]["amount"]
    summary_amount = components["BusinessSummaryResponse"]["properties"]["total_income"]

    assert transaction_amount["type"] == "string"
    assert summary_amount["type"] == "string"
    assert TransactionResponse.model_validate(
        {
            "id": 1,
            "business_id": 1,
            "transaction_date": "2026-12-01",
            "description": "Sale",
            "amount": "1000.0000",
            "transaction_type": "income",
            "category": None,
            "created_at": "2026-12-01T00:00:00Z",
        }
    ).model_dump(mode="json")["amount"] == "1000.0000"
