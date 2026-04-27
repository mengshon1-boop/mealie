import { describe, expect, it, vi } from "vitest";
import type { Recipe, RecipeIngredient } from "~/lib/api/types/recipe";

interface RecipeWithScale extends Recipe {
  scale: number;
}

interface ShoppingListIngredientSection {
  sectionName: string;
  ingredients: { checked: boolean; ingredient: RecipeIngredient }[];
}

interface ShoppingListRecipeIngredientSection {
  recipeId: string;
  recipeName: string;
  recipeScale: number;
  ingredientSections: ShoppingListIngredientSection[];
  parentRecipe?: Recipe;
}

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
}): RecipeWithScale {
  return {
    id: options.id ?? null,
    slug: options.slug,
    name: options.name ?? null,
    recipeIngredient: options.ingredients ?? [],
    scale: 1,
  } as RecipeWithScale;
}

function buildIngredientSections(ingredients: { checked: boolean; ingredient: RecipeIngredient }[]): ShoppingListIngredientSection[] {
  let currentTitle = "";
  const sections = ingredients.reduce((acc, ing) => {
    if (ing.ingredient.title) {
      currentTitle = ing.ingredient.title;
    }
    if (!acc.length || currentTitle !== acc[acc.length - 1].sectionName) {
      acc.push({ sectionName: currentTitle, ingredients: [] });
    }
    acc[acc.length - 1].ingredients.push(ing);
    return acc;
  }, [] as ShoppingListIngredientSection[]);
  return sections;
}

function consolidateRecipesCoreLogic(recipes: RecipeWithScale[], getRecipeData: (slugOrId: string) => Recipe | null): ShoppingListRecipeIngredientSection[] {
  const recipeSectionMap = new Map<string, ShoppingListRecipeIngredientSection>();

  for (const recipe of recipes) {
    const recipeKey = recipe.id || recipe.slug || "";
    if (!recipeKey) {
      continue;
    }

    if (recipeSectionMap.has(recipeKey)) {
      const existingSection = recipeSectionMap.get(recipeKey);
      if (existingSection) {
        existingSection.recipeScale += recipe.scale;
      }
      continue;
    }

    let recipeData = { ...recipe };
    if (!(recipeData.id && recipeData.name && recipeData.recipeIngredient)) {
      const lookupKey = recipeData.slug || recipeData.id;
      if (!lookupKey) {
        continue;
      }
      const data = getRecipeData(lookupKey);
      if (!data?.recipeIngredient?.length) {
        continue;
      }
      recipeData = {
        ...recipeData,
        id: data.id || "",
        name: data.name || "",
        recipeIngredient: data.recipeIngredient,
      };
    } else if (!recipeData.recipeIngredient.length) {
      continue;
    }

    const ownIngs: { checked: boolean; ingredient: RecipeIngredient }[] = [];
    recipeData.recipeIngredient.forEach((ing) => {
      if (!ing.referencedRecipe) {
        ownIngs.push({
          checked: true,
          ingredient: ing,
        });
      }
    });

    recipeSectionMap.set(recipeKey, {
      recipeId: recipeData.id,
      recipeName: recipeData.name,
      recipeScale: recipeData.scale,
      ingredientSections: buildIngredientSections(ownIngs),
    });
  }

  return Array.from(recipeSectionMap.values());
}

