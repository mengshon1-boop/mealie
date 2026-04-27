import { describe, test, expect } from "vitest";
import { computed, reactive } from "vue";

interface Recipe {
  id: string;
  slug: string;
  name: string;
  [key: string]: any;
}

interface Meal {
  recipe?: Recipe | null;
  scale?: number;
  [key: string]: any;
}

interface DayMeals {
  meals: Meal[];
  [key: string]: any;
}

interface RecipeWithScale extends Recipe {
  scale: number;
}

interface RecipeIngredientSection {
  recipeId: string;
  recipeName: string;
  recipeScale: number;
  [key: string]: any;
}

function extractWeekRecipesWithScales(mealsByDate: DayMeals[]): RecipeWithScale[] {
  const allRecipes: RecipeWithScale[] = [];
  for (const day of mealsByDate) {
    for (const meal of day.meals) {
      if (meal.recipe) {
        allRecipes.push({
          ...meal.recipe,
          scale: (meal as any).scale || 1,
        });
      }
    }
  }
  return allRecipes;
}

function consolidateRecipesScale(recipes: RecipeWithScale[]): RecipeIngredientSection[] {
  const recipeSectionMap = new Map<string, RecipeIngredientSection>();

  for (const recipe of recipes) {
    if (!recipe.slug) {
      continue;
    }

    if (recipeSectionMap.has(recipe.slug)) {
      const existingSection = recipeSectionMap.get(recipe.slug);
      if (existingSection) {
        existingSection.recipeScale += recipe.scale;
      }
      continue;
    }

    recipeSectionMap.set(recipe.slug, {
      recipeId: recipe.id,
      recipeName: recipe.name,
      recipeScale: recipe.scale,
    });
  }

  return Array.from(recipeSectionMap.values());
}

