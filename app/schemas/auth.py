import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, EmailStr, Field, StringConstraints, model_validator

from app.schemas.user import UserRead

PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 72  # bcrypt limit used by Supabase Auth
_PASSWORD_RULES = (
    (re.compile(r"[A-Z]"), "one uppercase letter (A-Z)"),
    (re.compile(r"[a-z]"), "one lowercase letter (a-z)"),
    (re.compile(r"[0-9]"), "one number (0-9)"),
    (re.compile(r"[^A-Za-z0-9]"), "one special character"),
)


def _strong_password(value: str) -> str:
    missing = [label for pattern, label in _PASSWORD_RULES if not pattern.search(value)]
    if missing:
        raise ValueError("Password must contain at least " + ", ".join(missing))
    return value


StrongPassword = Annotated[
    str,
    Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH),
    AfterValidator(_strong_password),
]

_NAME_PART_MAX = 100  # jobai.user_profiles name columns are VARCHAR(100)


def _full_name(value: str) -> str:
    name = " ".join(value.split())
    if not any(ch.isalpha() for ch in name):
        raise ValueError("Full name must contain letters")
    if any(len(part or "") > _NAME_PART_MAX for part in split_full_name(name)):
        raise ValueError(f"First and last name must each be at most {_NAME_PART_MAX} characters")
    return name


FullName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200), AfterValidator(_full_name)
]


def split_full_name(name: str) -> tuple[str, str | None, str | None]:
    """'Mary Ann van Dyke' -> ('Mary Ann van', None, 'Dyke'): the last word is the last name and the
    rest the first name, so first + last gives back the full name. A single word is a first name."""
    parts = name.split()
    if len(parts) == 1:
        return parts[0], None, None
    return " ".join(parts[:-1]), None, parts[-1]


TokenHash = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]


class SignupRequest(BaseModel):
    full_name: FullName
    email: EmailStr
    password: StrongPassword


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=512)


class EmailRequest(BaseModel):
    email: EmailStr


class ConfirmEmailRequest(BaseModel):
    token_hash: TokenHash
    type: Literal["signup", "email", "email_change"]


class RecoveryRequest(BaseModel):
    """Either the `token_hash` of a custom-template link, or the `?code=` of a default (PKCE) link
    plus the `recovery_state` returned by POST /auth/password/forgot."""

    token_hash: TokenHash | None = None
    code: TokenHash | None = None
    recovery_state: Annotated[str, StringConstraints(max_length=1024)] | None = None

    @model_validator(mode="after")
    def _one_link_kind(self) -> "RecoveryRequest":
        if (self.token_hash is None) == (self.code is None):
            raise ValueError("Provide either token_hash or code")
        return self


class PasswordResetRequest(BaseModel):
    password: StrongPassword


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"
    expires_in: int | None = None


class SignupResponse(BaseModel):
    user: UserRead
    session: TokenResponse | None = Field(
        None, description="Null when Supabase requires email confirmation before login."
    )
    email_confirmation_required: bool


class LoginResponse(BaseModel):
    user: UserRead
    session: TokenResponse


class ConfirmEmailResponse(BaseModel):
    user: UserRead | None
    session: TokenResponse | None = Field(
        None, description="Null while an email change still awaits confirmation from the other address."
    )
    confirmation_pending: bool


class RecoveryResponse(BaseModel):
    # Opaque, encrypted ticket for POST /auth/password/reset; not a Supabase token.
    recovery_token: str
    expires_in: int


class MessageResponse(BaseModel):
    detail: str


class ForgotPasswordResponse(MessageResponse):
    # Sealed PKCE verifier; keep it (HttpOnly) and send it back with the link's ?code=.
    recovery_state: str
