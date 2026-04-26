import json
import re
from pathlib import Path

import pytest
from recipe_scrapers import scrape_html

from mealie.lang.providers import get_locale_provider
from mealie.services.scraper import cleaner
from mealie.services.scraper.scraper_strategies import RecipeScraperOpenGraph, RecipeScraperPackage
from tests import data as test_data

# https://github.com/django/django/blob/stable/1.3.x/django/core/validators.py#L45
url_validation_regex = re.compile(
    r"^(?:http|ftp)s?://"  # http:// or https://
    r"(?:(?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+(?:[A-Z]{2,6}\.?|[A-Z0-9-]{2,}\.?)|"  # domain...
    r"localhost|"  # localhost...
    r"\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})"  # ...or ip
    r"(?::\d+)?"  # optional port
    r"(?:/?|[/?]\S+)$",
    re.IGNORECASE,
)

test_cleaner_data = [
    (test_data.json_best_homemade_salsa_recipe, 2),
    (test_data.json_blue_cheese_stuffed_turkey_meatballs_with_raspberry_balsamic_glaze_2, 3),
    (test_data.json_bon_appetit, 8),
    (test_data.json_chunky_apple_cake, 4),
    (test_data.json_dairy_free_impossible_pumpkin_pie, 7),
    (test_data.json_how_to_make_instant_pot_spaghetti, 8),
    (test_data.json_instant_pot_chicken_and_potatoes, 4),
    (test_data.json_instant_pot_kerala_vegetable_stew, 13),
    (test_data.json_jalapeno_popper_dip, 4),
    (test_data.json_microwave_sweet_potatoes_04783, 4),
    (test_data.json_moroccan_skirt_steak_with_roasted_pepper_couscous, 4),
    (test_data.json_pizza_knoblauch_champignon_paprika_vegan_html, 3),
]


@pytest.mark.parametrize("json_file,num_steps", test_cleaner_data)
def test_cleaner_clean(json_file: Path, num_steps):
    translator = get_locale_provider()
    recipe_data = cleaner.clean(json.loads(json_file.read_text()), translator)
    assert len(recipe_data.recipe_instructions or []) == num_steps


def test_html_with_recipe_data():
    path = test_data.html_healthy_pasta_bake_60759
    url = "https://www.bbc.co.uk/food/recipes/healthy_pasta_bake_60759"
    translator = get_locale_provider()

    open_graph_strategy = RecipeScraperOpenGraph(url, translator)

    recipe_data = open_graph_strategy.get_recipe_fields(path.read_text())

    assert len(recipe_data["name"]) > 10
    assert len(recipe_data["slug"]) > 10
    assert recipe_data["orgURL"] == url
    assert len(recipe_data["description"]) > 100
    assert url_validation_regex.match(recipe_data["image"])


def test_clean_scraper_preserves_notes():
    """Regression test: notes must survive the RecipeScraperPackage pipeline (previously dropped silently)."""
    ld_json = json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "Recipe",
            "name": "Test Recipe",
            "recipeIngredient": ["1 cup flour"],
            "recipeInstructions": [{"@type": "HowToStep", "text": "Mix everything together"}],
            "notes": [
                {"title": "Storage Tip", "text": "Keep refrigerated up to 3 days"},
                {"title": "Variation", "text": "Add chili flakes for extra heat"},
            ],
        }
    )
    html = RecipeScraperPackage.ld_json_to_html(ld_json)
    scraped = scrape_html(html, org_url="https://example.com", supported_only=False)
    translator = get_locale_provider()
    strategy = RecipeScraperPackage("https://example.com", translator)

    recipe, _ = strategy.clean_scraper(scraped, "https://example.com")

    assert recipe.notes is not None
    assert len(recipe.notes) == 2
    assert recipe.notes[0].title == "Storage Tip"
    assert recipe.notes[0].text == "Keep refrigerated up to 3 days"
    assert recipe.notes[1].title == "Variation"
    assert recipe.notes[1].text == "Add chili flakes for extra heat"


