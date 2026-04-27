from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi.testclient import TestClient

from mealie.schema.household.group_shopping_list import (
    ShoppingListAddRecipeParamsBulk,
    ShoppingListOut,
    ShoppingListSave,
)
from mealie.schema.meal_plan.new_meal import CreatePlanEntry
from mealie.schema.recipe.recipe import Recipe
from mealie.schema.recipe.recipe_ingredient import RecipeIngredient
from tests import utils
from tests.utils import api_routes
from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser


def create_recipe_with_ingredients(unique_user: TestUser, ingredient_count: int = 3, base_quantity: float = 1.0):
    database = unique_user.repos
    ingredients = [
        RecipeIngredient(quantity=base_quantity, note=f"Ingredient {i+1}") for i in range(ingredient_count)
    ]
    recipe = Recipe(
        user_id=unique_user.user_id,
        group_id=UUID(unique_user.group_id),
        name=random_string(10),
        recipe_ingredient=ingredients,
    )
    return database.recipes.create(recipe)


def create_mealplan_with_scale(
    api_client: TestClient,
    unique_user: TestUser,
    recipe_id: str,
    scale: float,
    days_offset: int = 0,
):
    plan_date = datetime.now(UTC).date() + timedelta(days=days_offset)
    new_plan = CreatePlanEntry(
        date=plan_date,
        entry_type="dinner",
        recipe_id=UUID(recipe_id),
        scale=scale,
    ).model_dump(by_alias=True)
    new_plan["date"] = plan_date.strftime("%Y-%m-%d")
    new_plan["recipeId"] = str(recipe_id)

    response = api_client.post(api_routes.households_mealplans, json=new_plan, headers=unique_user.token)
    assert response.status_code == 201, f"Failed to create mealplan: {response.json()}"
    return response.json()


def create_shopping_list(unique_user: TestUser, name: str | None = None):
    database = unique_user.repos
    return database.group_shopping_lists.create(
        ShoppingListSave(
            name=name or random_string(10),
            group_id=unique_user.group_id,
            user_id=unique_user.user_id,
        ),
    )


def add_recipes_to_shopping_list(
    api_client: TestClient,
    unique_user: TestUser,
    shopping_list_id: int,
    recipes_with_scales: list[dict],
):
    recipe_data: list[dict] = []
    recipe_section_map: dict[str, dict] = {}

    for recipe in recipes_with_scales:
        if not recipe.get("slug"):
            continue

        if recipe["slug"] in recipe_section_map:
            existing_section = recipe_section_map[recipe["slug"]]
            existing_section["recipeScale"] += recipe.get("scale", 1)
            continue

        recipe_section_map[recipe["slug"]] = {
            "recipeId": recipe["id"],
            "recipeScale": recipe.get("scale", 1),
            "recipeIngredients": recipe.get("recipeIngredient", []),
        }

    for section in recipe_section_map.values():
        recipe_data.append(
            {
                "recipeId": section["recipeId"],
                "recipeIncrementQuantity": section["recipeScale"],
                "recipeIngredients": section["recipeIngredients"],
            }
        )

    response = api_client.post(
        api_routes.households_shopping_lists_item_id_recipe(shopping_list_id),
        json=utils.jsonify(recipe_data),
        headers=unique_user.token,
    )
    assert response.status_code == 200, f"Failed to add recipes to shopping list: {response.json()}"
    return response.json()


def get_shopping_list(api_client: TestClient, unique_user: TestUser, shopping_list_id: int):
    response = api_client.get(
        api_routes.households_shopping_lists_item_id(shopping_list_id),
        headers=unique_user.token,
    )
    assert response.status_code == 200
    return response.json()