describe("consolidateRecipesCoreLogic", () => {
  const ing1 = createMockIngredient("Flour", 2);
  const ing2 = createMockIngredient("Sugar", 1);
  const ing3 = createMockIngredient("Eggs", 3);

  it("should handle empty recipes list", () => {
    const result = consolidateRecipesCoreLogic([], () => null);
    expect(result).toEqual([]);
  });

  it("should skip recipes with neither id nor slug", () => {
    const recipe = createMockRecipe({
      id: null,
      slug: undefined,
      name: "Test Recipe",
      ingredients: [ing1],
    });
    recipe.id = null;
    recipe.slug = undefined;

    const result = consolidateRecipesCoreLogic([recipe], () => null);
    expect(result).toEqual([]);
  });

  it("should skip recipes without ingredients (from API)", () => {
    const recipe = createMockRecipe({
      id: null,
      slug: "recipe-without-ingredients",
      name: null,
      ingredients: [],
    });

    const result = consolidateRecipesCoreLogic([recipe], () => null);
    expect(result).toEqual([]);
  });

  describe("same day multiple meals", () => {
    it("should handle multiple different recipes from same day", () => {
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

      const result = consolidateRecipesCoreLogic([recipe1, recipe2], () => null);

      expect(result.length).toBe(2);
      expect(result[0].recipeName).toBe("Recipe 1");
      expect(result[0].recipeScale).toBe(1);
      expect(result[1].recipeName).toBe("Recipe 2");
      expect(result[1].recipeScale).toBe(1);
    });

    it("should handle mixed complete and incomplete recipes", () => {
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
          return fullRecipeData;
        }
        return null;
      });

      const result = consolidateRecipesCoreLogic([completeRecipe, incompleteRecipe], mockGetRecipe);

      expect(result.length).toBe(2);
      expect(result[0].recipeName).toBe("Complete Recipe");
      expect(result[1].recipeName).toBe("Full Recipe Name");
    });
  });

  describe("empty meals", () => {
    it("should filter out recipes without id or slug", () => {
      const validRecipe = createMockRecipe({
        id: "id-1",
        slug: "recipe-1",
        name: "Valid Recipe",
        ingredients: [ing1],
      });

      const invalidRecipe1 = createMockRecipe({
        id: null,
        slug: undefined,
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

      const result = consolidateRecipesCoreLogic([validRecipe, invalidRecipe1, invalidRecipe2], () => null);

      expect(result.length).toBe(1);
      expect(result[0].recipeName).toBe("Valid Recipe");
    });

    it("should filter out recipes without ingredients", () => {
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

      const result = consolidateRecipesCoreLogic([recipeWithIngredients, recipeWithoutIngredients], () => null);

      expect(result.length).toBe(1);
      expect(result[0].recipeName).toBe("Has Ingredients");
    });
  });

  describe("duplicate recipes", () => {
    it("should merge duplicate recipes using id as key", () => {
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

      const result = consolidateRecipesCoreLogic([recipe1, recipe2], () => null);

      expect(result.length).toBe(1);
      expect(result[0].recipeName).toBe("Recipe 1");
      expect(result[0].recipeScale).toBe(2);
    });

    it("should merge duplicate recipes using slug as key when id is null", () => {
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

      const mockGetRecipe = vi.fn(() => fullRecipeData);

      const result = consolidateRecipesCoreLogic([recipe1, recipe2], mockGetRecipe);

      expect(result.length).toBe(1);
      expect(result[0].recipeName).toBe("Full Recipe");
      expect(result[0].recipeScale).toBe(2);
    });

    it("should merge duplicate recipes when only first needs API lookup", () => {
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
          return fullRecipeData;
        }
        return null;
      });

      const result = consolidateRecipesCoreLogic([incompleteRecipe, completeRecipe], mockGetRecipe);

      expect(result.length).toBe(1);
      expect(result[0].recipeScale).toBe(2);
    });

    it("should merge multiple duplicates correctly", () => {
      const recipes: RecipeWithScale[] = [];
      for (let i = 0; i < 5; i++) {
        recipes.push(createMockRecipe({
          id: "duplicate-id",
          slug: "duplicate-slug",
          name: "Duplicate Recipe",
          ingredients: [ing1],
        }));
      }

      const result = consolidateRecipesCoreLogic(recipes, () => null);

      expect(result.length).toBe(1);
      expect(result[0].recipeScale).toBe(5);
    });
  });

  describe("only id or only slug", () => {
    it("should handle recipe with only id (no slug)", () => {
      const recipe = createMockRecipe({
        id: "only-id",
        slug: undefined,
        name: "Only ID Recipe",
        ingredients: [ing1],
      });
      recipe.slug = undefined;

      const result = consolidateRecipesCoreLogic([recipe], () => null);

      expect(result.length).toBe(1);
      expect(result[0].recipeName).toBe("Only ID Recipe");
      expect(result[0].recipeScale).toBe(1);
    });

    it("should handle recipe with only slug (no id)", () => {
      const recipe = createMockRecipe({
        id: null,
        slug: "only-slug",
        name: "Only Slug Recipe",
        ingredients: [ing1, ing2],
      });

      const result = consolidateRecipesCoreLogic([recipe], () => null);

      expect(result.length).toBe(1);
      expect(result[0].recipeName).toBe("Only Slug Recipe");
    });

    it("should use slug as lookup key when id is not available", () => {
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
          return fullRecipeData;
        }
        return null;
      });

      const result = consolidateRecipesCoreLogic([recipe], mockGetRecipe);

      expect(result.length).toBe(1);
      expect(result[0].recipeName).toBe("Fetched Recipe");
      expect(mockGetRecipe).toHaveBeenCalledWith("lookup-by-slug");
    });

    it("should use id as lookup key when slug is not available", () => {
      const recipe = createMockRecipe({
        id: "lookup-by-id",
        slug: undefined,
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
          return fullRecipeData;
        }
        return null;
      });

      const result = consolidateRecipesCoreLogic([recipe], mockGetRecipe);

      expect(result.length).toBe(1);
      expect(result[0].recipeName).toBe("Fetched By ID");
      expect(mockGetRecipe).toHaveBeenCalledWith("lookup-by-id");
    });

    it("should merge recipes with same slug even if one has id and one doesn't", () => {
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
          return fullRecipeData;
        }
        return null;
      });

      const result = consolidateRecipesCoreLogic([recipeWithId, recipeWithoutId], mockGetRecipe);

      expect(result.length).toBe(1);
      expect(result[0].recipeScale).toBe(2);
    });
  });

  describe("recipe sections and scale", () => {
    it("should preserve recipe scale for single recipe", () => {
      const recipe = createMockRecipe({
        id: "id-1",
        slug: "recipe-1",
        name: "Scaled Recipe",
        ingredients: [ing1],
      });
      recipe.scale = 2.5;

      const result = consolidateRecipesCoreLogic([recipe], () => null);

      expect(result.length).toBe(1);
      expect(result[0].recipeScale).toBe(2.5);
    });

    it("should accumulate scale when merging duplicates", () => {
      const recipe1 = createMockRecipe({
        id: "id-1",
        slug: "recipe-1",
        name: "Recipe",
        ingredients: [ing1],
      });
      recipe1.scale = 1.5;

      const recipe2 = createMockRecipe({
        id: "id-1",
        slug: "recipe-1",
        name: "Recipe",
        ingredients: [ing1],
      });
      recipe2.scale = 2;

      const result = consolidateRecipesCoreLogic([recipe1, recipe2], () => null);

      expect(result.length).toBe(1);
      expect(result[0].recipeScale).toBe(3.5);
    });

    it("should generate correct ingredient sections", () => {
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

      const result = consolidateRecipesCoreLogic([recipe], () => null);

      expect(result.length).toBe(1);
      expect(result[0].ingredientSections.length).toBe(2);
      expect(result[0].ingredientSections[0].sectionName).toBe("Main Ingredients");
      expect(result[0].ingredientSections[0].ingredients.length).toBe(2);
      expect(result[0].ingredientSections[1].sectionName).toBe("Toppings");
      expect(result[0].ingredientSections[1].ingredients.length).toBe(1);
    });

    it("should preserve recipeId and recipeName", () => {
      const recipe = createMockRecipe({
        id: "test-id-123",
        slug: "test-slug",
        name: "Test Recipe Name",
        ingredients: [ing1],
      });

      const result = consolidateRecipesCoreLogic([recipe], () => null);

      expect(result.length).toBe(1);
      expect(result[0].recipeId).toBe("test-id-123");
      expect(result[0].recipeName).toBe("Test Recipe Name");
    });
  });
});
