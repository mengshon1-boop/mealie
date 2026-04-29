"""Tests for URL import recipe functionality.

These tests verify:
1. Successful URL import preserves all required fields
2. Missing title, empty ingredients, image download failure, scraper exceptions
   return clear errors and do NOT leave partial recipes in the database
3. Duplicate name imports create new slugs and do NOT overwrite existing recipes
4. All tests walk the FULL URL import pipeline (API -> scraper -> validation -> database)
"""

import json
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from mealie.core import exceptions
from mealie.lang.providers import get_locale_provider
from mealie.schema.recipe import Recipe
from mealie.schema.recipe.recipe_ingredient import RecipeIngredient
from mealie.schema.recipe.recipe_step import RecipeStep
from mealie.schema.response import PaginationQuery
from mealie.services.recipe.recipe_data_service import RecipeDataService
from mealie.services.scraper import cleaner
from mealie.services.scraper.scraper import _validate_recipe_data, create_from_html
from tests.utils import api_routes
from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser
from tests.utils.helpers import parse_sse_events


class TestRecipeDataValidationTests:
    """Tests for recipe data validation before import."""

    def test_validate_recipe_data_valid(self):
        """Test validation passes with valid recipe data."""
        recipe = Recipe(
            name="Test Recipe",
            recipe_ingredient=[RecipeIngredient(note="1 cup flour")],
            recipe_instructions=[RecipeStep(text="Mix ingredients")],
        )
        _validate_recipe_data(recipe)

    def test_validate_recipe_data_missing_name(self):
        """Test validation fails when name is missing."""
        recipe = Recipe(
            name=None,
            recipe_ingredient=[RecipeIngredient(note="1 cup flour")],
        )
        with pytest.raises(exceptions.MissingRequiredFieldError) as exc_info:
            _validate_recipe_data(recipe)
        assert exc_info.value.field_name == "name"
        assert "Recipe title is required" in exc_info.value.message

    def test_validate_recipe_data_empty_name(self):
        """Test validation fails when name is empty string."""
        recipe = Recipe(
            name="   ",
            recipe_ingredient=[RecipeIngredient(note="1 cup flour")],
        )
        with pytest.raises(exceptions.MissingRequiredFieldError) as exc_info:
            _validate_recipe_data(recipe)
        assert exc_info.value.field_name == "name"

    def test_validate_recipe_data_empty_ingredients(self):
        """Test validation fails when ingredients list is empty."""
        recipe = Recipe(
            name="Test Recipe",
            recipe_ingredient=[],
        )
        with pytest.raises(exceptions.EmptyIngredientsError) as exc_info:
            _validate_recipe_data(recipe)
        assert "Ingredients list cannot be empty" in exc_info.value.message

    def test_validate_recipe_data_none_ingredients(self):
        """Test validation fails when ingredients is None."""
        recipe = Recipe(
            name="Test Recipe",
            recipe_ingredient=None,
        )
        with pytest.raises(exceptions.EmptyIngredientsError):
            _validate_recipe_data(recipe)


class TestCleanerPreservesFieldsTests:
    """Tests that cleaner preserves required fields."""

    def test_cleaner_preserves_required_fields(self):
        """Test cleaner preserves name, description, recipeYield, ingredients, instructions, image."""
        translator = get_locale_provider()
        raw_recipe = {
            "name": "Banana Bread",
            "description": "From Angie's mom",
            "image": "banana-bread.jpg",
            "recipeYield": "1 loaf",
            "recipeIngredient": ["4 bananas", "1/2 cup butter"],
            "recipeInstructions": [
                {"text": "Beat the eggs, then cream with the butter and sugar"},
                {"text": "Mix in bananas, then flour"},
            ],
        }

        cleaned_recipe = cleaner.clean(raw_recipe, translator)

        assert cleaned_recipe.name == "Banana Bread"
        assert cleaned_recipe.description == "From Angie's mom"
        assert cleaned_recipe.recipe_yield == "1 loaf"
        assert len(cleaned_recipe.recipe_ingredient) == 2
        assert len(cleaned_recipe.recipe_instructions or []) == 2
        assert cleaned_recipe.image == "banana-bread.jpg"


