"""Request / response schemas."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

USERNAME = r"^[a-zA-Z0-9_.-]{3,64}$"


class LoginIn(BaseModel):
    username: str = Field(pattern=USERNAME)
    password: str = Field(min_length=1, max_length=72)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    role: str
    is_active: bool


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class UserCreate(BaseModel):
    username: str = Field(pattern=USERNAME)
    password: str = Field(min_length=10, max_length=72)
    role: str = Field(pattern=r"^(admin|analyst)$")


class UserUpdate(BaseModel):
    is_active: bool | None = None
    role: str | None = Field(default=None, pattern=r"^(admin|analyst)$")


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    started_at: datetime
    finished_at: datetime | None
    status: str
    triggered_by: str
    n_transactions: int
    n_merchant_days: int
    n_anomaly_days: int
    n_episodes: int
    monitoring_start: str | None
    dataset: str
    message: str
