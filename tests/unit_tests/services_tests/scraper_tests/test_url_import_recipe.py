import json
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from mealie.core import exceptions
from mealie.lang.providers import get_locale_provider
from mealie.schema.recipe import Recipe
from mealie.schema.recipe.recipe_ingredient import RecipeIngredient
from mealie.schema.recipe.recipe_step import RecipeStep
from mealie.services.recipe.recipe_data_service import RecipeDataService
from mealie.services.scraper import cleaner
from mealie.services.scraper.scraper import _validate_recipe_data, create_from_html
from tests.utils.factories import random_string
from tests.utils.fixture_schemas import TestUser
from tests.utils.helpers import parse_sse_events
from tests.utils.routes import api_routes


class TestRecipeDataValidation:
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


class TestCleanerPreservesFields:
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


class TestCreateFromHtml:
    """Tests for create_from_html function."""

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
    all_recipes = user.repos.recipes.page_all(1, 1000).items
    return sum(1 for r in all_recipes if r.name and r.name.lower() == name.lower())


def _get_all_recipe_slugs(user: TestUser) -> list[str]:
    """Get all recipe slugs in database."""
    all_recipes = user.repos.recipes.page_all(1, 1000).items
    return [r.slug for r in all_recipes]


class TestUrlImportIntegrationNoPartialRecipes:
    """Integration tests verifying no partial recipes are left in database after failures."""

    def test_url_import_missing_name_no_partial_recipe(self, api_client: TestClient, unique_user: TestUser, monkeypatch):
        """Test URL import with missing name leaves NO partial recipe in database."""
        import mealie.services.scraper.recipe_scraper as recipe_scraper_module
        from mealie.services.scraper.recipe_scraper import DEFAULT_SCRAPER_STRATEGIES

        test_name = "MissingNameTestRecipe"
        test_html = f"""
        <script type="application/ld+json">
        {{
            "@context": "https://schema.org",
            "@type": "Recipe",
            "description": "A recipe without a name",
            "recipeIngredient": ["1 cup flour"],
            "recipeInstructions": [{{"@type": "HowToStep", "text": "Mix"}}]
        }}
        </script>
        """

        initial_slugs = _get_all_recipe_slugs(unique_user)

        async def mock_safe_scrape_html(url: str) -> str:
            return test_html

        monkeypatch.setattr(recipe_scraper_module, "safe_scrape_html", mock_safe_scrape_html)

        async def open_graph_override(self, url: str) -> str:
            return test_html

        for scraper_cls in DEFAULT_SCRAPER_STRATEGIES:
            monkeypatch.setattr(scraper_cls, "get_html", open_graph_override)

        async def return_empty_response(*args, **kwargs):
            return Response(200, content=b"")

        from mealie.pkgs.safehttp.transport import AsyncSafeTransport

        monkeypatch.setattr(AsyncSafeTransport, "handle_async_request", return_empty_response)

        response = api_client.post(
            api_routes.recipes_create_url,
            json={"url": "https://example.com/recipe-missing-name"},
            headers=unique_user.token,
        )

        assert response.status_code == 400
        error_data = response.json()
        assert "Recipe title is required" in error_data["detail"]["message"]

        final_slugs = _get_all_recipe_slugs(unique_user)
        assert len(final_slugs) == len(initial_slugs), (
            f"No new recipes should be created on failure. "
            f"Initial: {len(initial_slugs)}, Final: {len(final_slugs)}"
        )
        assert final_slugs == initial_slugs, "Recipe slugs should be identical before and after failed import"

    def test_url_import_empty_ingredients_no_partial_recipe(self, api_client: TestClient, unique_user: TestUser, monkeypatch):
        """Test URL import with empty ingredients leaves NO partial recipe in database."""
        import mealie.services.scraper.recipe_scraper as recipe_scraper_module
        from mealie.services.scraper.recipe_scraper import DEFAULT_SCRAPER_STRATEGIES

        test_name = "EmptyIngredientsTestRecipe"
        test_html = f"""
        <script type="application/ld+json">
        {{
            "@context": "https://schema.org",
            "@type": "Recipe",
            "name": "{test_name}",
            "description": "A recipe with no ingredients",
            "recipeIngredient": [],
            "recipeInstructions": [{{"@type": "HowToStep", "text": "Mix"}}]
        }}
        </script>
        """

        initial_slugs = _get_all_recipe_slugs(unique_user)
        initial_count = _count_recipes_by_name(unique_user, test_name)
        assert initial_count == 0, f"Test recipe '{test_name}' should not exist initially"

        async def mock_safe_scrape_html(url: str) -> str:
            return test_html

        monkeypatch.setattr(recipe_scraper_module, "safe_scrape_html", mock_safe_scrape_html)

        async def open_graph_override(self, url: str) -> str:
            return test_html

        for scraper_cls in DEFAULT_SCRAPER_STRATEGIES:
            monkeypatch.setattr(scraper_cls, "get_html", open_graph_override)

        async def return_empty_response(*args, **kwargs):
            return Response(200, content=b"")

        from mealie.pkgs.safehttp.transport import AsyncSafeTransport

        monkeypatch.setattr(AsyncSafeTransport, "handle_async_request", return_empty_response)

        response = api_client.post(
            api_routes.recipes_create_url,
            json={"url": "https://example.com/recipe-empty-ingredients"},
            headers=unique_user.token,
        )

        assert response.status_code == 400
        error_data = response.json()
        assert "Ingredients list cannot be empty" in error_data["detail"]["message"]

        final_count = _count_recipes_by_name(unique_user, test_name)
        assert final_count == 0, f"No recipe named '{test_name}' should exist after failed import"

        final_slugs = _get_all_recipe_slugs(unique_user)
        assert len(final_slugs) == len(initial_slugs), (
            f"No new recipes should be created on failure. "
            f"Initial: {len(initial_slugs)}, Final: {len(final_slugs)}"
        )

    def test_url_import_image_download_failure_no_partial_recipe(self, api_client: TestClient, unique_user: TestUser, monkeypatch):
        """Test URL import with image download failure leaves NO partial recipe in database."""
        import mealie.services.scraper.recipe_scraper as recipe_scraper_module
        from mealie.services.scraper.recipe_scraper import DEFAULT_SCRAPER_STRATEGIES

        test_name = "ImageDownloadFailureTestRecipe"
        test_html = f"""
        <script type="application/ld+json">
        {{
            "@context": "https://schema.org",
            "@type": "Recipe",
            "name": "{test_name}",
            "description": "A recipe with a bad image URL",
            "image": "https://example.com/bad-image.jpg",
            "recipeIngredient": ["1 cup flour"],
            "recipeInstructions": [{{"@type": "HowToStep", "text": "Mix"}}]
        }}
        </script>
        """

        initial_slugs = _get_all_recipe_slugs(unique_user)
        initial_count = _count_recipes_by_name(unique_user, test_name)
        assert initial_count == 0, f"Test recipe '{test_name}' should not exist initially"

        async def mock_safe_scrape_html(url: str) -> str:
            return test_html

        monkeypatch.setattr(recipe_scraper_module, "safe_scrape_html", mock_safe_scrape_html)

        async def open_graph_override(self, url: str) -> str:
            return test_html

        for scraper_cls in DEFAULT_SCRAPER_STRATEGIES:
            monkeypatch.setattr(scraper_cls, "get_html", open_graph_override)

        async def return_empty_response(*args, **kwargs):
            return Response(200, content=b"")

        from mealie.pkgs.safehttp.transport import AsyncSafeTransport

        monkeypatch.setattr(AsyncSafeTransport, "handle_async_request", return_empty_response)

        def mock_scrape_image(*args, **kwargs):
            raise Exception("Connection timeout: image server unreachable")

        monkeypatch.setattr(RecipeDataService, "scrape_image", mock_scrape_image)

        response = api_client.post(
            api_routes.recipes_create_url,
            json={"url": "https://example.com/recipe-image-failure"},
            headers=unique_user.token,
        )

        assert response.status_code == 400
        error_data = response.json()
        assert "Failed to download recipe image" in error_data["detail"]["message"]

        final_count = _count_recipes_by_name(unique_user, test_name)
        assert final_count == 0, f"No recipe named '{test_name}' should exist after failed import"

        final_slugs = _get_all_recipe_slugs(unique_user)
        assert len(final_slugs) == len(initial_slugs), (
            f"No new recipes should be created on failure. "
            f"Initial: {len(initial_slugs)}, Final: {len(final_slugs)}"
        )

    def test_url_import_scraper_exception_no_partial_recipe(self, api_client: TestClient, unique_user: TestUser, monkeypatch):
        """Test URL import with scraper raising exception leaves NO partial recipe in database."""
        test_name = "ScraperExceptionTestRecipe"
        initial_slugs = _get_all_recipe_slugs(unique_user)
        initial_count = _count_recipes_by_name(unique_user, test_name)
        assert initial_count == 0, f"Test recipe '{test_name}' should not exist initially"

        async def raise_scraper_error(*args, **kwargs):
            raise Exception("Scraper critical error: invalid HTML structure")

        monkeypatch.setattr("mealie.routes.recipe.recipe_crud_routes.create_from_html", raise_scraper_error)

        response = api_client.post(
            api_routes.recipes_create_url,
            json={"url": "https://example.com/recipe-scraper-error"},
            headers=unique_user.token,
        )

        assert response.status_code == 400
        error_data = response.json()
        assert "Scraper critical error" in error_data["detail"]["message"]

        final_count = _count_recipes_by_name(unique_user, test_name)
        assert final_count == 0, f"No recipe named '{test_name}' should exist after failed import"

        final_slugs = _get_all_recipe_slugs(unique_user)
        assert len(final_slugs) == len(initial_slugs), (
            f"No new recipes should be created on failure. "
            f"Initial: {len(initial_slugs)}, Final: {len(final_slugs)}"
        )