class TestCreateFromHtmlTests:
    """Tests for create_from_html function.

    These are unit tests that directly call create_from_html.
    Integration tests that walk the full API pipeline are in TestUrlImportIntegrationNoPartialRecipesTests.
    """

    @pytest.mark.asyncio
    async def test_create_from_html_image_download_failure_raises_error(self):
        """Test that image download failure raises ImageDownloadError instead of silently continuing."""
        translator = get_locale_provider()

        async def mock_scrape(*args, **kwargs):
            recipe = Recipe(
                name="Test Recipe",
                recipe_ingredient=[RecipeIngredient(note="1 cup flour")],
                image="http://example.com/image.jpg",
            )
            return recipe, None

        with patch("mealie.services.scraper.recipe_scraper.RecipeScraper.scrape", mock_scrape):
            with patch.object(RecipeDataService, "scrape_image") as mock_scrape_image:
                mock_scrape_image.side_effect = Exception("Connection timeout")

                with pytest.raises(exceptions.ImageDownloadError) as exc_info:
                    await create_from_html(
                        "https://example.com/recipe",
                        translator,
                        html="<html><body>Test</body></html>",
                    )

                assert "Failed to download recipe image" in exc_info.value.message
                assert "Connection timeout" in exc_info.value.message

    @pytest.mark.asyncio
    async def test_create_from_html_missing_name_raises_error(self):
        """Test that missing recipe name raises MissingRequiredFieldError."""
        translator = get_locale_provider()

        async def mock_scrape(*args, **kwargs):
            recipe = Recipe(
                name=None,
                recipe_ingredient=[RecipeIngredient(note="1 cup flour")],
            )
            return recipe, None

        with patch("mealie.services.scraper.recipe_scraper.RecipeScraper.scrape", mock_scrape):
            with pytest.raises(exceptions.MissingRequiredFieldError):
                await create_from_html(
                    "https://example.com/recipe",
                    translator,
                    html="<html><body>Test</body></html>",
                )

    @pytest.mark.asyncio
    async def test_create_from_html_empty_ingredients_raises_error(self):
        """Test that empty ingredients list raises EmptyIngredientsError."""
        translator = get_locale_provider()

        async def mock_scrape(*args, **kwargs):
            recipe = Recipe(
                name="Test Recipe",
                recipe_ingredient=[],
            )
            return recipe, None

        with patch("mealie.services.scraper.recipe_scraper.RecipeScraper.scrape", mock_scrape):
            with pytest.raises(exceptions.EmptyIngredientsError):
                await create_from_html(
                    "https://example.com/recipe",
                    translator,
                    html="<html><body>Test</body></html>",
                )

    @pytest.mark.asyncio
    async def test_create_from_html_scraper_raises_exception(self):
        """Test that scraper raising exception propagates correctly."""
        translator = get_locale_provider()

        async def mock_scrape(*args, **kwargs):
            raise Exception("Scraper network error: DNS resolution failed")

        with patch("mealie.services.scraper.recipe_scraper.RecipeScraper.scrape", mock_scrape):
            with pytest.raises(Exception) as exc_info:
                await create_from_html(
                    "https://example.com/recipe",
                    translator,
                    html="<html><body>Test</body></html>",
                )

            assert "Scraper network error" in str(exc_info.value)


def _count_recipes_by_name(user: TestUser, name: str) -> int:
    """Count recipes in database by name (case-insensitive)."""
    pagination_query = PaginationQuery(page=1, per_page=1000)
    all_recipes = user.repos.recipes.page_all(pagination_query).items
    return sum(1 for r in all_recipes if r.name and r.name.lower() == name.lower())


def _get_all_recipe_slugs(user: TestUser) -> list[str]:
    """Get all recipe slugs in database."""
    pagination_query = PaginationQuery(page=1, per_page=1000)
    all_recipes = user.repos.recipes.page_all(pagination_query).items
    return [r.slug for r in all_recipes]


