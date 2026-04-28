from collections.abc import Awaitable, Callable
from enum import StrEnum
from re import search as regex_search
from uuid import uuid4

from fastapi import HTTPException, status
from slugify import slugify

from mealie.core import exceptions
from mealie.core.root_logger import get_logger
from mealie.lang.providers import Translator
from mealie.pkgs import cache
from mealie.schema.recipe import Recipe
from mealie.services.recipe.recipe_data_service import RecipeDataService
from mealie.services.scraper.scraped_extras import ScrapedExtras

from .recipe_scraper import RecipeScraper


class ParserErrors(StrEnum):
    BAD_RECIPE_DATA = "BAD_RECIPE_DATA"
    NO_RECIPE_DATA = "NO_RECIPE_DATA"
    CONNECTION_ERROR = "CONNECTION_ERROR"


def _validate_recipe_data(recipe: Recipe) -> None:
    """Validate that the recipe has all required fields.

    Args:
        recipe: The Recipe object to validate

    Raises:
        MissingRequiredFieldError: If name is missing or empty
        EmptyIngredientsError: If ingredients list is empty
    """
    if not recipe.name or recipe.name.strip() == "":
        raise exceptions.MissingRequiredFieldError("name", "Recipe title is required")

    if not recipe.recipe_ingredient or len(recipe.recipe_ingredient) == 0:
        raise exceptions.EmptyIngredientsError("Ingredients list cannot be empty")


async def create_from_html(
    url: str,
    translator: Translator,
    html: str | None = None,
    on_progress: Callable[[str], Awaitable[None]] | None = None,
) -> tuple[Recipe, ScrapedExtras | None]:
    """Main entry point for generating a recipe from a URL. Pass in a URL and
    a Recipe object will be returned if successful. Optionally pass in the HTML to skip fetching it.

    Args:
        url (str): a valid string representing a URL
        html (str | None): optional HTML string to skip network request. Defaults to None.
        on_progress: optional async callable invoked with a status message at each stage.

    Returns:
        Recipe: Recipe Object

    Raises:
        HTTPException: If URL is invalid or no recipe data can be scraped
        MissingRequiredFieldError: If required fields (like name) are missing
        EmptyIngredientsError: If ingredients list is empty
        ImageDownloadError: If image download fails
    """
    scraper = RecipeScraper(translator)

    if not html:
        extracted_url = regex_search(r"(https?://|www\.)[^\s]+", url)
        if not extracted_url:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, {"details": ParserErrors.BAD_RECIPE_DATA.value})
        url = extracted_url.group(0)

    new_recipe, extras = await scraper.scrape(url, html, on_progress=on_progress)

    if not new_recipe:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, {"details": ParserErrors.BAD_RECIPE_DATA.value})

    _validate_recipe_data(new_recipe)

    new_recipe.id = uuid4()
    logger = get_logger()
    logger.debug(f"Image {new_recipe.image}")

    recipe_data_service = RecipeDataService(new_recipe.id)

    try:
        if new_recipe.image:
            if isinstance(new_recipe.image, list):
                new_recipe.image = new_recipe.image[0]

            if on_progress:
                await on_progress(translator.t("recipe.create-progress.downloading-image"))
            await recipe_data_service.scrape_image(new_recipe.image)  # type: ignore

        new_recipe.slug = slugify(new_recipe.name)
        new_recipe.image = cache.new_key(4)
    except Exception as e:
        recipe_data_service.logger.exception(f"Error Scraping Image: {e}")
        raise exceptions.ImageDownloadError(f"Failed to download recipe image: {str(e)}") from e

    return new_recipe, extras
