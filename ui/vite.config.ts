import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";

// base "/": FastAPI serves dist/index.html at /overlay and dist/assets at /assets.
// test.resolve "browser": Svelte must resolve its client build, not the server one, for component tests.
export default defineConfig({
  base: "/",
  plugins: [svelte()],
  resolve: process.env.VITEST ? { conditions: ["browser"] } : undefined,
});
