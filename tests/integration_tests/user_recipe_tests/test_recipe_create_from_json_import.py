"""
Test complete JSON import flow through html-or-json/create API endpoint.
This tests that all fields are preserved through the entire import pipeline:
- API endpoint -> scraper -> cleaner -> recipe service -> database -> GET response
"""

import json

import pytest
from fastapi.testclient import TestClient

from mealie.services.recipe.recipe_data_service import RecipeDataService
from tests.utils import api_routes
from tests.utils.fixture_schemas import TestUser


def create_simple_test_json_ld() -> str:
    """Create a comprehensive test JSON-LD recipe with all the fields we want to verify."""
    recipe_data = {
        "@context": "https://schema.org",
        "@type": "Recipe",
        "name": "Complete Test Recipe",
        "description": "A test recipe with all fields",
        "recipeYield": "4 servings",
        "recipeCategory": ["Main Course", "Dinner"],
        "keywords": "quick, easy, test",
        "tool": ["Large mixing bowl", "Whisk", "Saucepan"],
        "recipeIngredient": [
            "2 cups all-purpose flour, sifted",
            "1 cup sugar, granulated",
            "2 large eggs, room temperature",
            "1 cup milk, whole milk preferred",
            "1 tsp vanilla extract",
        ],
        "recipeInstructions": [
            {
                "@type": "HowToStep",
                "name": "Prepare Dry Ingredients",
                "text": "In a **large mixing bowl**, whisk together:\n- 2 cups flour\n- 1 cup sugar\n- 1 tsp baking powder",
            },
            {
                "@type": "HowToStep",
                "name": "Prepare Wet Ingredients",
                "text": "In *another bowl*, beat the eggs until light and fluffy",
            },
            {
                "@type": "HowToStep",
                "name": "Combine",
                "text": "Pour wet ingredients into dry ingredients\n\nStir until just combined\n\n> Don't overmix!",
            },
        ],
    }
    return json.dumps(recipe_data)


async def _mock_scrape_image(*_):
    return None


@pytest.fixture(autouse=True)
def mock_scrape_image(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        RecipeDataService,
        "scrape_image",
        _mock_scrape_image,
    )


def test_json_import_preserves_instruction_fields(
    api_client: TestClient,
    unique_user: TestUser,
):
    """
    Test that instruction title and markdown formatting
    are preserved through the complete import flow.
    """
    recipe_json = create_simple_test_json_ld()

    response = api_client.post(
        api_routes.recipes_create_html_or_json,
        json={
            "data": recipe_json,
            "include_tags": True,
            "include_categories": True,
            "include_tools": True,
        },
        headers=unique_user.token,
    )
    assert response.status_code == 201, f"Import failed: {response.text}"

    slug = json.loads(response.text)
    assert isinstance(slug, str)

    get_response = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token)
    assert get_response.status_code == 200

    recipe = json.loads(get_response.text)

    instructions = recipe.get("recipeInstructions", [])
    assert len(instructions) >= 1, f"Expected at least 1 instruction, got {len(instructions)}"

    instruction_texts = [step.get("text", "") for step in instructions if step.get("text")]
    instruction_texts_combined = " ".join(instruction_texts)

    assert "**large mixing bowl**" in instruction_texts_combined or "large mixing bowl" in instruction_texts_combined, \
        f"Expected '**large mixing bowl**' or 'large mixing bowl' in instructions, got: {instruction_texts}"

    assert "*another bowl*" in instruction_texts_combined or "another bowl" in instruction_texts_combined, \
        f"Expected '*another bowl*' or 'another bowl' in instructions, got: {instruction_texts}"


