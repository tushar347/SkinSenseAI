"""Seed clearly labeled development-only data.

This script creates four accounts with a known password and a small sample
catalog. Both are useful in development and dangerous anywhere else, so `seed()`
refuses to run unless ``APP_ENV=development``. The password may be overridden with
``DEV_SEED_PASSWORD`` so a shared development machine does not have to rely on
the shipped constant.
"""

from sqlalchemy import select

from backend.app.auth import assign_role, hash_password
from backend.app.core.config import get_settings
from backend.app.db.models import Brand, Ingredient, IngredientAlias, IngredientRule, Product, ProductCategory, ProductIngredient, User
from backend.app.db.session import SessionLocal


# SAMPLE / FAKE credential. Development only; see the guard in `seed()`.
DEVELOPMENT_PASSWORD = "SkinSense-Dev-Only-2026!"
DEVELOPMENT_USERS = {
    "admin@skinsense.local": "ADMIN",
    "user@skinsense.local": "USER",
    "seller@skinsense.local": "SELLER",
    "researcher@skinsense.local": "RESEARCHER",
}


def get_or_create(db, model, **values):
    instance = db.scalar(select(model).filter_by(**values))
    if instance is None:
        instance = model(**values)
        db.add(instance)
        db.flush()
    return instance


def seed() -> None:
    settings = get_settings()
    if not settings.is_development:
        raise RuntimeError(
            "Refusing to seed development accounts outside development. "
            "Set APP_ENV=development, or use a real provisioning path."
        )
    password = settings.dev_seed_password or DEVELOPMENT_PASSWORD
    with SessionLocal() as db:
        for email, role in DEVELOPMENT_USERS.items():
            user = db.scalar(select(User).where(User.email == email))
            if user is None:
                user = User(email=email, password_hash=hash_password(password))
                db.add(user)
                db.flush()
            assign_role(db, user, role)

        cleanser = get_or_create(db, ProductCategory, name="Cleanser")
        moisturizer = get_or_create(db, ProductCategory, name="Moisturizer")
        sunscreen = get_or_create(db, ProductCategory, name="Sun protection")
        brand = get_or_create(db, Brand, name="SkinSense Development Lab")
        glycerin = get_or_create(db, Ingredient, name="Glycerin", usage_notes="Common humectant; product-specific formulation and tolerance vary.")
        panthenol = get_or_create(db, Ingredient, name="Panthenol", usage_notes="Common cosmetic conditioning ingredient; avoid treating this note as a medical claim.")
        zinc = get_or_create(db, Ingredient, name="Zinc oxide", usage_notes="Common sunscreen ingredient; protection depends on the complete tested formulation.")
        get_or_create(db, IngredientAlias, ingredient_id=glycerin.id, alias="glycerol")
        get_or_create(db, IngredientAlias, ingredient_id=zinc.id, alias="zinc oxide sunscreen")
        get_or_create(db, IngredientRule, ingredient_a_id=glycerin.id, ingredient_b_id=panthenol.id, rule_code="NO_CONFLICT", notes="Demonstration compatibility rule; not medical evidence.")
        products = [
            ("Gentle Daily Cleanser", cleanser, "CLEANSER", 650.0, [glycerin]),
            ("Barrier Comfort Moisturizer", moisturizer, "MOISTURIZER", 900.0, [glycerin, panthenol]),
            ("Daily Mineral Sunscreen", sunscreen, "SUN_PROTECTION", 1200.0, [zinc]),
        ]
        for name, category, role, price, ingredients in products:
            product = get_or_create(db, Product, name=name, brand_id=brand.id, category_id=category.id, routine_role=role, price=price, verified=True)
            for ingredient in ingredients:
                get_or_create(db, ProductIngredient, product_id=product.id, ingredient_id=ingredient.id)
        db.commit()
    print("Seeded DEVELOPMENT ONLY data.")
    print("Development password for all seeded accounts: set by DEV_SEED_PASSWORD, or the shipped default.")


if __name__ == "__main__":
    seed()