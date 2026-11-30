from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Float, Integer, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, mapped_column, sessionmaker


DATABASE_URL = "sqlite:///./khatabridge.db"
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine)


class Base(DeclarativeBase):
    pass


class Business(Base):
    __tablename__ = "businesses"

    id = mapped_column(Integer, primary_key=True, index=True)
    business_name = mapped_column(String, nullable=False)
    owner_name = mapped_column(String, nullable=False)
    business_type = mapped_column(String, nullable=False)
    monthly_revenue = mapped_column(Float, nullable=False)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="KhataBridge API", lifespan=lifespan)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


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
def create_business(profile: BusinessProfile, db: Session = Depends(get_db)):
    business = Business(**profile.model_dump())
    db.add(business)
    db.commit()
    db.refresh(business)
    return {"message": "Business profile received", "business": business_to_dict(business)}


@app.get("/businesses/{business_id}")
def get_business(business_id: int, db: Session = Depends(get_db)):
    business = db.get(Business, business_id)
    if business is None:
        raise HTTPException(status_code=404, detail="Business not found")
    return {"business": business_to_dict(business)}


def business_to_dict(business: Business):
    return {
        "id": business.id,
        "business_name": business.business_name,
        "owner_name": business.owner_name,
        "business_type": business.business_type,
        "monthly_revenue": business.monthly_revenue,
    }