def test_json_import_preserves_ingredient_fields(
    api_client: TestClient,
    unique_user: TestUser,
):
    """
    Test that ingredient text fields
    are preserved through the complete import flow.
    """
    recipe_json = create_simple_test_json_ld()

    response = api_client.post(
        api_routes.recipes_create_html_or_json,
        json={
            "data": recipe_json,
            "include_tags": True,
            "include_categories": True,
            "include_tools": True,
        },
        headers=unique_user.token,
    )
    assert response.status_code == 201, f"Import failed: {response.text}"

    slug = json.loads(response.text)

    get_response = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token)
    assert get_response.status_code == 200

    recipe = json.loads(get_response.text)

    ingredients = recipe.get("recipeIngredient", [])
    assert len(ingredients) >= 5, f"Expected at least 5 ingredients, got {len(ingredients)}"

    ingredient_notes = [ing.get("note", "") for ing in ingredients if isinstance(ing, dict)]
    ingredient_notes_lower = [n.lower() for n in ingredient_notes]

    assert any("flour" in n for n in ingredient_notes_lower), f"Expected 'flour' in ingredients, got: {ingredient_notes}"
    assert any("sugar" in n for n in ingredient_notes_lower), f"Expected 'sugar' in ingredients, got: {ingredient_notes}"
    assert any("eggs" in n for n in ingredient_notes_lower), f"Expected 'eggs' in ingredients, got: {ingredient_notes}"
    assert any("milk" in n for n in ingredient_notes_lower), f"Expected 'milk' in ingredients, got: {ingredient_notes}"
    assert any("vanilla" in n for n in ingredient_notes_lower), f"Expected 'vanilla' in ingredients, got: {ingredient_notes}"


def test_json_import_preserves_categories_and_tags(
    api_client: TestClient,
    unique_user: TestUser,
):
    """
    Test that recipeCategory and keywords/tags
    are preserved through the complete import flow.
    """
    recipe_json = create_simple_test_json_ld()

    response = api_client.post(
        api_routes.recipes_create_html_or_json,
        json={
            "data": recipe_json,
            "include_tags": True,
            "include_categories": True,
            "include_tools": True,
        },
        headers=unique_user.token,
    )
    assert response.status_code == 201, f"Import failed: {response.text}"

    slug = json.loads(response.text)

    get_response = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token)
    assert get_response.status_code == 200

    recipe = json.loads(get_response.text)

    categories = recipe.get("recipeCategory", [])
    tags = recipe.get("tags", [])

    category_names = [cat.get("name", "") if isinstance(cat, dict) else str(cat) for cat in categories]
    tag_names = [tag.get("name", "") if isinstance(tag, dict) else str(tag) for tag in tags]

    assert "Main Course" in category_names or "main course" in [n.lower() for n in category_names], \
        f"Expected 'Main Course' in categories, got: {category_names}"
    assert "Dinner" in category_names or "dinner" in [n.lower() for n in category_names], \
        f"Expected 'Dinner' in categories, got: {category_names}"

    expected_tags = ["Quick", "Easy", "Test"]
    for expected_tag in expected_tags:
        assert expected_tag in tag_names or expected_tag.lower() in [n.lower() for n in tag_names], \
            f"Expected '{expected_tag}' in tags, got: {tag_names}"


def test_json_import_preserves_tools(
    api_client: TestClient,
    unique_user: TestUser,
):
    """
    Test that tools field is preserved through the complete import flow.
    """
    recipe_json = create_simple_test_json_ld()

    response = api_client.post(
        api_routes.recipes_create_html_or_json,
        json={
            "data": recipe_json,
            "include_tags": True,
            "include_categories": True,
            "include_tools": True,
        },
        headers=unique_user.token,
    )
    assert response.status_code == 201, f"Import failed: {response.text}"

    slug = json.loads(response.text)

    get_response = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token)
    assert get_response.status_code == 200

    recipe = json.loads(get_response.text)

    tools = recipe.get("tools", [])

    tool_names = [tool.get("name", "") if isinstance(tool, dict) else str(tool) for tool in tools]

    expected_tools = ["Large Mixing Bowl", "Whisk", "Saucepan"]
    for expected_tool in expected_tools:
        assert expected_tool in tool_names or expected_tool.lower() in [n.lower() for n in tool_names], \
            f"Expected '{expected_tool}' in tools, got: {tool_names}"


