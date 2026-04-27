import { describe, expect, it, vi } from "vitest";
import type { Recipe, RecipeIngredient } from "~/lib/api/types/recipe";
import {
  consolidateRecipes,
  buildIngredientSections,
  type RecipeWithScale,
  type ShoppingListIngredient,
  type ShoppingListIngredientSection,
  type ShoppingListRecipeIngredientSection,
} from "~/composables/shopping-list/use-consolidate-recipes";

function createMockIngredient(note: string, quantity: number = 1): RecipeIngredient {
  return {
    quantity,
    note,
    unit: null,
    food: null,
    referencedRecipe: null,
  };
}

function createMockRecipe(options: {
  id?: string | null;
  slug?: string;
  name?: string | null;
  ingredients?: RecipeIngredient[];
  scale?: number;
}): RecipeWithScale {
  return {
    id: options.id ?? null,
    slug: options.slug,
    name: options.name ?? null,
    recipeIngredient: options.ingredients ?? [],
    scale: options.scale ?? 1,
  } as RecipeWithScale;
}

describe("consolidateRecipes - core logic", () => {
  const ing1 = createMockIngredient("Flour", 2);
  const ing2 = createMockIngredient("Sugar", 1);
  const ing3 = createMockIngredient("Eggs", 3);

  describe("empty recipes", () => {
    it("should handle empty recipes list", async () => {
      const result = await consolidateRecipes([]);
      expect(result).toEqual([]);
    });

    it("should skip recipes with neither id nor slug", async () => {
      const recipe = createMockRecipe({
        id: null,
        name: "Test Recipe",
        ingredients: [ing1],
      });
      recipe.id = null;
      recipe.slug = undefined;

      const result = await consolidateRecipes([recipe]);
      expect(result).toEqual([]);
    });

    it("should skip recipes with empty id and empty slug", async () => {
      const recipe = createMockRecipe({
        id: null,
        slug: "",
        name: "Empty Slug Recipe",
        ingredients: [ing3],
      });

      const result = await consolidateRecipes([recipe]);
      expect(result).toEqual([]);
    });
  });

  describe("same day multiple meals", () => {
    it("should handle multiple different recipes from same day", async () => {
      const recipe1 = createMockRecipe({
        id: "id-1",
        slug: "recipe-1",
        name: "Recipe 1",
        ingredients: [ing1, ing2],
      });
      const recipe2 = createMockRecipe({
        id: "id-2",
        slug: "recipe-2",
        name: "Recipe 2",
        ingredients: [ing3],
      });

      const result = await consolidateRecipes([recipe1, recipe2]);

      expect(result.length).toBe(2);
      expect(result[0].recipeName).toBe("Recipe 1");
      expect(result[0].recipeScale).toBe(1);
      expect(result[1].recipeName).toBe("Recipe 2");
      expect(result[1].recipeScale).toBe(1);
    });

    it("should handle mixed complete and incomplete recipes", async () => {
      const completeRecipe = createMockRecipe({
        id: "id-complete",
        slug: "complete-recipe",
        name: "Complete Recipe",
        ingredients: [ing1],
      });

      const incompleteRecipe = createMockRecipe({
        id: null,
        slug: "incomplete-recipe",
        name: null,
        ingredients: [],
      });

      const fullRecipeData: Recipe = {
        id: "id-incomplete",
        slug: "incomplete-recipe",
        name: "Full Recipe Name",
        recipeIngredient: [ing2, ing3],
      };

      const mockGetRecipe = vi.fn((key: string) => {
        if (key === "incomplete-recipe" || key === "id-incomplete") {
          return Promise.resolve(fullRecipeData);
        }
        return Promise.resolve(null);
      });

      const result = await consolidateRecipes([completeRecipe, incompleteRecipe], {
        getRecipe: mockGetRecipe,
      });

      expect(result.length).toBe(2);
      expect(result[0].recipeName).toBe("Complete Recipe");
      expect(result[1].recipeName).toBe("Full Recipe Name");
    });
  });

  describe("empty meals", () => {
    it("should filter out recipes without id or slug", async () => {
      const validRecipe = createMockRecipe({
        id: "id-1",
        slug: "recipe-1",
        name: "Valid Recipe",
        ingredients: [ing1],
      });

      const invalidRecipe1 = createMockRecipe({
        id: null,
        name: "No Id or Slug",
        ingredients: [ing2],
      });
      invalidRecipe1.id = null;
      invalidRecipe1.slug = undefined;

      const invalidRecipe2 = createMockRecipe({
        id: null,
        slug: "",
        name: "Empty Slug",
        ingredients: [ing3],
      });

      const result = await consolidateRecipes([validRecipe, invalidRecipe1, invalidRecipe2]);

      expect(result.length).toBe(1);
      expect(result[0].recipeName).toBe("Valid Recipe");
    });

    it("should filter out recipes without ingredients", async () => {
      const recipeWithIngredients = createMockRecipe({
        id: "id-with-ingredients",
        slug: "recipe-with-ingredients",
        name: "Has Ingredients",
        ingredients: [ing1],
      });

      const recipeWithoutIngredients = createMockRecipe({
        id: "id-no-ingredients",
        slug: "recipe-no-ingredients",
        name: "No Ingredients",
        ingredients: [],
      });

      const result = await consolidateRecipes([recipeWithIngredients, recipeWithoutIngredients]);

      expect(result.length).toBe(1);
      expect(result[0].recipeName).toBe("Has Ingredients");
    });

    it("should filter out recipes whose API returns no ingredients", async () => {
      const incompleteRecipe = createMockRecipe({
        id: null,
        slug: "incomplete-recipe",
        name: null,
        ingredients: [],
      });

      const emptyRecipeData: Recipe = {
        id: "id-empty",
        slug: "incomplete-recipe",
        name: "Empty Recipe",
        recipeIngredient: [],
      };

      const mockGetRecipe = vi.fn(() => Promise.resolve(emptyRecipeData));

      const result = await consolidateRecipes([incompleteRecipe], {
        getRecipe: mockGetRecipe,
      });

      expect(result.length).toBe(0);
    });
  });

  describe("duplicate recipes", () => {
    it("should merge duplicate recipes using id as key", async () => {
      const recipe1 = createMockRecipe({
        id: "id-1",
        slug: "recipe-1",
        name: "Recipe 1",
        ingredients: [ing1],
      });
      const recipe2 = createMockRecipe({
        id: "id-1",
        slug: "recipe-1",
        name: "Recipe 1",
        ingredients: [ing1],
      });

      const result = await consolidateRecipes([recipe1, recipe2]);

      expect(result.length).toBe(1);
      expect(result[0].recipeName).toBe("Recipe 1");
      expect(result[0].recipeScale).toBe(2);
    });

    it("should merge duplicate recipes using slug as key when id is null", async () => {
      const recipe1 = createMockRecipe({
        id: null,
        slug: "recipe-slug",
        name: null,
        ingredients: [],
      });

      const recipe2 = createMockRecipe({
        id: null,
        slug: "recipe-slug",
        name: null,
        ingredients: [],
      });

      const fullRecipeData: Recipe = {
        id: "actual-id",
        slug: "recipe-slug",
        name: "Full Recipe",
        recipeIngredient: [ing1, ing2],
      };

      const mockGetRecipe = vi.fn(() => Promise.resolve(fullRecipeData));

      const result = await consolidateRecipes([recipe1, recipe2], {
        getRecipe: mockGetRecipe,
      });

      expect(result.length).toBe(1);
      expect(result[0].recipeName).toBe("Full Recipe");
      expect(result[0].recipeScale).toBe(2);
    });

    it("should merge duplicate recipes when only first needs API lookup", async () => {
      const incompleteRecipe = createMockRecipe({
        id: null,
        slug: "shared-slug",
        name: null,
        ingredients: [],
      });

      const completeRecipe = createMockRecipe({
        id: "actual-id",
        slug: "shared-slug",
        name: "Complete Recipe",
        ingredients: [ing1, ing2],
      });

      const fullRecipeData: Recipe = {
        id: "actual-id",
        slug: "shared-slug",
        name: "Full Recipe From API",
        recipeIngredient: [ing1, ing2],
      };

      const mockGetRecipe = vi.fn((key: string) => {
        if (key === "shared-slug" || key === "actual-id") {
          return Promise.resolve(fullRecipeData);
        }
        return Promise.resolve(null);
      });

      const result = await consolidateRecipes([incompleteRecipe, completeRecipe], {
        getRecipe: mockGetRecipe,
      });

      expect(result.length).toBe(1);
      expect(result[0].recipeScale).toBe(2);
    });

    it("should merge multiple duplicates correctly", async () => {
      const recipes: RecipeWithScale[] = [];
      for (let i = 0; i < 5; i++) {
        recipes.push(
          createMockRecipe({
            id: "duplicate-id",
            slug: "duplicate-slug",
            name: "Duplicate Recipe",
            ingredients: [ing1],
          })
        );
      }

      const result = await consolidateRecipes(recipes);

      expect(result.length).toBe(1);
      expect(result[0].recipeScale).toBe(5);
    });

    it("should merge recipes with same id even if slug differs", async () => {
      const recipe1 = createMockRecipe({
        id: "same-id",
        slug: "slug-1",
        name: "Recipe 1",
        ingredients: [ing1],
      });

      const recipe2 = createMockRecipe({
        id: "same-id",
        slug: "slug-2",
        name: "Recipe 2",
        ingredients: [ing2],
      });

      const result = await consolidateRecipes([recipe1, recipe2]);

      expect(result.length).toBe(1);
      expect(result[0].recipeScale).toBe(2);
    });

    it("should merge recipes with same slug even if one has id and one doesn't", async () => {
      const recipeWithId = createMockRecipe({
        id: "shared-id",
        slug: "shared-slug",
        name: "With ID",
        ingredients: [ing1],
      });

      const recipeWithoutId = createMockRecipe({
        id: null,
        slug: "shared-slug",
        name: null,
        ingredients: [],
      });

      const fullRecipeData: Recipe = {
        id: "shared-id",
        slug: "shared-slug",
        name: "Full Recipe",
        recipeIngredient: [ing1],
      };

      const mockGetRecipe = vi.fn((key: string) => {
        if (key === "shared-slug" || key === "shared-id") {
          return Promise.resolve(fullRecipeData);
        }
        return Promise.resolve(null);
      });

      const result = await consolidateRecipes([recipeWithId, recipeWithoutId], {
        getRecipe: mockGetRecipe,
      });

      expect(result.length).toBe(1);
      expect(result[0].recipeScale).toBe(2);
    });
  });

  describe("only id or only slug", () => {
    it("should handle recipe with only id (no slug)", async () => {
      const recipe = createMockRecipe({
        id: "only-id",
        name: "Only ID Recipe",
        ingredients: [ing1],
      });
      recipe.slug = undefined;

      const result = await consolidateRecipes([recipe]);

      expect(result.length).toBe(1);
      expect(result[0].recipeName).toBe("Only ID Recipe");
      expect(result[0].recipeScale).toBe(1);
    });

    it("should handle recipe with only slug (no id)", async () => {
      const recipe = createMockRecipe({
        id: null,
        slug: "only-slug",
        name: "Only Slug Recipe",
        ingredients: [ing1, ing2],
      });

      const result = await consolidateRecipes([recipe]);

      expect(result.length).toBe(1);
      expect(result[0].recipeName).toBe("Only Slug Recipe");
    });

    it("should use slug as lookup key when id is not available", async () => {
      const recipe = createMockRecipe({
        id: null,
        slug: "lookup-by-slug",
        name: null,
        ingredients: [],
      });

      const fullRecipeData: Recipe = {
        id: "fetched-id",
        slug: "lookup-by-slug",
        name: "Fetched Recipe",
        recipeIngredient: [ing1, ing2, ing3],
      };

      const mockGetRecipe = vi.fn((key: string) => {
        if (key === "lookup-by-slug") {
          return Promise.resolve(fullRecipeData);
        }
        return Promise.resolve(null);
      };

      const result = await consolidateRecipes([recipe], {
        getRecipe: mockGetRecipe,
      });

      expect(result.length).toBe(1);
      expect(result[0].recipeName).toBe("Fetched Recipe");
      expect(mockGetRecipe).toHaveBeenCalledWith("lookup-by-slug");
    });

    it("should use id as lookup key when slug is not available", async () => {
      const recipe = createMockRecipe({
        id: "lookup-by-id",
        name: null,
        ingredients: [],
      });
      recipe.slug = undefined;

      const fullRecipeData: Recipe = {
        id: "lookup-by-id",
        slug: "fetched-slug",
        name: "Fetched By ID",
        recipeIngredient: [ing1],
      };

      const mockGetRecipe = vi.fn((key: string) => {
        if (key === "lookup-by-id") {
          return Promise.resolve(fullRecipeData);
        }
        return Promise.resolve(null);
      });

      const result = await consolidateRecipes([recipe], {
        getRecipe: mockGetRecipe,
      });

      expect(result.length).toBe(1);
      expect(result[0].recipeName).toBe("Fetched By ID");
      expect(mockGetRecipe).toHaveBeenCalledWith("lookup-by-id");
    });
  });

  describe("recipe sections and scale", () => {
    it("should preserve recipe scale for single recipe", async () => {
      const recipe = createMockRecipe({
        id: "id-1",
        slug: "recipe-1",
        name: "Scaled Recipe",
        ingredients: [ing1],
        scale: 2.5,
      });

      const result = await consolidateRecipes([recipe]);

      expect(result.length).toBe(1);
      expect(result[0].recipeScale).toBe(2.5);
    });

    it("should accumulate scale when merging duplicates", async () => {
      const recipe1 = createMockRecipe({
        id: "id-1",
        slug: "recipe-1",
        name: "Recipe",
        ingredients: [ing1],
        scale: 1.5,
      });

      const recipe2 = createMockRecipe({
        id: "id-1",
        slug: "recipe-1",
        name: "Recipe",
        ingredients: [ing1],
        scale: 2,
      });

      const result = await consolidateRecipes([recipe1, recipe2]);

      expect(result.length).toBe(1);
      expect(result[0].recipeScale).toBe(3.5);
    });

    it("should generate correct ingredient sections", async () => {
      const titledIng1: RecipeIngredient = {
        ...ing1,
        title: "Main Ingredients",
      };
      const titledIng2: RecipeIngredient = {
        ...ing2,
        title: "Main Ingredients",
      };
      const titledIng3: RecipeIngredient = {
        ...ing3,
        title: "Toppings",
      };

      const recipe = createMockRecipe({
        id: "id-1",
        slug: "recipe-1",
        name: "Recipe With Sections",
        ingredients: [titledIng1, titledIng2, titledIng3],
      });

      const result = await consolidateRecipes([recipe]);

      expect(result.length).toBe(1);
      expect(result[0].ingredientSections.length).toBe(2);
      expect(result[0].ingredientSections[0].sectionName).toBe("Main Ingredients");
      expect(result[0].ingredientSections[0].ingredients.length).toBe(2);
      expect(result[0].ingredientSections[1].sectionName).toBe("Toppings");
      expect(result[0].ingredientSections[1].ingredients.length).toBe(1);
    });

    it("should preserve recipeId and recipeName", async () => {
      const recipe = createMockRecipe({
        id: "test-id-123",
        slug: "test-slug",
        name: "Test Recipe Name",
        ingredients: [ing1],
      });

      const result = await consolidateRecipes([recipe]);

      expect(result.length).toBe(1);
      expect(result[0].recipeId).toBe("test-id-123");
      expect(result[0].recipeName).toBe("Test Recipe Name");
    });

    it("should use fetched recipeId from API", async () => {
      const incompleteRecipe = createMockRecipe({
        id: null,
        slug: "incomplete-slug",
        name: null,
        ingredients: [],
      });

      const fullRecipeData: Recipe = {
        id: "api-id",
        slug: "incomplete-slug",
        name: "API Recipe",
        recipeIngredient: [ing1],
      };

      const mockGetRecipe = vi.fn(() => Promise.resolve(fullRecipeData));

      const result = await consolidateRecipes([incompleteRecipe], {
        getRecipe: mockGetRecipe,
      });

      expect(result.length).toBe(1);
      expect(result[0].recipeId).toBe("api-id");
      expect(result[0].recipeName).toBe("API Recipe");
    });
  });

  describe("day menu integration", () => {
    it("should handle typical day menu: 3 meals with different recipes", async () => {
      const breakfastRecipe = createMockRecipe({
        id: "breakfast-id",
        slug: "oatmeal",
        name: "Oatmeal",
        ingredients: [createMockIngredient("Oats", 1), createMockIngredient("Milk", 2)],
      });

      const lunchRecipe = createMockRecipe({
        id: "lunch-id",
        slug: "salad",
        name: "Salad",
        ingredients: [createMockIngredient("Lettuce", 1), createMockIngredient("Tomatoes", 3)],
      });

      const dinnerRecipe = createMockRecipe({
        id: "dinner-id",
        slug: "pasta",
        name: "Pasta",
        ingredients: [createMockIngredient("Noodles", 2), createMockIngredient("Sauce", 1)],
      });

      const result = await consolidateRecipes([breakfastRecipe, lunchRecipe, dinnerRecipe]);

      expect(result.length).toBe(3);
      expect(result.map((r) => r.recipeName)).toContain("Oatmeal");
      expect(result.map((r) => r.recipeName)).toContain("Salad");
      expect(result.map((r) => r.recipeName)).toContain("Pasta");
    });

    it("should handle day menu with duplicate recipes (e.g., two pasta for lunch and dinner)", async () => {
      const breakfastRecipe = createMockRecipe({
        id: "breakfast-id",
        slug: "eggs",
        name: "Eggs",
        ingredients: [createMockIngredient("Eggs", 2)],
      });

      const lunchPasta = createMockRecipe({
        id: "pasta-id",
        slug: "pasta",
        name: "Pasta",
        ingredients: [createMockIngredient("Noodles", 2), createMockIngredient("Sauce", 1)],
      });

      const dinnerPasta = createMockRecipe({
        id: "pasta-id",
        slug: "pasta",
        name: "Pasta",
        ingredients: [createMockIngredient("Noodles", 2), createMockIngredient("Sauce", 1)],
      });

      const result = await consolidateRecipes([breakfastRecipe, lunchPasta, dinnerPasta]);

      expect(result.length).toBe(2);

      const pastaSection = result.find((r) => r.recipeName === "Pasta");
      expect(pastaSection).toBeDefined();
      expect(pastaSection?.recipeScale).toBe(2);

      const eggsSection = result.find((r) => r.recipeName === "Eggs");
      expect(eggsSection).toBeDefined();
      expect(eggsSection?.recipeScale).toBe(1);
    });

    it("should handle day menu with mixed complete and incomplete recipe data", async () => {
      const completeRecipe = createMockRecipe({
        id: "complete-id",
        slug: "complete-recipe",
        name: "Complete Recipe",
        ingredients: [createMockIngredient("Ingredient A", 1)],
      });

      const incompleteRecipe1 = createMockRecipe({
        id: null,
        slug: "incomplete-1",
        name: null,
        ingredients: [],
      });

      const incompleteRecipe2 = createMockRecipe({
        id: null,
        slug: "incomplete-2",
        name: null,
        ingredients: [],
      });

      const recipeData1: Recipe = {
        id: "api-id-1",
        slug: "incomplete-1",
        name: "From API 1",
        recipeIngredient: [createMockIngredient("API Ingredient 1", 2)],
      };

      const recipeData2: Recipe = {
        id: "api-id-2",
        slug: "incomplete-2",
        name: "From API 2",
        recipeIngredient: [createMockIngredient("API Ingredient 2", 3)],
      };

      const mockGetRecipe = vi.fn((key: string) => {
        if (key === "incomplete-1" || key === "api-id-1") {
          return Promise.resolve(recipeData1);
        }
        if (key === "incomplete-2" || key === "api-id-2") {
          return Promise.resolve(recipeData2);
        }
        return Promise.resolve(null);
      });

      const result = await consolidateRecipes([completeRecipe, incompleteRecipe1, incompleteRecipe2], {
        getRecipe: mockGetRecipe,
      });

      expect(result.length).toBe(3);
      expect(result.map((r) => r.recipeName)).toContain("Complete Recipe");
      expect(result.map((r) => r.recipeName)).toContain("From API 1");
      expect(result.map((r) => r.recipeName)).toContain("From API 2");
    });

    it("should handle day menu with empty meals filtered out", async () => {
      const validRecipe = createMockRecipe({
        id: "valid-id",
        slug: "valid-recipe",
        name: "Valid Recipe",
        ingredients: [createMockIngredient("Valid Ingredient", 1)],
      });

      const emptyMeal1 = createMockRecipe({
        id: null,
        name: "Empty Meal 1",
        ingredients: [createMockIngredient("No ID", 1)],
      });
      emptyMeal1.id = null;
      emptyMeal1.slug = undefined;

      const emptyMeal2 = createMockRecipe({
        id: null,
        slug: "",
        name: "Empty Meal 2",
        ingredients: [createMockIngredient("No Slug", 1)],
      });

      const result = await consolidateRecipes([validRecipe, emptyMeal1, emptyMeal2]);

      expect(result.length).toBe(1);
      expect(result[0].recipeName).toBe("Valid Recipe");
    });
  });
});

describe("buildIngredientSections", () => {
  it("should handle empty ingredients", () => {
    const result = buildIngredientSections([]);
    expect(result).toEqual([]);
  });

  it("should group ingredients by title", () => {
    const ing1: ShoppingListIngredient = {
      checked: true,
      ingredient: { note: "A", quantity: 1, title: "Section 1" } as RecipeIngredient,
    };
    const ing2: ShoppingListIngredient = {
      checked: true,
      ingredient: { note: "B", quantity: 2, title: "Section 1" } as RecipeIngredient,
    };
    const ing3: ShoppingListIngredient = {
      checked: true,
      ingredient: { note: "C", quantity: 3, title: "Section 2" } as RecipeIngredient,
    };

    const result = buildIngredientSections([ing1, ing2, ing3]);

    expect(result.length).toBe(2);
    expect(result[0].sectionName).toBe("Section 1");
    expect(result[0].ingredients.length).toBe(2);
    expect(result[1].sectionName).toBe("Section 2");
    expect(result[1].ingredients.length).toBe(1);
  });

  it("should handle ingredients without title", () => {
    const ing1: ShoppingListIngredient = {
      checked: true,
      ingredient: { note: "A", quantity: 1 } as RecipeIngredient,
    };
    const ing2: ShoppingListIngredient = {
      checked: true,
      ingredient: { note: "B", quantity: 2 } as RecipeIngredient,
    };

    const result = buildIngredientSections([ing1, ing2]);

    expect(result.length).toBe(1);
    expect(result[0].sectionName).toBe("");
    expect(result[0].ingredients.length).toBe(2);
  });
});