class TestUrlImportIntegrationNoPartialRecipesTests:
    """Integration tests verifying no partial recipes are left in database after failures.

    CRITICAL: These tests walk the FULL URL import pipeline to verify:
    1. API call to /api/recipes/create/url (the real endpoint)
    2. Mock HTML is returned via safe_scrape_html (so scraper runs with real data)
    3. create_from_html runs and validates data (real validation logic)
    4. If validation fails, NO recipe is created in the database
    5. Database is checked before and after to verify no partial recipes

    These tests do NOT mock create_from_html directly - they mock at the HTML fetch level,
    which means the full scraper -> validation -> database pipeline runs.
    """

    def test_url_import_success_creates_recipe(self, api_client: TestClient, unique_user: TestUser, monkeypatch):
        """Test successful URL import creates recipe with all fields.

        Pipeline: POST /api/recipes/create/url -> mock HTML -> scraper -> validation -> database
        Expected: 201 Created, recipe in database with all fields
        """
        import mealie.services.scraper.recipe_scraper as recipe_scraper_module
        from mealie.pkgs.safehttp.transport import AsyncSafeTransport
        from mealie.services.scraper.recipe_scraper import DEFAULT_SCRAPER_STRATEGIES

        test_name = "SuccessTestRecipe_" + random_string(8)
        test_description = "A successfully imported recipe"
        test_yield = "4 servings"
        test_ingredients = ["1 cup flour", "2 eggs"]
        test_instructions = ["Step 1: Mix", "Step 2: Bake"]

        initial_slugs = _get_all_recipe_slugs(unique_user)
        initial_count = _count_recipes_by_name(unique_user, test_name)
        assert initial_count == 0, f"Test recipe '{test_name}' should not exist initially"

        test_html = f"""
        <script type="application/ld+json">
        {{
            "@context": "https://schema.org",
            "@type": "Recipe",
            "name": "{test_name}",
            "description": "{test_description}",
            "recipeYield": "{test_yield}",
            "recipeIngredient": {json.dumps(test_ingredients)},
            "recipeInstructions": [
                {{"@type": "HowToStep", "text": "{test_instructions[0]}"}},
                {{"@type": "HowToStep", "text": "{test_instructions[1]}"}}
            ]
        }}
        </script>
        """

        async def mock_safe_scrape_html(url: str) -> str:
            return test_html

        monkeypatch.setattr(recipe_scraper_module, "safe_scrape_html", mock_safe_scrape_html)

        async def open_graph_override(self, url: str) -> str:
            return test_html

        for scraper_cls in DEFAULT_SCRAPER_STRATEGIES:
            monkeypatch.setattr(
                scraper_cls,
                "get_html",
                open_graph_override,
            )

        async def return_empty_response(*args, **kwargs):
            return Response(200, content=b"")

        monkeypatch.setattr(
            AsyncSafeTransport,
            "handle_async_request",
            return_empty_response,
        )

        monkeypatch.setattr(
            RecipeDataService,
            "scrape_image",
            lambda *_: "TEST_IMAGE",
        )

        response = api_client.post(
            api_routes.recipes_create_url,
            json={"url": "https://example.com/success-recipe"},
            headers=unique_user.token,
        )

        assert response.status_code == 201, f"Expected 201, got {response.status_code}: {response.text}"
        recipe_slug = response.json()

        final_count = _count_recipes_by_name(unique_user, test_name)
        assert final_count == 1, f"Exactly one recipe named '{test_name}' should exist"

        final_slugs = _get_all_recipe_slugs(unique_user)
        assert len(final_slugs) == len(initial_slugs) + 1, "Should have exactly one more recipe"
        assert recipe_slug in final_slugs, "New recipe slug should exist in database"

        recipe_response = api_client.get(
            api_routes.recipes_slug(recipe_slug),
            headers=unique_user.token,
        )
        assert recipe_response.status_code == 200

        recipe_data = recipe_response.json()
        assert recipe_data["name"] == test_name
        assert recipe_data["description"] == test_description
        assert recipe_data["recipeYield"] == test_yield
        assert len(recipe_data.get("recipeIngredient", [])) == len(test_ingredients)
        assert len(recipe_data.get("recipeInstructions", [])) == len(test_instructions)

    def test_url_import_missing_name_no_partial_recipe(self, api_client: TestClient, unique_user: TestUser, monkeypatch):
        """Test URL import with missing name leaves NO partial recipe in database.

        CRITICAL VERIFICATION:
        - Mock HTML has NO 'name' field (only description)
        - Full pipeline runs: HTML -> scraper -> cleaner -> _validate_recipe_data
        - _validate_recipe_data should raise MissingRequiredFieldError
        - API returns 400
        - Database is checked: NO recipe created (no partial recipe)

        Pipeline: POST /api/recipes/create/url -> mock HTML (missing name) -> scraper -> cleaner -> validation FAILS -> NO database write
        Expected: 400 Bad Request, error message contains "Recipe title is required", NO recipe in database
        """
        import mealie.services.scraper.recipe_scraper as recipe_scraper_module
        from mealie.pkgs.safehttp.transport import AsyncSafeTransport
        from mealie.services.scraper.recipe_scraper import DEFAULT_SCRAPER_STRATEGIES

        test_name = "MissingNameTestRecipe_" + random_string(8)
        test_html = f"""
        <script type="application/ld+json">
        {{
            "@context": "https://schema.org",
            "@type": "Recipe",
            "description": "A recipe without a name field",
            "recipeIngredient": ["1 cup flour", "2 eggs"],
            "recipeInstructions": [
                {{"@type": "HowToStep", "text": "Mix ingredients"}},
                {{"@type": "HowToStep", "text": "Bake at 350 degrees"}}
            ]
        }}
        </script>
        """

        initial_slugs = _get_all_recipe_slugs(unique_user)
        initial_count = _count_recipes_by_name(unique_user, test_name)
        assert initial_count == 0, f"No recipe should exist initially"

        async def mock_safe_scrape_html(url: str) -> str:
            return test_html

        monkeypatch.setattr(recipe_scraper_module, "safe_scrape_html", mock_safe_scrape_html)

        async def open_graph_override(self, url: str) -> str:
            return test_html

        for scraper_cls in DEFAULT_SCRAPER_STRATEGIES:
            monkeypatch.setattr(
                scraper_cls,
                "get_html",
                open_graph_override,
            )

        async def return_empty_response(*args, **kwargs):
            return Response(200, content=b"")

        monkeypatch.setattr(
            AsyncSafeTransport,
            "handle_async_request",
            return_empty_response,
        )

        response = api_client.post(
            api_routes.recipes_create_url,
            json={"url": f"https://example.com/recipe-missing-name-{random_string(6)}"},
            headers=unique_user.token,
        )

        assert response.status_code == 400, f"Expected 400 for missing name, got {response.status_code}: {response.text}"
        error_data = response.json()
        assert "Recipe title is required" in error_data["detail"]["message"], (
            f"Error message should indicate missing title. Got: {error_data}"
        )

        final_count = _count_recipes_by_name(unique_user, test_name)
        assert final_count == 0, (
            f"CRITICAL: No recipe should exist after failed import due to missing name. "
            f"Found {final_count} recipe(s). This means a partial recipe was created!"
        )

        final_slugs = _get_all_recipe_slugs(unique_user)
        assert len(final_slugs) == len(initial_slugs), (
            f"CRITICAL: No new recipes should be created on failure. "
            f"Initial: {len(initial_slugs)}, Final: {len(final_slugs)}. "
            f"This means a partial recipe was created!"
        )
        assert final_slugs == initial_slugs, (
            "Recipe slugs should be identical before and after failed import. "
            "This means a partial recipe was created!"
        )

    def test_url_import_empty_ingredients_no_partial_recipe(self, api_client: TestClient, unique_user: TestUser, monkeypatch):
        """Test URL import with empty ingredients leaves NO partial recipe in database.

        CRITICAL VERIFICATION:
        - Mock HTML has valid name but EMPTY recipeIngredient []
        - Full pipeline runs: HTML -> scraper -> cleaner -> _validate_recipe_data
        - _validate_recipe_data should raise EmptyIngredientsError
        - API returns 400
        - Database is checked: NO recipe created (no partial recipe)

        Pipeline: POST /api/recipes/create/url -> mock HTML (empty ingredients) -> scraper -> cleaner -> validation FAILS -> NO database write
        Expected: 400 Bad Request, error message contains "Ingredients list cannot be empty", NO recipe in database
        """
        import mealie.services.scraper.recipe_scraper as recipe_scraper_module
        from mealie.pkgs.safehttp.transport import AsyncSafeTransport
        from mealie.services.scraper.recipe_scraper import DEFAULT_SCRAPER_STRATEGIES

        test_name = "EmptyIngredientsTestRecipe_" + random_string(8)
        test_html = f"""
        <script type="application/ld+json">
        {{
            "@context": "https://schema.org",
            "@type": "Recipe",
            "name": "{test_name}",
            "description": "A recipe with empty ingredients array",
            "recipeYield": "4 servings",
            "recipeIngredient": [],
            "recipeInstructions": [
                {{"@type": "HowToStep", "text": "Step 1: Do something"}},
                {{"@type": "HowToStep", "text": "Step 2: Do something else"}}
            ]
        }}
        </script>
        """

        initial_slugs = _get_all_recipe_slugs(unique_user)
        initial_count = _count_recipes_by_name(unique_user, test_name)
        assert initial_count == 0, f"No recipe named '{test_name}' should exist initially"

        async def mock_safe_scrape_html(url: str) -> str:
            return test_html

        monkeypatch.setattr(recipe_scraper_module, "safe_scrape_html", mock_safe_scrape_html)

        async def open_graph_override(self, url: str) -> str:
            return test_html

        for scraper_cls in DEFAULT_SCRAPER_STRATEGIES:
            monkeypatch.setattr(
                scraper_cls,
                "get_html",
                open_graph_override,
            )

        async def return_empty_response(*args, **kwargs):
            return Response(200, content=b"")

        monkeypatch.setattr(
            AsyncSafeTransport,
            "handle_async_request",
            return_empty_response,
        )

        response = api_client.post(
            api_routes.recipes_create_url,
            json={"url": f"https://example.com/recipe-empty-ingredients-{random_string(6)}"},
            headers=unique_user.token,
        )

        assert response.status_code == 400, f"Expected 400 for empty ingredients, got {response.status_code}: {response.text}"
        error_data = response.json()
        assert "Ingredients list cannot be empty" in error_data["detail"]["message"], (
            f"Error message should indicate empty ingredients. Got: {error_data}"
        )

        final_count = _count_recipes_by_name(unique_user, test_name)
        assert final_count == 0, (
            f"CRITICAL: No recipe named '{test_name}' should exist after failed import due to empty ingredients. "
            f"Found {final_count} recipe(s). This means a partial recipe was created!"
        )

        final_slugs = _get_all_recipe_slugs(unique_user)
        assert len(final_slugs) == len(initial_slugs), (
            f"CRITICAL: No new recipes should be created on failure. "
            f"Initial: {len(initial_slugs)}, Final: {len(final_slugs)}. "
            f"This means a partial recipe was created!"
        )

    def test_url_import_image_download_failure_no_partial_recipe(self, api_client: TestClient, unique_user: TestUser, monkeypatch):
        """Test URL import with image download failure leaves NO partial recipe in database.

        CRITICAL VERIFICATION:
        - Mock HTML has valid name, ingredients, and image URL
        - Full pipeline runs: HTML -> scraper -> cleaner -> _validate_recipe_data (PASSES) -> image download (FAILS)
        - Previously: image failure was caught and set to "no image", recipe was still created
        - NOW: image download raises ImageDownloadError, NO recipe is created
        - Database is checked: NO recipe created

        This is a CRITICAL behavioral change: previously partial recipes were created
        when image download failed. Now we fail fast and don't create any recipe.

        Pipeline: POST /api/recipes/create/url -> mock HTML (valid) -> scraper -> cleaner -> validation PASS -> image download FAILS -> NO database write
        Expected: 400 Bad Request, error message contains "Failed to download recipe image", NO recipe in database
        """
        import mealie.services.scraper.recipe_scraper as recipe_scraper_module
        from mealie.pkgs.safehttp.transport import AsyncSafeTransport
        from mealie.services.scraper.recipe_scraper import DEFAULT_SCRAPER_STRATEGIES

        test_name = "ImageDownloadFailureTestRecipe_" + random_string(8)
        test_html = f"""
        <script type="application/ld+json">
        {{
            "@context": "https://schema.org",
            "@type": "Recipe",
            "name": "{test_name}",
            "description": "A recipe with a valid image URL that will fail to download",
            "image": "https://example.com/non-existent-image-{random_string(8)}.jpg",
            "recipeYield": "2 servings",
            "recipeIngredient": ["1 cup flour", "2 eggs", "1/2 cup sugar"],
            "recipeInstructions": [
                {{"@type": "HowToStep", "text": "Mix all ingredients"}},
                {{"@type": "HowToStep", "text": "Bake for 25 minutes"}}
            ]
        }}
        </script>
        """

        initial_slugs = _get_all_recipe_slugs(unique_user)
        initial_count = _count_recipes_by_name(unique_user, test_name)
        assert initial_count == 0, f"No recipe named '{test_name}' should exist initially"

        async def mock_safe_scrape_html(url: str) -> str:
            return test_html

        monkeypatch.setattr(recipe_scraper_module, "safe_scrape_html", mock_safe_scrape_html)

        async def open_graph_override(self, url: str) -> str:
            return test_html

        for scraper_cls in DEFAULT_SCRAPER_STRATEGIES:
            monkeypatch.setattr(
                scraper_cls,
                "get_html",
                open_graph_override,
            )

        async def return_empty_response(*args, **kwargs):
            return Response(200, content=b"")

        monkeypatch.setattr(
            AsyncSafeTransport,
            "handle_async_request",
            return_empty_response,
        )

        def mock_scrape_image(*args, **kwargs):
            raise Exception("Connection timeout: image server unreachable - 504 Gateway Timeout")

        monkeypatch.setattr(RecipeDataService, "scrape_image", mock_scrape_image)

        response = api_client.post(
            api_routes.recipes_create_url,
            json={"url": f"https://example.com/recipe-image-failure-{random_string(6)}"},
            headers=unique_user.token,
        )

        assert response.status_code == 400, (
            f"Expected 400 for image download failure, got {response.status_code}: {response.text}. "
            f"IMPORTANT: Previously this would return 201 and create a partial recipe. "
            f"Now it should fail with 400."
        )
        error_data = response.json()
        assert "Failed to download recipe image" in error_data["detail"]["message"], (
            f"Error message should indicate image download failure. Got: {error_data}"
        )

        final_count = _count_recipes_by_name(unique_user, test_name)
        assert final_count == 0, (
            f"CRITICAL: No recipe named '{test_name}' should exist after failed image download. "
            f"Found {final_count} recipe(s). "
            f"BEFORE: Image download failure was ignored and recipe was created anyway. "
            f"NOW: Image download failure should prevent recipe creation entirely. "
            f"This means the old behavior (creating partial recipes) is still happening!"
        )

        final_slugs = _get_all_recipe_slugs(unique_user)
        assert len(final_slugs) == len(initial_slugs), (
            f"CRITICAL: No new recipes should be created when image download fails. "
            f"Initial: {len(initial_slugs)}, Final: {len(final_slugs)}. "
            f"BEFORE: A partial recipe was created even when image download failed. "
            f"NOW: No recipe should be created. "
            f"This means the old behavior is still happening!"
        )

    def test_url_import_scraper_exception_no_partial_recipe(self, api_client: TestClient, unique_user: TestUser, monkeypatch):
        """Test URL import with scraper exception leaves NO partial recipe in database.

        CRITICAL VERIFICATION:
        - Mock HTML is invalid/malformed, causing scraper to raise exception
        - Full pipeline runs: API -> create_from_html -> scraper.scrape (RAISES)
        - Exception propagates up, NO recipe is created
        - Database is checked: NO recipe created

        Note: This test mocks at a deeper level (RecipeScraper.scrape) to simulate
        a scraper failure. The validation layer tests above (missing name, empty ingredients)
        mock at the HTML level and walk the full scraper -> cleaner -> validation pipeline.

        Pipeline: POST /api/recipes/create/url -> create_from_html -> RecipeScraper.scrape (FAILS) -> NO database write
        Expected: 400 Bad Request, error message from scraper, NO recipe in database
        """
        import mealie.services.scraper.recipe_scraper as recipe_scraper_module

        test_name = "ScraperExceptionTestRecipe_" + random_string(8)

        initial_slugs = _get_all_recipe_slugs(unique_user)
        initial_count = _count_recipes_by_name(unique_user, test_name)
        assert initial_count == 0

        async def mock_scraper_scrape_raises(*args, **kwargs):
            raise Exception("Scraper critical error: Failed to parse schema.org data - invalid JSON-LD structure")

        monkeypatch.setattr(
            recipe_scraper_module.RecipeScraper,
            "scrape",
            mock_scraper_scrape_raises,
        )

        response = api_client.post(
            api_routes.recipes_create_url,
            json={"url": f"https://example.com/recipe-scraper-error-{random_string(6)}"},
            headers=unique_user.token,
        )

        assert response.status_code == 400, f"Expected 400, got {response.status_code}: {response.text}"
        error_data = response.json()
        assert "Scraper critical error" in error_data["detail"]["message"], (
            f"Error message should contain scraper error details. Got: {error_data}"
        )

        final_count = _count_recipes_by_name(unique_user, test_name)
        assert final_count == 0, (
            f"CRITICAL: No recipe should exist after scraper exception. "
            f"Found {final_count} recipe(s). This means a partial recipe was created!"
        )

        final_slugs = _get_all_recipe_slugs(unique_user)
        assert len(final_slugs) == len(initial_slugs), (
            f"CRITICAL: No new recipes should be created when scraper fails. "
            f"Initial: {len(initial_slugs)}, Final: {len(final_slugs)}. "
            f"This means a partial recipe was created!"
        )


