package @PACKAGE@;

import java.util.Arrays;
import java.util.List;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.gametest.framework.GameTest;
import net.minecraft.gametest.framework.GameTestHelper;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.crafting.CraftingInput;
import net.minecraft.world.item.crafting.RecipeType;
import net.neoforged.fml.ModList;
import net.neoforged.neoforge.gametest.GameTestHolder;
import net.neoforged.neoforge.gametest.PrefixGameTestTemplate;

@GameTestHolder("@TEST_NAMESPACE@")
@PrefixGameTestTemplate(false)
public final class @CLASS@ {
    private record Probe(String original, String coexistence) {}
    private static final String NS = "@NAMESPACE@";
    private static final List<Probe> CASES = List.of(
@CASES@
    );

    @GameTest(template = "test_room")
    public static void @PREFIX@MachineCraftingMatchesForge(GameTestHelper test) {
        var level = test.getLevel();
        var manager = level.getRecipeManager();
        boolean alongsideFinal = ModList.get().isLoaded("minechem_chemistry");
        for (var probe : CASES) {
            var active = (alongsideFinal && probe.coexistence() != null ? probe.coexistence() : probe.original()).split(";", 6);
            if (probe.coexistence() != null) {
                var inactive = (alongsideFinal ? probe.original() : probe.coexistence()).split(";", 2)[0];
                test.assertTrue(manager.byKey(ResourceLocation.fromNamespaceAndPath(NS, inactive)).isEmpty(),
                    "Unexpected recipe from the other install mode: " + NS + ":" + inactive);
            }
            var cells = Arrays.stream(active[5].split(",")).map(id -> {
                if (id.equals("_")) return ItemStack.EMPTY;
                var item = BuiltInRegistries.ITEM.get(ResourceLocation.parse(id));
                var stack = new ItemStack(item);
                test.assertTrue(!stack.isEmpty(), "Missing crafting ingredient " + id);
                return stack;
            }).toList();
            // As in the crafting menu, strip empty borders (the .394 tube starts with a blank row).
            var grid = CraftingInput.ofPositioned(Integer.parseInt(active[3]), Integer.parseInt(active[4]), cells).input();
            var key = ResourceLocation.fromNamespaceAndPath(NS, active[0]);
            var matches = manager.getAllRecipesFor(RecipeType.CRAFTING).stream()
                .filter(recipe -> recipe.value().matches(grid, level)).toList();
            test.assertTrue(matches.size() == 1 && matches.getFirst().id().equals(key),
                "Expected only " + key + " for the grid, got " + matches.stream().map(recipe -> recipe.id().toString()).sorted().toList());
            var found = matches.getFirst();
            var output = found.value().assemble(grid, level.registryAccess());
            test.assertTrue(BuiltInRegistries.ITEM.getKey(output.getItem()).toString().equals(active[1]) && output.getCount() == Integer.parseInt(active[2]),
                "Wrong release, item or batch count for " + key + ": " + output);
        }
        test.succeed();
    }
}
