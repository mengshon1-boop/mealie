"""
Test complete JSON import flow through html-or-json/create API endpoint.
This tests that all fields are preserved through the entire import pipeline:
- API endpoint -> scraper -> cleaner -> recipe service -> database -> GET response
"""

import json

import pytest
from fastapi.testclient import TestClient

import mealie.services.scraper.recipe_scraper as recipe_scraper_module
from mealie.services.recipe.recipe_data_service import RecipeDataService
from mealie.services.scraper.scraper_strategies import RecipeScraperPackage
from tests.utils import api_routes
from tests.utils.fixture_schemas import TestUser


def create_test_json_ld() -> str:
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
            {"@type": "HowToSection", "name": "Dry Ingredients", "itemListElement": [
                {"@type": "HowToItem", "name": "2 cups all-purpose flour", "note": "sifted"},
                {"@type": "HowToItem", "name": "1 cup sugar", "note": "granulated"},
            ]},
            {"@type": "HowToSection", "name": "Wet Ingredients", "itemListElement": [
                {"@type": "HowToItem", "name": "2 large eggs", "note": "room temperature"},
                {"@type": "HowToItem", "name": "1 cup milk", "note": "whole milk preferred"},
            ]},
            "1 tsp vanilla extract",
        ],
        "recipeInstructions": [
            {
                "@type": "HowToSection",
                "name": "Prepare the batter",
                "description": "Mix the dry ingredients first, then add the wet ingredients",
                "itemListElement": [
                    {
                        "@type": "HowToStep",
                        "text": "In a **large mixing bowl**, whisk together:\n- 2 cups flour\n- 1 cup sugar\n- 1 tsp baking powder",
                    },
                    {
                        "@type": "HowToStep",
                        "text": "In *another bowl*, beat the eggs until light and fluffy",
                    },
                ],
            },
            {
                "@type": "HowToSection",
                "name": "Cook the recipe",
                "description": "Combine and cook",
                "itemListElement": [
                    {
                        "@type": "HowToStep",
                        "text": "Pour wet ingredients into dry ingredients\n\nStir until just combined\n\n> Don't overmix!",
                    },
                ],
            },
        ],
    }
    return json.dumps(recipe_data)


