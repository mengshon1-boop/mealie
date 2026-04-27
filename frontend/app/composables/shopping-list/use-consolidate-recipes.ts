import type { Recipe, RecipeIngredient } from "~/lib/api/types/recipe";

export interface RecipeWithScale extends Recipe {
  scale: number;
}

export interface ShoppingListIngredient {
  checked: boolean;
  ingredient: RecipeIngredient;
}

export interface ShoppingListIngredientSection {
  sectionName: string;
  ingredients: ShoppingListIngredient[];
}

export interface ShoppingListRecipeIngredientSection {
  recipeId: string;
  recipeName: string;
  recipeScale: number;
  ingredientSections: ShoppingListIngredientSection[];
  parentRecipe?: Recipe;
}

export interface ConsolidateRecipeOptions {
  currentHouseholdSlug?: string;
  getRecipe?: (slugOrId: string) => Promise<Recipe | null>;
}

export function buildIngredientSections(ingredients: ShoppingListIngredient[], currentHouseholdSlug: string = ""): ShoppingListIngredientSection[] {
  let currentTitle = "";
  const onHandIngs: ShoppingListIngredient[] = [];
  const sections = ingredients.reduce((acc, ing) => {
    if (ing.ingredient.title) {
      currentTitle = ing.ingredient.title;
    }

    if (!acc.length || currentTitle !== acc[acc.length - 1].sectionName) {
      if (acc.length) {
        acc[acc.length - 1].ingredients.push(...onHandIngs);
        onHandIngs.length = 0;
      }
      acc.push({ sectionName: currentTitle, ingredients: [] });
    }

    const householdsWithFood = ing.ingredient?.food?.householdsWithIngredientFood || [];
    if (householdsWithFood.includes(currentHouseholdSlug)) {
      onHandIngs.push(ing);
      return acc;
    }

    acc[acc.length - 1].ingredients.push(ing);
    return acc;
  }, [] as ShoppingListIngredientSection[]);

  if (sections.length) {
    sections[sections.length - 1].ingredients.push(...onHandIngs);
  }
  return sections;
}

export async function consolidateRecipes(
  recipes: RecipeWithScale[],
  options: ConsolidateRecipeOptions = {}
): Promise<ShoppingListRecipeIngredientSection[]> {
  const recipeSectionMap = new Map<string, ShoppingListRecipeIngredientSection>();
  const { currentHouseholdSlug = "", getRecipe } = options;

  function addSubRecipeToMap(ing: RecipeIngredient, parentQuantity: number, parentScale: number, parentRecipe: Recipe) {
    const ref = ing.referencedRecipe!;
    const key = ref.id || ref.slug || "";
    const ownIngs: ShoppingListIngredient[] = [];
    const subRefIngs: RecipeIngredient[] = [];

    for (const subIng of ref.recipeIngredient ?? []) {
      if (subIng.referencedRecipe) {
        subRefIngs.push(subIng);
      }
      else {
        const householdsWithFood = subIng.food?.householdsWithIngredientFood || [];
        ownIngs.push({
          checked: !householdsWithFood.includes(currentHouseholdSlug),
          ingredient: { ...subIng, quantity: (ing.quantity || 1) * (subIng.quantity || 1) },
        });
      }
    }

    recipeSectionMap.set(key, {
      recipeId: ref.id || "",
      recipeName: ref.name || "",
      recipeScale: parentQuantity * parentScale,
      ingredientSections: buildIngredientSections(ownIngs, currentHouseholdSlug),
      parentRecipe,
    });

    subRefIngs.forEach(subIng => addSubRecipeToMap(subIng, (ing.quantity || 1) * (subIng.quantity || 1), parentScale, ref));
  }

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

      let data: Recipe | null = null;
      if (getRecipe) {
        data = await getRecipe(lookupKey);
      }

      if (!data?.recipeIngredient?.length) {
        continue;
      }
      recipeData = {
        ...recipeData,
        id: data.id || "",
        name: data.name || "",
        recipeIngredient: data.recipeIngredient,
      };
    }
    else if (!recipeData.recipeIngredient.length) {
      continue;
    }

    const ownIngs: ShoppingListIngredient[] = [];
    const subRefIngs: RecipeIngredient[] = [];
    recipeData.recipeIngredient.forEach((ing) => {
      if (ing.referencedRecipe) {
        subRefIngs.push(ing);
      }
      else {
        const householdsWithFood = ing.food?.householdsWithIngredientFood || [];
        ownIngs.push({
          checked: !householdsWithFood.includes(currentHouseholdSlug),
          ingredient: ing,
        });
      }
    });

    recipeSectionMap.set(recipeKey, {
      recipeId: recipeData.id,
      recipeName: recipeData.name,
      recipeScale: recipeData.scale,
      ingredientSections: buildIngredientSections(ownIngs, currentHouseholdSlug),
    });

    subRefIngs.forEach(ing => addSubRecipeToMap(ing, ing.quantity || 1, recipeData.scale, recipeData));
  }

  return Array.from(recipeSectionMap.values());
}
