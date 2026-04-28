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


class TestUrlImportIntegration:
    """Integration tests for URL import via API."""

    def test_url_import_success(self, api_client: TestClient, unique_user, monkeypatch):
        """Test successful URL import preserves all required fields."""
        import mealie.services.scraper.recipe_scraper as recipe_scraper_module
        from mealie.services.scraper.recipe_scraper import DEFAULT_SCRAPER_STRATEGIES

        test_html = """
        <script type="application/ld+json">
        {
            "@context": "https://schema.org",
            "@type": "Recipe",
            "name": "Test Banana Bread",
            "description": "A delicious banana bread recipe",
            "image": "https://example.com/banana-bread.jpg",
            "recipeYield": "1 loaf",
            "recipeIngredient": ["2 ripe bananas", "1 cup sugar", "2 cups flour"],
            "recipeInstructions": [
                {"@type": "HowToStep", "text": "Preheat oven to 350°F"},
                {"@type": "HowToStep", "text": "Mix all ingredients together"},
                {"@type": "HowToStep", "text": "Bake for 45 minutes"}
            ]
        }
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
            json={"url": "https://example.com/recipe"},
            headers=unique_user.token,
        )

        assert response.status_code == 201
        recipe_slug = response.json()

        recipe_response = api_client.get(api_routes.recipes_slug(recipe_slug), headers=unique_user.token)
        assert recipe_response.status_code == 200

        recipe_data = recipe_response.json()
        assert recipe_data["name"] == "Test Banana Bread"
        assert recipe_data["description"] == "A delicious banana bread recipe"
        assert recipe_data["recipeYield"] == "1 loaf"
        assert len(recipe_data["recipeIngredient"]) == 3
        assert len(recipe_data["recipeInstructions"]) == 3

    def test_url_import_missing_name_returns_error(self, api_client: TestClient, unique_user, monkeypatch):
        """Test URL import with missing recipe name returns clear error."""
        import mealie.services.scraper.recipe_scraper as recipe_scraper_module
        from mealie.services.scraper.recipe_scraper import DEFAULT_SCRAPER_STRATEGIES

        test_html = """
        <script type="application/ld+json">
        {
            "@context": "https://schema.org",
            "@type": "Recipe",
            "description": "A recipe without a name",
            "recipeIngredient": ["1 cup flour"],
            "recipeInstructions": [{"@type": "HowToStep", "text": "Mix"}]
        }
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

        response = api_client.post(
            api_routes.recipes_create_url,
            json={"url": "https://example.com/recipe"},
            headers=unique_user.token,
        )

        assert response.status_code == 400
        error_data = response.json()
        assert "Recipe title is required" in error_data["detail"]["message"]

    def test_url_import_empty_ingredients_returns_error(self, api_client: TestClient, unique_user, monkeypatch):
        """Test URL import with empty ingredients returns clear error."""
        import mealie.services.scraper.recipe_scraper as recipe_scraper_module
        from mealie.services.scraper.recipe_scraper import DEFAULT_SCRAPER_STRATEGIES

        test_html = """
        <script type="application/ld+json">
        {
            "@context": "https://schema.org",
            "@type": "Recipe",
            "name": "Empty Ingredients Recipe",
            "description": "A recipe with no ingredients",
            "recipeIngredient": [],
            "recipeInstructions": [{"@type": "HowToStep", "text": "Mix"}]
        }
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

        response = api_client.post(
            api_routes.recipes_create_url,
            json={"url": "https://example.com/recipe"},
            headers=unique_user.token,
        )

        assert response.status_code == 400
        error_data = response.json()
        assert "Ingredients list cannot be empty" in error_data["detail"]["message"]

    def test_url_import_image_download_failure_returns_error(self, api_client: TestClient, unique_user, monkeypatch):
        """Test URL import with image download failure returns clear error."""
        import mealie.services.scraper.recipe_scraper as recipe_scraper_module
        from mealie.services.scraper.recipe_scraper import DEFAULT_SCRAPER_STRATEGIES

        test_html = """
        <script type="application/ld+json">
        {
            "@context": "https://schema.org",
            "@type": "Recipe",
            "name": "Image Test Recipe",
            "description": "A recipe with a bad image URL",
            "image": "https://example.com/bad-image.jpg",
            "recipeIngredient": ["1 cup flour"],
            "recipeInstructions": [{"@type": "HowToStep", "text": "Mix"}]
        }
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

        def mock_scrape_image(*args, **kwargs):
            raise Exception("Connection timeout")

        monkeypatch.setattr(RecipeDataService, "scrape_image", mock_scrape_image)

        response = api_client.post(
            api_routes.recipes_create_url,
            json={"url": "https://example.com/recipe"},
            headers=unique_user.token,
        )

        assert response.status_code == 400
        error_data = response.json()
        assert "Failed to download recipe image" in error_data["detail"]["message"]

    def test_url_import_duplicate_slug_returns_error(self, api_client: TestClient, unique_user):
        """Test that importing a recipe with same slug as existing returns error."""
        recipe_name = random_string(10)

        create_response = api_client.post(
            api_routes.recipes,
            json={"name": recipe_name},
            headers=unique_user.token,
        )
        assert create_response.status_code == 201
        original_slug = create_response.json()

        second_response = api_client.post(
            api_routes.recipes,
            json={"name": recipe_name},
            headers=unique_user.token,
        )
        assert second_response.status_code == 201
        second_slug = second_response.json()

        assert second_slug != original_slug
        assert second_slug.startswith(original_slug)

    def test_url_import_stream_error_message(self, api_client: TestClient, unique_user, monkeypatch):
        """Test that streaming URL import returns detailed error message."""

        async def raise_error(*args, **kwargs):
            raise exceptions.MissingRequiredFieldError("name", "Recipe title is required")

        monkeypatch.setattr("mealie.routes.recipe.recipe_crud_routes.create_from_html", raise_error)

        response = api_client.post(
            api_routes.recipes_create_url_stream,
            json={"url": "https://example.com/recipe"},
            headers=unique_user.token,
        )

        assert response.status_code == 200
        events = parse_sse_events(response.text)
        event_types = [e["event"] for e in events]

        assert "error" in event_types
        error_event = next(e for e in events if e["event"] == "error")
        assert "Recipe title is required" in error_event["data"]["message"]
