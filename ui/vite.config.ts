import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";

// base "/": FastAPI serves dist/index.html at /overlay and dist/assets at /assets.
export default defineConfig({ base: "/", plugins: [svelte()] });