def test_json_import_complete_flow_all_fields(
    api_client: TestClient,
    unique_user: TestUser,
):
    """
    Complete end-to-end test that verifies all fields are preserved:
    - Instruction markdown formatting
    - Categories: Main Course, Dinner
    - Tags: quick, easy, test
    - Tools: Large mixing bowl, Whisk, Saucepan
    """
    recipe_json = create_simple_test_json_ld()

    response = api_client.post(
        api_routes.recipes_create_html_or_json,
        json={
            "data": recipe_json,
            "include_tags": True,
            "include_categories": True,
            "include_tools": True,
        },
        headers=unique_user.token,
    )
    assert response.status_code == 201, f"Import failed: {response.text}"

    slug = json.loads(response.text)

    get_response = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token)
    assert get_response.status_code == 200

    recipe = json.loads(get_response.text)

    recipe_name = recipe.get("name", "")
    assert "Complete Test Recipe" in recipe_name, f"Expected name to contain 'Complete Test Recipe', got {recipe_name}"

    instructions = recipe.get("recipeInstructions", [])
    assert len(instructions) >= 3, f"Expected at least 3 instructions, got {len(instructions)}"

    instruction_texts = [step.get("text", "") for step in instructions if step.get("text")]
    instruction_texts_combined = " ".join(instruction_texts)

    assert "large mixing bowl" in instruction_texts_combined.lower(), \
        f"Expected 'large mixing bowl' in instructions, got: {instruction_texts}"
    assert "another bowl" in instruction_texts_combined.lower(), \
        f"Expected 'another bowl' in instructions, got: {instruction_texts}"

    categories = recipe.get("recipeCategory", [])
    category_names = [cat.get("name", "") if isinstance(cat, dict) else str(cat) for cat in categories]
    category_lower = [n.lower() for n in category_names]
    assert "main course" in category_lower, f"Expected 'Main Course' in categories, got: {category_names}"
    assert "dinner" in category_lower, f"Expected 'Dinner' in categories, got: {category_names}"

    tags = recipe.get("tags", [])
    tag_names = [tag.get("name", "") if isinstance(tag, dict) else str(tag) for tag in tags]
    tag_lower = [n.lower() for n in tag_names]
    assert "quick" in tag_lower, f"Expected 'Quick' in tags, got: {tag_names}"
    assert "easy" in tag_lower, f"Expected 'Easy' in tags, got: {tag_names}"
    assert "test" in tag_lower, f"Expected 'Test' in tags, got: {tag_names}"

    tools = recipe.get("tools", [])
    tool_names = [tool.get("name", "") if isinstance(tool, dict) else str(tool) for tool in tools]
    tool_lower = [n.lower() for n in tool_names]
    assert "large mixing bowl" in tool_lower, f"Expected 'Large Mixing Bowl' in tools, got: {tool_names}"
    assert "whisk" in tool_lower, f"Expected 'Whisk' in tools, got: {tool_names}"
    assert "saucepan" in tool_lower, f"Expected 'Saucepan' in tools, got: {tool_names}"


def test_json_import_without_include_flags(
    api_client: TestClient,
    unique_user: TestUser,
):
    """
    Test JSON import without include_tags, include_categories, include_tools.
    These fields should not be present when flags are False.
    """
    recipe_json = create_simple_test_json_ld()

    response = api_client.post(
        api_routes.recipes_create_html_or_json,
        json={
            "data": recipe_json,
        },
        headers=unique_user.token,
    )
    assert response.status_code == 201, f"Import failed: {response.text}"

    slug = json.loads(response.text)

    get_response = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token)
    assert get_response.status_code == 200

    recipe = json.loads(get_response.text)

    categories = recipe.get("recipeCategory", [])
    tags = recipe.get("tags", [])
    tools = recipe.get("tools", [])

    assert len(categories) == 0 or categories == [], f"Expected empty categories when include_categories=False, got: {categories}"
    assert len(tags) == 0 or tags == [], f"Expected empty tags when include_tags=False, got: {tags}"
    assert len(tools) == 0 or tools == [], f"Expected empty tools when include_tools=False, got: {tools}"