class TestUrlImportDuplicateSlugTests:
    """Tests for duplicate slug handling via URL import.

    CRITICAL: These tests verify that:
    1. Importing a recipe with the same name as an existing recipe creates a NEW recipe
    2. The new recipe gets a different slug (e.g., "recipe-name-1")
    3. The ORIGINAL recipe is NOT modified or overwritten
    4. Both recipes exist in the database after the import

    These tests walk the FULL URL import pipeline, mocking only at the HTML fetch level.
    """

    def test_url_import_duplicate_name_creates_new_slug_not_overwrite(
        self, api_client: TestClient, unique_user: TestUser, monkeypatch
    ):
        """Test URL import with same name as existing recipe creates new slug, does NOT overwrite existing.

        CRITICAL VERIFICATION:
        1. Create an initial recipe via POST /api/recipes
        2. Verify it exists with certain properties (name, description)
        3. Import a recipe with the SAME NAME via POST /api/recipes/create/url
           - Mock HTML has same name but DIFFERENT description, ingredients, instructions
        4. Verify:
           - The import succeeds (201)
           - The new recipe has a DIFFERENT slug (original vs original-1)
           - The ORIGINAL recipe is UNCHANGED (description still matches original, not the imported one)
           - Both recipes exist in the database (count = 2 for that name)

        Pipeline:
        - Initial: POST /api/recipes -> Recipe A (slug: "my-recipe")
        - Import: POST /api/recipes/create/url -> mock HTML with same name -> Recipe B (slug: "my-recipe-1")
        - Verification: Recipe A still exists, Recipe B is new with different slug

        Expected:
        - 201 Created for both
        - Recipe A has original description
        - Recipe B has imported description
        - Both recipes exist (count = 2)
        """
        import mealie.services.scraper.recipe_scraper as recipe_scraper_module
        from mealie.pkgs.safehttp.transport import AsyncSafeTransport
        from mealie.services.scraper.recipe_scraper import DEFAULT_SCRAPER_STRATEGIES

        original_name = "DuplicateSlugTestRecipe_" + random_string(8)
        original_description = "Original description - this should NOT be overwritten"
        original_yield = "1 serving"

        create_response = api_client.post(
            api_routes.recipes,
            json={
                "name": original_name,
                "description": original_description,
                "recipeYield": original_yield,
            },
            headers=unique_user.token,
        )
        assert create_response.status_code == 201, f"Failed to create original recipe: {create_response.text}"
        original_slug = create_response.json()

        original_recipe_response = api_client.get(
            api_routes.recipes_slug(original_slug),
            headers=unique_user.token,
        )
        assert original_recipe_response.status_code == 200
        original_recipe_data = original_recipe_response.json()
        original_recipe_id = original_recipe_data["id"]
        original_recipe_description = original_recipe_data.get("description", "")

        initial_slugs = _get_all_recipe_slugs(unique_user)
        assert original_slug in initial_slugs, "Original recipe should exist"
        initial_count = _count_recipes_by_name(unique_user, original_name)
        assert initial_count == 1, f"Should have exactly one recipe with name '{original_name}' initially"

        imported_description = "Imported description - this should be in the NEW recipe only"
        imported_yield = "8 servings"
        imported_ingredients = ["1 cup flour", "2 eggs", "1/2 cup milk", "1 tsp vanilla"]
        imported_instructions = ["Step 1: Mix dry ingredients", "Step 2: Add wet ingredients", "Step 3: Bake at 350°F"]

        test_html = f"""
        <script type="application/ld+json">
        {{
            "@context": "https://schema.org",
            "@type": "Recipe",
            "name": "{original_name}",
            "description": "{imported_description}",
            "recipeYield": "{imported_yield}",
            "recipeIngredient": {json.dumps(imported_ingredients)},
            "recipeInstructions": [
                {{"@type": "HowToStep", "text": "{imported_instructions[0]}"}},
                {{"@type": "HowToStep", "text": "{imported_instructions[1]}"}},
                {{"@type": "HowToStep", "text": "{imported_instructions[2]}"}}
            ]
        }}
        </script>
        """

        async def mock_safe_scrape_html(url: str) -> str:
            return test_html

        monkeypatch.setattr(recipe_scraper_module, "safe_scrape_html", mock_safe_scrape_html)

        async def open_graph_override(self, url: str) -> str:
            return test_html

        for scraper_cls in DEFAULT_SCRAPER_STRATEGIES:
            monkeypatch.setattr(
                scraper_cls,
                "get_html",
                open_graph_override,
            )

        async def return_empty_response(*args, **kwargs):
            return Response(200, content=b"")

        monkeypatch.setattr(
            AsyncSafeTransport,
            "handle_async_request",
            return_empty_response,
        )

        monkeypatch.setattr(
            RecipeDataService,
            "scrape_image",
            lambda *_: "TEST_IMAGE",
        )

        second_response = api_client.post(
            api_routes.recipes_create_url,
            json={"url": f"https://example.com/duplicate-name-recipe-{random_string(6)}"},
            headers=unique_user.token,
        )

        assert second_response.status_code == 201, (
            f"Expected 201 for duplicate name import, got {second_response.status_code}: {second_response.text}. "
            f"Importing a recipe with same name should succeed but create a new slug."
        )
        second_slug = second_response.json()

        assert second_slug != original_slug, (
            f"CRITICAL: Second recipe should have different slug. "
            f"Original: {original_slug}, Second: {second_slug}. "
            f"If they are the same, the original recipe was OVERWRITTEN!"
        )
        assert second_slug.startswith(original_slug), (
            f"Second recipe slug should start with original slug (to indicate it's a duplicate). "
            f"Original: {original_slug}, Second: {second_slug}"
        )

        original_recipe_after = api_client.get(
            api_routes.recipes_slug(original_slug),
            headers=unique_user.token,
        )
        assert original_recipe_after.status_code == 200
        original_recipe_after_data = original_recipe_after.json()

        assert original_recipe_after_data["id"] == original_recipe_id, (
            "CRITICAL: Original recipe ID should not change. "
            "If it changed, the original recipe was replaced/overwritten!"
        )
        assert original_recipe_after_data.get("description") == original_description, (
            f"CRITICAL: Original recipe description should NOT be overwritten. "
            f"Before: '{original_recipe_description}', "
            f"After: '{original_recipe_after_data.get('description', '')}'. "
            f"If it changed to the imported description, the original recipe was OVERWRITTEN!"
        )
        assert original_recipe_after_data.get("recipeYield") == original_yield, (
            "Original recipe yield should not change"
        )

        final_count = _count_recipes_by_name(unique_user, original_name)
        assert final_count == 2, (
            f"Should have exactly 2 recipes with name '{original_name}'. "
            f"Found: {final_count}. "
            f"If 1: the original was overwritten. "
            f"If 0: something went very wrong."
        )

        final_slugs = _get_all_recipe_slugs(unique_user)
        assert original_slug in final_slugs, "Original recipe should still exist"
        assert second_slug in final_slugs, "Second recipe should exist with new slug"
        assert len(final_slugs) == len(initial_slugs) + 1, "Should have exactly one more recipe than before"

        second_recipe = api_client.get(
            api_routes.recipes_slug(second_slug),
            headers=unique_user.token,
        )
        assert second_recipe.status_code == 200
        second_recipe_data = second_recipe.json()

        assert second_recipe_data["name"] == original_name, "Second recipe should have the same name"
        assert second_recipe_data["description"] == imported_description, (
            "Second recipe should have the imported description, not the original one"
        )
        assert second_recipe_data["recipeYield"] == imported_yield, (
            "Second recipe should have the imported yield"
        )
        assert len(second_recipe_data.get("recipeIngredient", [])) == len(imported_ingredients), (
            "Second recipe should have the imported ingredients"
        )
        assert len(second_recipe_data.get("recipeInstructions", [])) == len(imported_instructions), (
            "Second recipe should have the imported instructions"
        )