class TestUrlImportDuplicateSlug:
    """Tests for duplicate slug handling via URL import."""

    def test_url_import_duplicate_name_creates_new_slug_not_overwrite(
        self, api_client: TestClient, unique_user: TestUser, monkeypatch
    ):
        """Test URL import with same name as existing recipe creates new slug, does NOT overwrite existing."""
        import mealie.services.scraper.recipe_scraper as recipe_scraper_module
        from mealie.services.scraper.recipe_scraper import DEFAULT_SCRAPER_STRATEGIES

        original_name = random_string(15)
        original_description = "Original description - should not be overwritten"

        create_response = api_client.post(
            api_routes.recipes,
            json={"name": original_name},
            headers=unique_user.token,
        )
        assert create_response.status_code == 201
        original_slug = create_response.json()

        original_recipe = api_client.get(api_routes.recipes_slug(original_slug), headers=unique_user.token)
        assert original_recipe.status_code == 200
        original_recipe_data = original_recipe.json()
        original_recipe_id = original_recipe_data["id"]

        initial_slugs = _get_all_recipe_slugs(unique_user)
        assert original_slug in initial_slugs

        test_html = f"""
        <script type="application/ld+json">
        {{
            "@context": "https://schema.org",
            "@type": "Recipe",
            "name": "{original_name}",
            "description": "Malicious description - should NOT overwrite original",
            "recipeIngredient": ["1 cup flour", "2 eggs"],
            "recipeInstructions": [
                {{"@type": "HowToStep", "text": "Step 1"}},
                {{"@type": "HowToStep", "text": "Step 2"}}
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
            monkeypatch.setattr(scraper_cls, "get_html", open_graph_override)

        async def return_empty_response(*args, **kwargs):
            return Response(200, content=b"")

        from mealie.pkgs.safehttp.transport import AsyncSafeTransport

        monkeypatch.setattr(AsyncSafeTransport, "handle_async_request", return_empty_response)
        monkeypatch.setattr(RecipeDataService, "scrape_image", lambda *_: "TEST_IMAGE")

        second_response = api_client.post(
            api_routes.recipes_create_url,
            json={"url": "https://example.com/duplicate-name-recipe"},
            headers=unique_user.token,
        )

        assert second_response.status_code == 201
        second_slug = second_response.json()

        assert second_slug != original_slug, (
            f"Second recipe should have different slug. "
            f"Original: {original_slug}, Second: {second_slug}"
        )
        assert second_slug.startswith(original_slug), (
            f"Second recipe slug should start with original slug. "
            f"Original: {original_slug}, Second: {second_slug}"
        )

        original_recipe_after = api_client.get(api_routes.recipes_slug(original_slug), headers=unique_user.token)
        assert original_recipe_after.status_code == 200
        original_recipe_after_data = original_recipe_after.json()

        assert original_recipe_after_data["id"] == original_recipe_id, "Original recipe ID should not change"
        assert (
            original_recipe_after_data.get("description") != "Malicious description - should NOT overwrite original"
        ), "Original recipe description should NOT be overwritten"
        if original_recipe_after_data.get("recipeIngredient"):
            assert len(original_recipe_after_data["recipeIngredient"]) != 2, (
                "Original recipe ingredients should NOT be overwritten with new ingredients"
            )

        second_recipe = api_client.get(api_routes.recipes_slug(second_slug), headers=unique_user.token)
        assert second_recipe.status_code == 200
        second_recipe_data = second_recipe.json()

        assert second_recipe_data["name"] == original_name, "Second recipe should have the same name"
        assert second_recipe_data["description"] == "Malicious description - should NOT overwrite original", (
            "Second recipe should have the imported description"
        )
        assert len(second_recipe_data.get("recipeIngredient", [])) == 2, "Second recipe should have 2 ingredients"

        final_slugs = _get_all_recipe_slugs(unique_user)
        assert original_slug in final_slugs, "Original recipe should still exist"
        assert second_slug in final_slugs, "Second recipe should exist with new slug"
        assert len(final_slugs) == len(initial_slugs) + 1, "Should have exactly one more recipe than before"


class TestUrlImportScraperException:
    """Tests for scraper exceptions in non-stream URL import."""

    def test_url_import_scraper_returns_error_not_create_recipe(
        self, api_client: TestClient, unique_user: TestUser, monkeypatch
    ):
        """Test non-stream URL import when scraper raises exception returns error and creates NO recipe."""
        import mealie.services.scraper.recipe_scraper as recipe_scraper_module

        test_name = "ScraperErrorTestRecipe"
        initial_slugs = _get_all_recipe_slugs(unique_user)
        initial_count = _count_recipes_by_name(unique_user, test_name)
        assert initial_count == 0

        async def mock_safe_scrape_html(url: str) -> str:
            return "<html><body>No recipe data here</body></html>"

        monkeypatch.setattr(recipe_scraper_module, "safe_scrape_html", mock_safe_scrape_html)

        async def mock_scrape_raises(*args, **kwargs):
            raise exceptions.ScraperError("Scraper failed to extract any recipe data from HTML")

        monkeypatch.setattr("mealie.routes.recipe.recipe_crud_routes.create_from_html", mock_scrape_raises)

        response = api_client.post(
            api_routes.recipes_create_url,
            json={"url": "https://example.com/bad-recipe-page"},
            headers=unique_user.token,
        )

        assert response.status_code == 400
        error_data = response.json()
        assert "Scraper failed to extract any recipe data" in error_data["detail"]["message"]

        final_count = _count_recipes_by_name(unique_user, test_name)
        assert final_count == 0

        final_slugs = _get_all_recipe_slugs(unique_user)
        assert len(final_slugs) == len(initial_slugs), (
            f"No new recipes should be created when scraper fails. "
            f"Initial: {len(initial_slugs)}, Final: {len(final_slugs)}"
        )

    def test_url_import_success_creates_recipe(self, api_client: TestClient, unique_user: TestUser, monkeypatch):
        """Test successful URL import creates recipe with all expected fields."""
        import mealie.services.scraper.recipe_scraper as recipe_scraper_module
        from mealie.services.scraper.recipe_scraper import DEFAULT_SCRAPER_STRATEGIES

        test_name = "SuccessTestRecipe"
        test_description = "A successfully imported recipe"
        test_yield = "4 servings"
        test_ingredients = ["1 cup flour", "2 eggs", "1/2 cup milk"]
        test_instructions = ["Mix dry ingredients", "Add wet ingredients", "Bake at 350°F"]
        test_image_url = "https://example.com/test-image.jpg"

        initial_slugs = _get_all_recipe_slugs(unique_user)

        test_html = f"""
        <script type="application/ld+json">
        {{
            "@context": "https://schema.org",
            "@type": "Recipe",
            "name": "{test_name}",
            "description": "{test_description}",
            "image": "{test_image_url}",
            "recipeYield": "{test_yield}",
            "recipeIngredient": {json.dumps(test_ingredients)},
            "recipeInstructions": [
                {{"@type": "HowToStep", "text": "{test_instructions[0]}"}},
                {{"@type": "HowToStep", "text": "{test_instructions[1]}"}},
                {{"@type": "HowToStep", "text": "{test_instructions[2]}"}}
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
            monkeypatch.setattr(scraper_cls, "get_html", open_graph_override)

        async def return_empty_response(*args, **kwargs):
            return Response(200, content=b"")

        from mealie.pkgs.safehttp.transport import AsyncSafeTransport

        monkeypatch.setattr(AsyncSafeTransport, "handle_async_request", return_empty_response)
        monkeypatch.setattr(RecipeDataService, "scrape_image", lambda *_: "TEST_IMAGE")

        response = api_client.post(
            api_routes.recipes_create_url,
            json={"url": "https://example.com/success-recipe"},
            headers=unique_user.token,
        )

        assert response.status_code == 201
        recipe_slug = response.json()

        final_slugs = _get_all_recipe_slugs(unique_user)
        assert len(final_slugs) == len(initial_slugs) + 1, "Should have exactly one more recipe"
        assert recipe_slug in final_slugs, "New recipe slug should exist in database"

        recipe_response = api_client.get(api_routes.recipes_slug(recipe_slug), headers=unique_user.token)
        assert recipe_response.status_code == 200
        recipe_data = recipe_response.json()

        assert recipe_data["name"] == test_name
        assert recipe_data["description"] == test_description
        assert recipe_data["recipeYield"] == test_yield
        assert len(recipe_data.get("recipeIngredient", [])) == len(test_ingredients)
        assert len(recipe_data.get("recipeInstructions", [])) == len(test_instructions)


class TestUrlImportStreamError:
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