class TestMealplanScaleToShoppingList:
    def test_single_recipe_with_scale(
        self,
        api_client: TestClient,
        unique_user: TestUser,
    ):
        print("\n" + "=" * 60)
        print("TEST: Single Recipe with Scale = 2.5")
        print("=" * 60)

        base_quantity = 2.0
        test_scale = 2.5
        expected_multiplier = test_scale

        recipe = create_recipe_with_ingredients(unique_user, ingredient_count=3, base_quantity=base_quantity)
        print(f"  - Created recipe: {recipe.name}")
        print(f"  - Base ingredient quantity: {base_quantity}")
        print(f"  - Test scale: {test_scale}")
        print(f"  - Expected multiplier: {expected_multiplier}")

        mealplan = create_mealplan_with_scale(api_client, unique_user, str(recipe.id), scale=test_scale)
        print(f"  - Created mealplan with scale={mealplan.get('scale')}")
        assert mealplan.get("scale") == test_scale, f"Mealplan scale should be {test_scale}, got {mealplan.get('scale')}"

        shopping_list = create_shopping_list(unique_user)
        print(f"  - Created shopping list: {shopping_list.name}")

        recipes_with_scales = [
            {
                "id": str(recipe.id),
                "slug": recipe.slug,
                "name": recipe.name,
                "scale": mealplan.get("scale", 1),
                "recipeIngredient": [ing.model_dump() for ing in recipe.recipe_ingredient],
            }
        ]

        print(f"  - Adding recipes to shopping list with scale={mealplan.get('scale')}...")
        add_recipes_to_shopping_list(api_client, unique_user, shopping_list.id, recipes_with_scales)

        shopping_list_data = get_shopping_list(api_client, unique_user, shopping_list.id)

        print(f"\n  --- Results ---")
        print(f"  - List items count: {len(shopping_list_data['listItems'])}")
        print(f"  - Recipe references count: {len(shopping_list_data['recipeReferences'])}")

        assert len(shopping_list_data["listItems"]) == 3, f"Expected 3 items, got {len(shopping_list_data['listItems'])}"
        assert len(shopping_list_data["recipeReferences"]) == 1, f"Expected 1 recipe reference, got {len(shopping_list_data['recipeReferences'])}"

        for item in shopping_list_data["listItems"]:
            expected_quantity = base_quantity * expected_multiplier
            print(f"  - Item '{item['note']}': quantity={item['quantity']} (expected: {expected_quantity})")
            assert item["quantity"] == expected_quantity, f"Expected quantity {expected_quantity}, got {item['quantity']}"

            for ref in item["recipeReferences"]:
                print(f"    - Recipe reference: scale={ref['recipeScale']}, quantity={ref['recipeQuantity']}")
                assert ref["recipeScale"] == expected_multiplier, f"Expected recipeScale {expected_multiplier}, got {ref['recipeScale']}"

        print("\n  ✓ Test PASSED: Single recipe with scale works correctly!")

    def test_default_scale(
        self,
        api_client: TestClient,
        unique_user: TestUser,
    ):
        print("\n" + "=" * 60)
        print("TEST: Default Scale (scale = 1)")
        print("=" * 60)

        base_quantity = 3.0
        expected_multiplier = 1.0

        recipe = create_recipe_with_ingredients(unique_user, ingredient_count=2, base_quantity=base_quantity)
        print(f"  - Created recipe: {recipe.name}")
        print(f"  - Base ingredient quantity: {base_quantity}")
        print(f"  - Expected default scale: {expected_multiplier}")

        mealplan = create_mealplan_with_scale(api_client, unique_user, str(recipe.id), scale=1.0)
        print(f"  - Created mealplan with scale={mealplan.get('scale')}")
        assert mealplan.get("scale") == 1.0, f"Mealplan scale should be 1.0, got {mealplan.get('scale')}"

        shopping_list = create_shopping_list(unique_user)
        print(f"  - Created shopping list: {shopping_list.name}")

        recipes_with_scales = [
            {
                "id": str(recipe.id),
                "slug": recipe.slug,
                "name": recipe.name,
                "scale": mealplan.get("scale", 1),
                "recipeIngredient": [ing.model_dump() for ing in recipe.recipe_ingredient],
            }
        ]

        print(f"  - Adding recipes to shopping list with default scale...")
        add_recipes_to_shopping_list(api_client, unique_user, shopping_list.id, recipes_with_scales)

        shopping_list_data = get_shopping_list(api_client, unique_user, shopping_list.id)

        print(f"\n  --- Results ---")
        print(f"  - List items count: {len(shopping_list_data['listItems'])}")

        for item in shopping_list_data["listItems"]:
            expected_quantity = base_quantity * expected_multiplier
            print(f"  - Item '{item['note']}': quantity={item['quantity']} (expected: {expected_quantity})")
            assert item["quantity"] == expected_quantity, f"Expected quantity {expected_quantity}, got {item['quantity']}"

        print("\n  ✓ Test PASSED: Default scale (1) works correctly!")

    def test_duplicate_recipe_same_day_scale_accumulation(
        self,
        api_client: TestClient,
        unique_user: TestUser,
    ):
        print("\n" + "=" * 60)
        print("TEST: Duplicate Recipe Same Day - Scale Accumulation")
        print("=" * 60)

        base_quantity = 1.0
        scale_1 = 2.0
        scale_2 = 3.0
        expected_total_scale = scale_1 + scale_2

        recipe = create_recipe_with_ingredients(unique_user, ingredient_count=2, base_quantity=base_quantity)
        print(f"  - Created recipe: {recipe.name}")
        print(f"  - Base ingredient quantity: {base_quantity}")
        print(f"  - First mealplan scale: {scale_1}")
        print(f"  - Second mealplan scale: {scale_2}")
        print(f"  - Expected total scale: {expected_total_scale}")

        mealplan1 = create_mealplan_with_scale(api_client, unique_user, str(recipe.id), scale=scale_1, days_offset=0)
        mealplan2 = create_mealplan_with_scale(api_client, unique_user, str(recipe.id), scale=scale_2, days_offset=0)
        print(f"  - Created mealplan 1 with scale={mealplan1.get('scale')}")
        print(f"  - Created mealplan 2 with scale={mealplan2.get('scale')}")

        shopping_list = create_shopping_list(unique_user)
        print(f"  - Created shopping list: {shopping_list.name}")

        recipes_with_scales = [
            {
                "id": str(recipe.id),
                "slug": recipe.slug,
                "name": recipe.name,
                "scale": mealplan1.get("scale", 1),
                "recipeIngredient": [ing.model_dump() for ing in recipe.recipe_ingredient],
            },
            {
                "id": str(recipe.id),
                "slug": recipe.slug,
                "name": recipe.name,
                "scale": mealplan2.get("scale", 1),
                "recipeIngredient": [ing.model_dump() for ing in recipe.recipe_ingredient],
            },
        ]

        print(f"  - Adding both mealplans to shopping list (same recipe, scales should accumulate)...")
        add_recipes_to_shopping_list(api_client, unique_user, shopping_list.id, recipes_with_scales)

        shopping_list_data = get_shopping_list(api_client, unique_user, shopping_list.id)

        print(f"\n  --- Results ---")
        print(f"  - List items count: {len(shopping_list_data['listItems'])}")
        print(f"  - Recipe references count: {len(shopping_list_data['recipeReferences'])}")

        assert len(shopping_list_data["listItems"]) == 2, f"Expected 2 items (ingredients merged), got {len(shopping_list_data['listItems'])}"
        assert len(shopping_list_data["recipeReferences"]) == 1, f"Expected 1 recipe reference, got {len(shopping_list_data['recipeReferences'])}"

        for item in shopping_list_data["listItems"]:
            expected_quantity = base_quantity * expected_total_scale
            print(f"  - Item '{item['note']}': quantity={item['quantity']} (expected: {expected_quantity})")
            assert item["quantity"] == expected_quantity, f"Expected quantity {expected_quantity}, got {item['quantity']}"

            for ref in item["recipeReferences"]:
                print(f"    - Recipe reference: scale={ref['recipeScale']} (expected: {expected_total_scale})")
                assert ref["recipeScale"] == expected_total_scale, f"Expected recipeScale {expected_total_scale}, got {ref['recipeScale']}"

        print("\n  ✓ Test PASSED: Duplicate recipe scales accumulate correctly!")

    def test_recipe_multiple_days_scale_accumulation(
        self,
        api_client: TestClient,
        unique_user: TestUser,
    ):
        print("\n" + "=" * 60)
        print("TEST: Recipe Multiple Days - Scale Accumulation")
        print("=" * 60)

        base_quantity = 2.0
        scale_day1 = 1.5
        scale_day2 = 2.5
        scale_day3 = 1.0
        expected_total_scale = scale_day1 + scale_day2 + scale_day3

        recipe = create_recipe_with_ingredients(unique_user, ingredient_count=2, base_quantity=base_quantity)
        print(f"  - Created recipe: {recipe.name}")
        print(f"  - Base ingredient quantity: {base_quantity}")
        print(f"  - Day 1 scale: {scale_day1}")
        print(f"  - Day 2 scale: {scale_day2}")
        print(f"  - Day 3 scale: {scale_day3}")
        print(f"  - Expected total scale: {expected_total_scale}")

        mealplan1 = create_mealplan_with_scale(api_client, unique_user, str(recipe.id), scale=scale_day1, days_offset=0)
        mealplan2 = create_mealplan_with_scale(api_client, unique_user, str(recipe.id), scale=scale_day2, days_offset=1)
        mealplan3 = create_mealplan_with_scale(api_client, unique_user, str(recipe.id), scale=scale_day3, days_offset=2)
        print(f"  - Created mealplan Day 1 with scale={mealplan1.get('scale')}")
        print(f"  - Created mealplan Day 2 with scale={mealplan2.get('scale')}")
        print(f"  - Created mealplan Day 3 with scale={mealplan3.get('scale')}")

        shopping_list = create_shopping_list(unique_user)
        print(f"  - Created shopping list: {shopping_list.name}")

        recipes_with_scales = [
            {
                "id": str(recipe.id),
                "slug": recipe.slug,
                "name": recipe.name,
                "scale": mealplan1.get("scale", 1),
                "recipeIngredient": [ing.model_dump() for ing in recipe.recipe_ingredient],
            },
            {
                "id": str(recipe.id),
                "slug": recipe.slug,
                "name": recipe.name,
                "scale": mealplan2.get("scale", 1),
                "recipeIngredient": [ing.model_dump() for ing in recipe.recipe_ingredient],
            },
            {
                "id": str(recipe.id),
                "slug": recipe.slug,
                "name": recipe.name,
                "scale": mealplan3.get("scale", 1),
                "recipeIngredient": [ing.model_dump() for ing in recipe.recipe_ingredient],
            },
        ]

        print(f"  - Adding all 3 days' mealplans to shopping list...")
        add_recipes_to_shopping_list(api_client, unique_user, shopping_list.id, recipes_with_scales)

        shopping_list_data = get_shopping_list(api_client, unique_user, shopping_list.id)

        print(f"\n  --- Results ---")
        print(f"  - List items count: {len(shopping_list_data['listItems'])}")
        print(f"  - Recipe references count: {len(shopping_list_data['recipeReferences'])}")

        assert len(shopping_list_data["listItems"]) == 2, f"Expected 2 items (ingredients merged), got {len(shopping_list_data['listItems'])}"
        assert len(shopping_list_data["recipeReferences"]) == 1, f"Expected 1 recipe reference, got {len(shopping_list_data['recipeReferences'])}"

        for item in shopping_list_data["listItems"]:
            expected_quantity = base_quantity * expected_total_scale
            print(f"  - Item '{item['note']}': quantity={item['quantity']} (expected: {expected_quantity})")
            assert item["quantity"] == expected_quantity, f"Expected quantity {expected_quantity}, got {item['quantity']}"

            for ref in item["recipeReferences"]:
                print(f"    - Recipe reference: scale={ref['recipeScale']} (expected: {expected_total_scale})")
                assert ref["recipeScale"] == expected_total_scale, f"Expected recipeScale {expected_total_scale}, got {ref['recipeScale']}"

        print("\n  ✓ Test PASSED: Multiple days' recipe scales accumulate correctly!")

    def test_mealplan_scale_persistence(
        self,
        api_client: TestClient,
        unique_user: TestUser,
    ):
        print("\n" + "=" * 60)
        print("TEST: Mealplan Scale Persistence (Create, Read, Update)")
        print("=" * 60)

        recipe = create_recipe_with_ingredients(unique_user, ingredient_count=1, base_quantity=1.0)
        print(f"  - Created recipe: {recipe.name}")

        initial_scale = 3.0
        updated_scale = 5.0

        mealplan = create_mealplan_with_scale(api_client, unique_user, str(recipe.id), scale=initial_scale)
        print(f"  - Created mealplan with scale={mealplan.get('scale')}")
        assert mealplan.get("scale") == initial_scale, f"Expected scale {initial_scale}, got {mealplan.get('scale')}"

        response = api_client.get(
            api_routes.households_mealplans_item_id(mealplan["id"]),
            headers=unique_user.token,
        )
        assert response.status_code == 200
        read_mealplan = response.json()
        print(f"  - Read mealplan: scale={read_mealplan.get('scale')}")
        assert read_mealplan.get("scale") == initial_scale, f"Expected scale {initial_scale}, got {read_mealplan.get('scale')}"

        read_mealplan["scale"] = updated_scale
        response = api_client.put(
            api_routes.households_mealplans_item_id(mealplan["id"]),
            json=read_mealplan,
            headers=unique_user.token,
        )
        assert response.status_code == 200
        updated_mealplan = response.json()
        print(f"  - Updated mealplan: scale={updated_mealplan.get('scale')}")
        assert updated_mealplan.get("scale") == updated_scale, f"Expected scale {updated_scale}, got {updated_mealplan.get('scale')}"

        response = api_client.get(
            api_routes.households_mealplans_item_id(mealplan["id"]),
            headers=unique_user.token,
        )
        re_read_mealplan = response.json()
        print(f"  - Re-read mealplan after update: scale={re_read_mealplan.get('scale')}")
        assert re_read_mealplan.get("scale") == updated_scale, f"Expected scale {updated_scale}, got {re_read_mealplan.get('scale')}"

        print("\n  ✓ Test PASSED: Mealplan scale persists correctly through create/read/update!")