describe("Meal Planner Scale to Shopping List", () => {
  const createRecipe = (id: string, name: string, slug: string): Recipe => ({
    id,
    slug,
    name,
    recipeIngredient: [
      { quantity: 2, note: `${name} Ingredient 1` },
      { quantity: 1, note: `${name} Ingredient 2` },
    ],
  });

  const recipeA = createRecipe("recipe-1", "Recipe A", "recipe-a");
  const recipeB = createRecipe("recipe-2", "Recipe B", "recipe-b");

  describe("weekRecipesWithScales logic", () => {
    test("single recipe with custom scale should pass scale correctly", () => {
      const mealsByDate: DayMeals[] = [
        {
          meals: [
            {
              recipe: recipeA,
              scale: 2.5,
            },
          ],
        },
      ];

      const result = extractWeekRecipesWithScales(mealsByDate);

      expect(result.length).toBe(1);
      expect(result[0].id).toBe("recipe-1");
      expect(result[0].scale).toBe(2.5);
    });

    test("single recipe with default scale (not set) should use 1", () => {
      const mealsByDate: DayMeals[] = [
        {
          meals: [
            {
              recipe: recipeA,
            },
          ],
        },
      ];

      const result = extractWeekRecipesWithScales(mealsByDate);

      expect(result.length).toBe(1);
      expect(result[0].scale).toBe(1);
    });

    test("recipe with scale explicitly set to 1 should pass scale=1", () => {
      const mealsByDate: DayMeals[] = [
        {
          meals: [
            {
              recipe: recipeA,
              scale: 1,
            },
          ],
        },
      ];

      const result = extractWeekRecipesWithScales(mealsByDate);

      expect(result.length).toBe(1);
      expect(result[0].scale).toBe(1);
    });

    test("multiple recipes in same day should all pass their scales", () => {
      const mealsByDate: DayMeals[] = [
        {
          meals: [
            {
              recipe: recipeA,
              scale: 2,
            },
            {
              recipe: recipeB,
              scale: 3,
            },
          ],
        },
      ];

      const result = extractWeekRecipesWithScales(mealsByDate);

      expect(result.length).toBe(2);
      expect(result[0].id).toBe("recipe-1");
      expect(result[0].scale).toBe(2);
      expect(result[1].id).toBe("recipe-2");
      expect(result[1].scale).toBe(3);
    });

    test("same recipe multiple times in same day (duplicate) keeps separate entries (before consolidation)", () => {
      const mealsByDate: DayMeals[] = [
        {
          meals: [
            {
              recipe: recipeA,
              scale: 2,
            },
            {
              recipe: recipeA,
              scale: 3,
            },
          ],
        },
      ];

      const result = extractWeekRecipesWithScales(mealsByDate);

      expect(result.length).toBe(2);
      expect(result[0].id).toBe("recipe-1");
      expect(result[0].scale).toBe(2);
      expect(result[1].id).toBe("recipe-1");
      expect(result[1].scale).toBe(3);
    });

    test("same recipe on different days keeps separate entries (before consolidation)", () => {
      const mealsByDate: DayMeals[] = [
        {
          meals: [
            {
              recipe: recipeA,
              scale: 1.5,
            },
          ],
        },
        {
          meals: [
            {
              recipe: recipeA,
              scale: 2.5,
            },
          ],
        },
        {
          meals: [
            {
              recipe: recipeA,
              scale: 1,
            },
          ],
        },
      ];

      const result = extractWeekRecipesWithScales(mealsByDate);

      expect(result.length).toBe(3);
      expect(result[0].scale).toBe(1.5);
      expect(result[1].scale).toBe(2.5);
      expect(result[2].scale).toBe(1);
    });

    test("meals without recipe are skipped", () => {
      const mealsByDate: DayMeals[] = [
        {
          meals: [
            {
              recipe: null,
              scale: 5,
            },
            {
              recipe: undefined,
            },
            {
              recipe: recipeA,
              scale: 2,
            },
          ],
        },
      ];

      const result = extractWeekRecipesWithScales(mealsByDate);

      expect(result.length).toBe(1);
      expect(result[0].id).toBe("recipe-1");
      expect(result[0].scale).toBe(2);
    });
  });

  describe("RecipeDialogAddToShoppingList scale consolidation", () => {
    test("single recipe with custom scale preserves scale", () => {
      const recipes: RecipeWithScale[] = [
        { ...recipeA, scale: 2.5 },
      ];

      const result = consolidateRecipesScale(recipes);

      expect(result.length).toBe(1);
      expect(result[0].recipeId).toBe("recipe-1");
      expect(result[0].recipeScale).toBe(2.5);
    });

    test("default scale (1) is preserved", () => {
      const recipes: RecipeWithScale[] = [
        { ...recipeA, scale: 1 },
      ];

      const result = consolidateRecipesScale(recipes);

      expect(result.length).toBe(1);
      expect(result[0].recipeScale).toBe(1);
    });

    test("same recipe duplicate in same day - scales are added together", () => {
      const recipes: RecipeWithScale[] = [
        { ...recipeA, scale: 2 },
        { ...recipeA, scale: 3 },
      ];

      const result = consolidateRecipesScale(recipes);

      expect(result.length).toBe(1);
      expect(result[0].recipeId).toBe("recipe-1");
      expect(result[0].recipeScale).toBe(5);
    });

    test("same recipe on multiple days - scales are accumulated", () => {
      const recipes: RecipeWithScale[] = [
        { ...recipeA, scale: 1.5 },
        { ...recipeA, scale: 2.5 },
        { ...recipeA, scale: 1 },
      ];

      const result = consolidateRecipesScale(recipes);

      expect(result.length).toBe(1);
      expect(result[0].recipeScale).toBe(5);
    });

    test("different recipes - each keeps its own scale", () => {
      const recipes: RecipeWithScale[] = [
        { ...recipeA, scale: 2 },
        { ...recipeB, scale: 3 },
      ];

      const result = consolidateRecipesScale(recipes);

      expect(result.length).toBe(2);
      
      const sectionA = result.find(r => r.recipeId === "recipe-1");
      const sectionB = result.find(r => r.recipeId === "recipe-2");
      
      expect(sectionA?.recipeScale).toBe(2);
      expect(sectionB?.recipeScale).toBe(3);
    });

    test("mixed: same recipe duplicated + different recipes", () => {
      const recipes: RecipeWithScale[] = [
        { ...recipeA, scale: 2 },
        { ...recipeB, scale: 3 },
        { ...recipeA, scale: 3 },
        { ...recipeB, scale: 1 },
      ];

      const result = consolidateRecipesScale(recipes);

      expect(result.length).toBe(2);
      
      const sectionA = result.find(r => r.recipeId === "recipe-1");
      const sectionB = result.find(r => r.recipeId === "recipe-2");
      
      expect(sectionA?.recipeScale).toBe(5);
      expect(sectionB?.recipeScale).toBe(4);
    });

    test("recipes without slug are skipped", () => {
      const recipes: RecipeWithScale[] = [
        { ...recipeA, slug: "", scale: 2 },
        { ...recipeB, scale: 3 },
      ];

      const result = consolidateRecipesScale(recipes);

      expect(result.length).toBe(1);
      expect(result[0].recipeId).toBe("recipe-2");
    });
  });

  describe("End-to-end flow: meal plan -> shopping list", () => {
    test("Scenario 1: Single recipe with scale=2.5", () => {
      const mealsByDate: DayMeals[] = [
        {
          meals: [
            {
              recipe: recipeA,
              scale: 2.5,
            },
          ],
        },
      ];

      const weekRecipes = extractWeekRecipesWithScales(mealsByDate);
      const consolidated = consolidateRecipesScale(weekRecipes);

      expect(weekRecipes.length).toBe(1);
      expect(weekRecipes[0].scale).toBe(2.5);
      
      expect(consolidated.length).toBe(1);
      expect(consolidated[0].recipeScale).toBe(2.5);
    });

    test("Scenario 2: Default scale (scale=1)", () => {
      const mealsByDate: DayMeals[] = [
        {
          meals: [
            {
              recipe: recipeA,
            },
          ],
        },
      ];

      const weekRecipes = extractWeekRecipesWithScales(mealsByDate);
      const consolidated = consolidateRecipesScale(weekRecipes);

      expect(weekRecipes[0].scale).toBe(1);
      expect(consolidated[0].recipeScale).toBe(1);
    });

    test("Scenario 3: Duplicate recipe same day (scale=2 + scale=3)", () => {
      const mealsByDate: DayMeals[] = [
        {
          meals: [
            {
              recipe: recipeA,
              scale: 2,
            },
            {
              recipe: recipeA,
              scale: 3,
            },
          ],
        },
      ];

      const weekRecipes = extractWeekRecipesWithScales(mealsByDate);
      const consolidated = consolidateRecipesScale(weekRecipes);

      expect(weekRecipes.length).toBe(2);
      expect(weekRecipes[0].scale).toBe(2);
      expect(weekRecipes[1].scale).toBe(3);
      
      expect(consolidated.length).toBe(1);
      expect(consolidated[0].recipeScale).toBe(5);
    });

    test("Scenario 4: Same recipe multiple days (scale=1.5 + scale=2.5 + scale=1)", () => {
      const mealsByDate: DayMeals[] = [
        { meals: [{ recipe: recipeA, scale: 1.5 }] },
        { meals: [{ recipe: recipeA, scale: 2.5 }] },
        { meals: [{ recipe: recipeA, scale: 1 }] },
      ];

      const weekRecipes = extractWeekRecipesWithScales(mealsByDate);
      const consolidated = consolidateRecipesScale(weekRecipes);

      expect(weekRecipes.length).toBe(3);
      
      expect(consolidated.length).toBe(1);
      expect(consolidated[0].recipeScale).toBe(5);
    });

    test("Scenario 5: Multiple different recipes each with their own scale", () => {
      const mealsByDate: DayMeals[] = [
        {
          meals: [
            { recipe: recipeA, scale: 2 },
            { recipe: recipeB, scale: 3 },
          ],
        },
        {
          meals: [
            { recipe: recipeA, scale: 3 },
          ],
        },
      ];

      const weekRecipes = extractWeekRecipesWithScales(mealsByDate);
      const consolidated = consolidateRecipesScale(weekRecipes);

      expect(weekRecipes.length).toBe(3);
      
      expect(consolidated.length).toBe(2);
      
      const sectionA = consolidated.find(r => r.recipeId === "recipe-1");
      const sectionB = consolidated.find(r => r.recipeId === "recipe-2");
      
      expect(sectionA?.recipeScale).toBe(5);
      expect(sectionB?.recipeScale).toBe(3);
    });
  });
});