class TestCleanFunctionPreservesFields:
    """Test that cleaner.clean preserves important fields like recipeCategory, tools, tags, etc."""

    def test_clean_preserves_recipe_category(self):
        """Test that recipeCategory field is preserved through cleaner.clean."""
        translator = get_locale_provider()
        recipe_data = {
            "name": "Test Recipe",
            "recipeCategory": ["Dinner", "Italian", "Pasta"],
            "recipeIngredient": ["1 cup flour"],
            "recipeInstructions": [{"text": "Mix everything"}],
        }
        
        result = cleaner.clean(recipe_data, translator)
        
        assert result.recipe_category is not None
        assert len(result.recipe_category) == 3
        assert "Dinner" in result.recipe_category
        assert "Italian" in result.recipe_category
        assert "Pasta" in result.recipe_category

    def test_clean_preserves_tools(self):
        """Test that tools field is preserved through cleaner.clean."""
        translator = get_locale_provider()
        recipe_data = {
            "name": "Test Recipe",
            "tools": ["Oven", "Mixing Bowl", "Whisk"],
            "recipeIngredient": ["1 cup flour"],
            "recipeInstructions": [{"text": "Mix everything"}],
        }
        
        result = cleaner.clean(recipe_data, translator)
        
        assert result.tools is not None
        assert len(result.tools) == 3
        assert "Oven" in result.tools
        assert "Mixing Bowl" in result.tools
        assert "Whisk" in result.tools

    def test_clean_preserves_tags(self):
        """Test that tags field is preserved through cleaner.clean."""
        translator = get_locale_provider()
        recipe_data = {
            "name": "Test Recipe",
            "tags": ["Quick", "Easy", "Vegetarian"],
            "recipeIngredient": ["1 cup flour"],
            "recipeInstructions": [{"text": "Mix everything"}],
        }
        
        result = cleaner.clean(recipe_data, translator)
        
        assert result.tags is not None
        assert len(result.tags) == 3
        assert "Quick" in result.tags
        assert "Easy" in result.tags
        assert "Vegetarian" in result.tags

    def test_clean_preserves_instruction_title_and_summary(self):
        """Test that instruction title and summary are preserved through cleaner.clean."""
        translator = get_locale_provider()
        recipe_data = {
            "name": "Test Recipe",
            "recipeIngredient": ["1 cup flour"],
            "recipeInstructions": [
                {
                    "title": "Preparation",
                    "summary": "This step prepares the ingredients",
                    "text": "Mix flour with water"
                },
                {
                    "title": "Preparation",
                    "summary": "This step prepares more ingredients",
                    "text": "Add eggs to the mixture"
                },
                {
                    "title": "Cooking",
                    "summary": "This step cooks the dish",
                    "text": "Bake at 350°F"
                },
            ],
        }
        
        result = cleaner.clean(recipe_data, translator)
        
        assert result.recipe_instructions is not None
        assert len(result.recipe_instructions) == 3
        assert result.recipe_instructions[0].title == "Preparation"
        assert result.recipe_instructions[0].summary == "This step prepares the ingredients"
        assert result.recipe_instructions[1].title == "Preparation"
        assert result.recipe_instructions[1].summary == "This step prepares more ingredients"
        assert result.recipe_instructions[2].title == "Cooking"
        assert result.recipe_instructions[2].summary == "This step cooks the dish"

    def test_clean_preserves_ingredient_title_and_note(self):
        """Test that ingredient title and note are preserved through cleaner.clean."""
        translator = get_locale_provider()
        recipe_data = {
            "name": "Test Recipe",
            "recipeIngredient": [
                {
                    "title": "For the sauce",
                    "note": "chopped finely",
                    "original_text": "1 onion, chopped finely",
                    "quantity": 1,
                    "food": {"name": "onion"},
                },
                {
                    "title": "For the sauce",
                    "note": "minced",
                    "original_text": "2 cloves garlic, minced",
                    "quantity": 2,
                    "food": {"name": "garlic"},
                },
                {
                    "title": "For the pasta",
                    "note": "uncooked",
                    "original_text": "1 lb spaghetti",
                    "quantity": 1,
                    "unit": {"name": "pound"},
                    "food": {"name": "spaghetti"},
                },
            ],
            "recipeInstructions": [{"text": "Cook everything"}],
        }
        
        result = cleaner.clean(recipe_data, translator)
        
        assert result.recipe_ingredient is not None
        assert len(result.recipe_ingredient) == 3
        
        assert result.recipe_ingredient[0].title == "For the sauce"
        assert result.recipe_ingredient[0].note == "chopped finely"
        assert result.recipe_ingredient[0].original_text == "1 onion, chopped finely"
        assert result.recipe_ingredient[0].quantity == 1
        
        assert result.recipe_ingredient[1].title == "For the sauce"
        assert result.recipe_ingredient[1].note == "minced"
        
        assert result.recipe_ingredient[2].title == "For the pasta"
        assert result.recipe_ingredient[2].note == "uncooked"

    def test_clean_preserves_markdown_in_instructions(self):
        """Test that markdown formatting is preserved in instruction text through cleaner.clean."""
        translator = get_locale_provider()
        markdown_text = """
**Ingredients:**
- 1 cup flour
- 2 eggs
- *1/2 cup milk*

## Instructions
1. Mix everything together
2. Bake at 350°F for 20 minutes
        """.strip()
        
        recipe_data = {
            "name": "Test Recipe",
            "recipeIngredient": ["1 cup flour"],
            "recipeInstructions": [{"text": markdown_text}],
        }
        
        result = cleaner.clean(recipe_data, translator)
        
        assert result.recipe_instructions is not None
        assert len(result.recipe_instructions) == 1
        instruction_text = result.recipe_instructions[0].text
        assert "**Ingredients:**" in instruction_text
        assert "- 1 cup flour" in instruction_text
        assert "*1/2 cup milk*" in instruction_text
        assert "## Instructions" in instruction_text

    def test_clean_preserves_empty_lists(self):
        """Test that empty lists are preserved (not replaced with defaults) through cleaner.clean."""
        translator = get_locale_provider()
        recipe_data = {
            "name": "Test Recipe",
            "recipeIngredient": [],
            "recipeInstructions": [],
            "recipeCategory": [],
            "tags": [],
            "tools": [],
        }
        
        result = cleaner.clean(recipe_data, translator)
        
        assert result.recipe_ingredient == []
        assert result.recipe_instructions == []
        assert result.recipe_category == []
        assert result.tags == []
        assert result.tools == []
