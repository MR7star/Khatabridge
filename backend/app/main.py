from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict, Field

app = FastAPI(title="KhataBridge API")


class BusinessProfile(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    business_name: str = Field(min_length=1)
    owner_name: str = Field(min_length=1)
    business_type: str = Field(min_length=1)
    monthly_revenue: float = Field(ge=0)


@app.get("/")
def root():
    return {"message": "Welcome to KhataBridge"}


@app.get("/health")
def health_check():
    return {"status": "healthy"}


@app.post("/businesses")
def create_business(profile: BusinessProfile):
    return {"message": "Business profile received", "business": profile}
