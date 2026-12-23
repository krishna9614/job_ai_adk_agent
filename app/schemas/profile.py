import uuid
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    HttpUrl,
    StringConstraints,
    TypeAdapter,
    model_validator,
)

_http_url = TypeAdapter(HttpUrl)


def _validate_url(value: str | None) -> str | None:
    return str(_http_url.validate_python(value)) if value is not None else None


def _upper(value: str | None) -> str | None:
    return value.upper() if value is not None else None


def _has_letter(value: str | None) -> str | None:
    if value and not any(ch.isalpha() for ch in value):
        raise ValueError("Name must contain letters")
    return value


def join_name(*parts: str | None) -> str:
    """The display name: the saved name parts joined, e.g. first + last -> 'Pragna Murkiker'."""
    return " ".join(part for part in parts if part)


Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100), AfterValidator(_has_letter)
]
OptName = Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=100)]
OptPersonName = Annotated[OptName, AfterValidator(_has_letter)]
Url = Annotated[
    str | None,
    StringConstraints(strip_whitespace=True, max_length=2048),
    AfterValidator(_validate_url),
]
CountryCode = Annotated[
    str | None,
    StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z]{2}$"),
    AfterValidator(_upper),
]


CareerGap = Literal["none", "under_6_months", "6_to_12_months", "over_1_year"]
WorkAuthorizationStatus = Literal["citizen", "permanent_resident", "work_visa", "student_visa", "other"]


class _ProfileFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    middle_name: OptName = None
    last_name: OptPersonName = None
    preferred_name: OptName = None
    phone_country_code: Annotated[
        str | None, StringConstraints(strip_whitespace=True, pattern=r"^\+?[0-9]{1,7}$")
    ] = None
    phone_number: Annotated[
        str | None, StringConstraints(strip_whitespace=True, pattern=r"^[0-9 ()\-.]{4,30}$")
    ] = None
    city: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=120)] = None
    state_province: Annotated[
        str | None, StringConstraints(strip_whitespace=True, max_length=120)
    ] = None
    country_code: CountryCode = Field(None, description="ISO 3166-1 alpha-2, e.g. US")
    professional_headline: Annotated[
        str | None, StringConstraints(strip_whitespace=True, max_length=250)
    ] = None
    professional_summary: Annotated[
        str | None, StringConstraints(strip_whitespace=True, max_length=5000)
    ] = None
    linkedin_url: Url = None
    github_url: Url = None
    portfolio_url: Url = None
    total_experience_years: Annotated[float | None, Field(ge=0, le=60)] = None
    career_gap: CareerGap | None = None
    work_authorization_status: WorkAuthorizationStatus | None = None
    work_authorization_country: CountryCode = None


class ProfileCreate(_ProfileFields):
    first_name: Name


class ProfileUpdate(_ProfileFields):
    """Partial update: only fields present in the request body are changed."""

    first_name: Name | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Provide at least one field to update")
        if "first_name" in self.model_fields_set and self.first_name is None:
            raise ValueError("first_name cannot be null")
        return self


class ProfileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: uuid.UUID
    first_name: str
    middle_name: str | None
    last_name: str | None
    preferred_name: str | None
    phone_country_code: str | None
    phone_number: str | None
    city: str | None
    state_province: str | None
    country_code: str | None
    professional_headline: str | None
    professional_summary: str | None
    linkedin_url: str | None
    github_url: str | None
    portfolio_url: str | None
    total_experience_years: float | None
    career_gap: str | None
    work_authorization_status: str | None
    work_authorization_country: str | None
    # The storage path stays server-side; clients fetch the photo from GET /users/me/profile/photo.
    profile_photo_path: str | None = Field(None, exclude=True)
    created_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def full_name(self) -> str:
        return join_name(self.first_name, self.middle_name, self.last_name)

    @computed_field
    @property
    def has_profile_photo(self) -> bool:
        return self.profile_photo_path is not None
