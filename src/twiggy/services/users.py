"""Accounts, profiles and bearer tokens."""
from __future__ import annotations

import unicodedata

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..errors import Conflict, NotFound, Unauthorized, ValidationFailed
from ..models import AuthToken, Profile, User, utcnow
from ..safety import normalize_allergens, normalize_diet
from ..schemas import EvalTokenIn, ProfileIn, ProfileOut, ProfilePatch
from ..security import hash_password, hash_token, new_token, verify_password
from ..seed import city_centroid, known_cities

_DUMMY_HASH = hash_password("not-a-real-password")  # equalises login timing for unknown emails


EVAL_NAME = "Eval user"  # placeholder for test accounts, never used to greet anyone


def first_name(full: str | None) -> str:
    """What to call the user: the first word, letters only. It also goes into the model's prompt, so a
    "name" cannot smuggle in a sentence or formatting."""
    if not full or full == EVAL_NAME:
        return ""
    word = full.split()[0] if full.split() else ""
    word = "".join(c for c in word if unicodedata.category(c)[0] in "LM" or c in "'’-").strip("'’-")[:30]
    return word[:1].upper() + word[1:] if word.islower() else word


def _resolve_city(session: Session, city: str) -> tuple[str, tuple[float, float]]:
    cities = {c.lower(): c for c in known_cities(session)}
    canonical = cities.get(city.strip().lower())
    if not canonical:
        raise ValidationFailed(f"We do not deliver in '{city}'. Available: {', '.join(sorted(cities.values()))}")
    centroid = city_centroid(session, canonical)
    assert centroid is not None
    return canonical, centroid


def _clean(profile_in: ProfileIn | ProfilePatch, field: str, value):
    try:
        if field == "allergens":
            return normalize_allergens(value)
        if field == "diet":
            return normalize_diet(value)
    except ValueError as e:
        raise ValidationFailed(str(e)) from e
    return value


def create_user(
    session: Session, profile_in: ProfileIn, *, email: str | None = None, password: str | None = None, is_eval=False
) -> User:
    city, (clat, clng) = _resolve_city(session, profile_in.city)
    user = User(
        email=email.lower() if email else None,
        password_hash=hash_password(password) if password else None,
        is_eval=is_eval,
    )
    user.profile = Profile(
        name=profile_in.name,
        diet=_clean(profile_in, "diet", profile_in.diet),
        allergens=_clean(profile_in, "allergens", profile_in.allergens),
        budget=profile_in.budget,
        city=city,
        address_text=profile_in.address_text or f"Central {city}",
        lat=profile_in.lat if profile_in.lat is not None else clat,
        lng=profile_in.lng if profile_in.lng is not None else clng,
    )
    session.add(user)
    try:
        session.flush()
    except IntegrityError as e:
        session.rollback()
        raise Conflict("An account with this email already exists", code="EMAIL_TAKEN") from e
    return user


def create_eval_user(session: Session, body: EvalTokenIn) -> tuple[User, str]:
    """Contract endpoint: fresh user from {diet, allergens, city, budget} + a bearer token usable on /mcp."""
    user = create_user(
        session,
        ProfileIn(diet=body.diet, allergens=body.allergens, city=body.city, budget=body.budget, name=EVAL_NAME),
        is_eval=True,
    )
    return user, issue_token(session, user, "eval")


def issue_token(session: Session, user: User, kind: str = "session") -> str:
    s = get_settings()
    ttl = s.eval_token_ttl_hours if kind == "eval" else s.session_token_ttl_hours
    raw = new_token()
    session.add(AuthToken(token_hash=hash_token(raw), user_id=user.id, kind=kind, expires_at=utcnow() + timedelta(hours=ttl)))
    session.flush()
    return raw


def authenticate_token(session: Session, raw: str | None) -> User:
    if not raw:
        raise Unauthorized("Missing bearer token")
    tok = session.get(AuthToken, hash_token(raw))
    if tok is None or tok.expires_at <= utcnow():
        raise Unauthorized("Invalid or expired token")
    user = session.get(User, tok.user_id)
    if user is None:
        raise Unauthorized("Invalid or expired token")
    return user


def login(session: Session, email: str, password: str) -> tuple[User, str]:
    user = session.scalar(select(User).where(User.email == email.strip().lower()))
    ok = verify_password(password, user.password_hash if user else _DUMMY_HASH)
    if not user or not ok:
        raise Unauthorized("Incorrect email or password", code="BAD_CREDENTIALS")
    return user, issue_token(session, user)


def update_profile(session: Session, user: User, patch: ProfilePatch) -> User:
    p = user.profile
    data = patch.model_dump(exclude_unset=True)
    if "city" in data and data["city"] is not None:
        city, (clat, clng) = _resolve_city(session, data["city"])
        p.city = city
        if "lat" not in data and "lng" not in data:
            p.lat, p.lng = clat, clng  # moving city without coordinates: re-centre
    for field in ("name", "address_text", "budget", "lat", "lng"):
        if field in data and (data[field] is not None or field == "budget"):
            setattr(p, field, data[field])
    if data.get("diet") is not None:
        p.diet = _clean(patch, "diet", data["diet"])
    if data.get("allergens") is not None:
        p.allergens = _clean(patch, "allergens", data["allergens"])
    session.flush()
    return user


def get_user(session: Session, user_id: str) -> User:
    user = session.get(User, user_id)
    if not user:
        raise NotFound("User not found")
    return user


def profile_out(user: User) -> ProfileOut:
    p = user.profile
    return ProfileOut(
        name=p.name, first_name=first_name(p.name), diet=p.diet, allergens=list(p.allergens or []), budget=p.budget, city=p.city,
        address_text=p.address_text, lat=p.lat, lng=p.lng,
    )