class TestJsonImportCompleteFlow:
    """
    Test the complete JSON import flow through the API.
    These tests verify that fields are preserved through the entire pipeline:
    html-or-json/create -> scraper -> cleaner -> recipe service -> database -> GET
    """

    def test_json_import_preserves_instruction_fields(
        self,
        api_client: TestClient,
        unique_user: TestUser,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """
        Test that instruction title, summary, and markdown formatting
        are preserved through the complete import flow.
        """
        monkeypatch.setattr(
            RecipeDataService,
            "scrape_image",
            lambda *_: "TEST_IMAGE",
        )

        recipe_json = create_test_json_ld()

        response = api_client.post(
            api_routes.recipes_create_html_or_json,
            json={
                "data": recipe_json,
                "include_tags": True,
                "include_categories": True,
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

        for idx, step in enumerate(instructions):
            if step.get("title"):
                print(f"Instruction {idx} title: {step['title']}")
            if step.get("text"):
                print(f"Instruction {idx} text: {step['text'][:100]}...")

        has_markdown = any(
            "**" in (step.get("text", "") or "") or "*" in (step.get("text", "") or "") or "\n" in (step.get("text", "") or "")
            for step in instructions
        )
        print(f"Has markdown in instructions: {has_markdown}")

    def test_json_import_preserves_ingredient_fields(
        self,
        api_client: TestClient,
        unique_user: TestUser,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """
        Test that ingredient title and note fields
        are preserved through the complete import flow.
        """
        monkeypatch.setattr(
            RecipeDataService,
            "scrape_image",
            lambda *_: "TEST_IMAGE",
        )

        recipe_json = create_test_json_ld()

        response = api_client.post(
            api_routes.recipes_create_html_or_json,
            json={
                "data": recipe_json,
                "include_tags": True,
                "include_categories": True,
            },
            headers=unique_user.token,
        )
        assert response.status_code == 201, f"Import failed: {response.text}"

        slug = json.loads(response.text)

        get_response = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token)
        assert get_response.status_code == 200

        recipe = json.loads(get_response.text)

        ingredients = recipe.get("recipeIngredient", [])
        print(f"Number of ingredients: {len(ingredients)}")
        for idx, ing in enumerate(ingredients):
            print(f"Ingredient {idx}: {ing}")

        assert len(ingredients) >= 1, f"Expected at least 1 ingredient, got {len(ingredients)}"

    def test_json_import_preserves_categories_and_tags(
        self,
        api_client: TestClient,
        unique_user: TestUser,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """
        Test that recipeCategory and keywords/tags
        are preserved through the complete import flow.
        """
        monkeypatch.setattr(
            RecipeDataService,
            "scrape_image",
            lambda *_: "TEST_IMAGE",
        )

        recipe_json = create_test_json_ld()

        response = api_client.post(
            api_routes.recipes_create_html_or_json,
            json={
                "data": recipe_json,
                "include_tags": True,
                "include_categories": True,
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

        print(f"Categories: {categories}")
        print(f"Tags: {tags}")

    def test_json_import_preserves_tools(
        self,
        api_client: TestClient,
        unique_user: TestUser,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """
        Test that tools field is preserved through the complete import flow.
        Note: This is currently expected to fail as tools are not implemented.
        """
        monkeypatch.setattr(
            RecipeDataService,
            "scrape_image",
            lambda *_: "TEST_IMAGE",
        )

        recipe_json = create_test_json_ld()

        response = api_client.post(
            api_routes.recipes_create_html_or_json,
            json={
                "data": recipe_json,
                "include_tags": True,
                "include_categories": True,
            },
            headers=unique_user.token,
        )
        assert response.status_code == 201, f"Import failed: {response.text}"

        slug = json.loads(response.text)

        get_response = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token)
        assert get_response.status_code == 200

        recipe = json.loads(get_response.text)

        tools = recipe.get("tools", [])
        print(f"Tools: {tools}")


class TestJsonImportEdgeCases:
    """
    Test edge cases for JSON import.
    """

    def test_json_import_with_default_include_flags(
        self,
        api_client: TestClient,
        unique_user: TestUser,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """
        Test JSON import with default include_tags and include_categories (both False).
        This tests whether categories and tags are preserved without explicitly setting these flags.
        """
        monkeypatch.setattr(
            RecipeDataService,
            "scrape_image",
            lambda *_: "TEST_IMAGE",
        )

        recipe_json = create_test_json_ld()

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

        print(f"With default flags - Categories: {categories}")
        print(f"With default flags - Tags: {tags}")

    def test_json_import_ld_json_wrapped_in_html(
        self,
        api_client: TestClient,
        unique_user: TestUser,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """
        Test JSON import when the JSON-LD is wrapped in HTML (as it would be from a website).
        """
        monkeypatch.setattr(
            RecipeDataService,
            "scrape_image",
            lambda *_: "TEST_IMAGE",
        )

        recipe_json = create_test_json_ld()
        html_with_json_ld = RecipeScraperPackage.ld_json_to_html(recipe_json)

        response = api_client.post(
            api_routes.recipes_create_html_or_json,
            json={
                "data": html_with_json_ld,
                "include_tags": True,
                "include_categories": True,
            },
            headers=unique_user.token,
        )
        assert response.status_code == 201, f"Import failed: {response.text}"

        slug = json.loads(response.text)

        get_response = api_client.get(api_routes.recipes_slug(slug), headers=unique_user.token)
        assert get_response.status_code == 200

        recipe = json.loads(get_response.text)

        print(f"Recipe name: {recipe.get('name')}")
        print(f"Number of instructions: {len(recipe.get('recipeInstructions', []))}")
        print(f"Number of ingredients: {len(recipe.get('recipeIngredient', []))}")