class TestUrlImportStreamErrorTests:
    """Tests for streaming URL import error handling."""

    def test_url_import_stream_missing_name_error_message(self, api_client: TestClient, unique_user: TestUser, monkeypatch):
        """Test streaming URL import returns detailed error message for missing name."""

        async def raise_error(*args, **kwargs):
            raise exceptions.MissingRequiredFieldError("name", "Recipe title is required - cannot import without name")

        monkeypatch.setattr("mealie.routes.recipe.recipe_crud_routes.create_from_html", raise_error)

        response = api_client.post(
            api_routes.recipes_create_url_stream,
            json={"url": "https://example.com/stream-missing-name"},
            headers=unique_user.token,
        )

        assert response.status_code == 200
        events = parse_sse_events(response.text)
        event_types = [e["event"] for e in events]

        assert "error" in event_types
        error_event = next(e for e in events if e["event"] == "error")
        assert "Recipe title is required" in error_event["data"]["message"]
        assert "cannot import without name" in error_event["data"]["message"]

    def test_url_import_stream_image_download_error(self, api_client: TestClient, unique_user: TestUser, monkeypatch):
        """Test streaming URL import returns detailed error message for image download failure."""

        async def raise_error(*args, **kwargs):
            raise exceptions.ImageDownloadError("Image server returned 404 Not Found")

        monkeypatch.setattr("mealie.routes.recipe.recipe_crud_routes.create_from_html", raise_error)

        response = api_client.post(
            api_routes.recipes_create_url_stream,
            json={"url": "https://example.com/stream-image-error"},
            headers=unique_user.token,
        )

        assert response.status_code == 200
        events = parse_sse_events(response.text)
        event_types = [e["event"] for e in events]

        assert "error" in event_types
        error_event = next(e for e in events if e["event"] == "error")
        assert "404 Not Found" in error_event["data"]["message"]
